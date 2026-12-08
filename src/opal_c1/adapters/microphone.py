"""The camera's microphone while its firmware runs from RAM.

Booted into RAM by opal-controller, the camera's firmware drops off the USB
bus if the host is streaming its microphone in the seconds before the video
is opened (measured 2026-12-08: a recorder or a keep-inputs-ready dictation
tool holding the microphone from enumeration cost every boot, 5.3 s after the
stream began; with the video open a held microphone is harmless).

packaging/53-opal-c1-microphone-after-video.conf therefore makes the
RAM-booted camera's sound card start on its "off" profile, so that nothing
can open the microphone during the boot. This module is the other half: the
daemon calls switch_on() once the video is streaming.

The choice is sent with save=false. WirePlumber stores a saved profile under
the card's name, which the stored and the RAM-booted firmware share, and a
stored profile is restored the instant the card appears: that would undo the
protection on the next boot.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Callable, Iterable, Mapping, Optional, Tuple

VENDOR_ID = "0x03e7"
RAM_PRODUCT_ID = "0xf63b"

ALREADY_ON = "already-on"    # nothing held it back, or it was switched on before
SWITCHED_ON = "switched-on"
NO_CARD = "no-card"          # PipeWire lists no sound card for the camera
NO_PIPEWIRE = "no-pipewire"  # nothing to ask
FAILED = "failed"            # asked, and the card stayed off

RULE_FILE = "53-opal-c1-microphone-after-video.conf"

Run = Callable[..., "subprocess.CompletedProcess"]


def ram_card(objects: Iterable[Mapping]) -> Optional[Tuple[int, str, Optional[int]]]:
    """From a pw-dump listing: the RAM-booted camera's sound card as
    (object id, active profile name, index of the profile to switch to).

    The profile to switch to is the capture profile PipeWire itself ranks
    highest; None when the card offers no capture profile.
    """
    for obj in objects:
        info = obj.get("info") or {}
        props = info.get("props") or {}
        if props.get("media.class") != "Audio/Device":
            continue
        if str(props.get("device.vendor.id", "")).lower() != VENDOR_ID:
            continue
        if str(props.get("device.product.id", "")).lower() != RAM_PRODUCT_ID:
            continue
        params = info.get("params") or {}
        active = next(iter(params.get("Profile") or []), {}).get("name", "")
        capture = [
            p for p in params.get("EnumProfile") or []
            if str(p.get("name", "")).startswith("input:") and p.get("available") != "no"
        ]
        best = max(capture, key=lambda p: p.get("priority", 0), default=None)
        return obj["id"], active, (best["index"] if best else None)
    return None


def _listing(run: Run) -> Optional[list]:
    try:
        out = run(["pw-dump"], capture_output=True, text=True, timeout=5, check=True).stdout
        return json.loads(out)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def switch_on(run: Run = subprocess.run, which: Callable = shutil.which) -> str:
    """Switch the RAM-booted camera's sound card to its capture profile.

    Call only while the video is streaming. Does nothing when the card is
    already on, which is every machine without the rule file.
    """
    if not which("pw-dump") or not which("pw-cli"):
        return NO_PIPEWIRE
    objects = _listing(run)
    if objects is None:
        return NO_PIPEWIRE
    card = ram_card(objects)
    if card is None:
        return NO_CARD
    card_id, active, target = card
    if active != "off":
        return ALREADY_ON
    if target is None:
        return FAILED
    try:
        run(
            ["pw-cli", "set-param", str(card_id), "Profile",
             f"{{ index: {target}, save: false }}"],
            capture_output=True, text=True, timeout=5, check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return FAILED
    after = ram_card(_listing(run) or [])
    if after is not None and after[1] != "off":
        return SWITCHED_ON
    return FAILED


def rule_installed(home: Optional[Path] = None) -> bool:
    """Whether the rule that holds the microphone back is in a directory
    WirePlumber reads."""
    home = home or Path.home()
    places = (
        home / ".config/wireplumber/wireplumber.conf.d",
        Path("/etc/wireplumber/wireplumber.conf.d"),
        Path("/usr/share/wireplumber/wireplumber.conf.d"),
    )
    return any((place / RULE_FILE).is_file() for place in places)


def stored_profile(home: Optional[Path] = None) -> Optional[str]:
    """The profile WirePlumber has stored for the camera's sound card, if
    any. A stored profile is restored when the card appears, before the rule
    is consulted, so the microphone is not held back while one exists."""
    home = home or Path.home()
    try:
        text = (home / ".local/state/wireplumber/default-profile").read_text()
    except OSError:
        return None
    for line in text.splitlines():
        name, _, value = line.partition("=")
        if "usb-Opal_Opal_C1" in name:
            return value.strip() or None
    return None
