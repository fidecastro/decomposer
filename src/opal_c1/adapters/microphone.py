"""The camera's microphone, which must not stream when its video first starts.

Booted into RAM by opal-controller, the camera's firmware drops off the USB
bus if the host is streaming its microphone in the seconds before the video
is opened (measured 2026-12-08: a recorder or a keep-inputs-ready dictation
tool holding the microphone from enumeration cost every boot, 5.3 s after the
stream began; with the video open a held microphone is harmless).

packaging/53-opal-c1-microphone-after-video.conf therefore makes the
RAM-booted camera's sound card start on its "off" profile, so that nothing
can open the microphone during the boot. This module is the other half: the
daemon calls switch_on() once the video is streaming.

The stored firmware has the same weakness in a narrower form: it resets
about two seconds into its first video stream if the microphone has been
streaming since the camera booted. No rule holds that card back, because
the camera is on its stored firmware whether or not decomposer is running
and its microphone must work then too. Instead the daemon closes it for the
first video start after each boot (capture_open, switch_off) and switches
it on again a few seconds later.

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
FLASH_PRODUCT_ID = "0xf63d"

ALREADY_ON = "already-on"    # nothing held it back, or it was switched on before
SWITCHED_ON = "switched-on"
NO_CARD = "no-card"          # PipeWire lists no sound card for the camera
NO_PIPEWIRE = "no-pipewire"  # nothing to ask
FAILED = "failed"            # asked, and the card did not change
SWITCHED_OFF = "switched-off"
ALREADY_OFF = "already-off"

RULE_FILE = "53-opal-c1-microphone-after-video.conf"

Run = Callable[..., "subprocess.CompletedProcess"]


def ram_card(
    objects: Iterable[Mapping], product: str = RAM_PRODUCT_ID
) -> Optional[Tuple[int, str, Optional[int]]]:
    """From a pw-dump listing: the camera's sound card under one firmware
    (the RAM-booted one unless told otherwise) as (object id, active profile
    name, index of the profile to switch to).

    The profile to switch to is the capture profile PipeWire itself ranks
    highest; None when the card offers no capture profile.
    """
    found = _card(objects, product)
    return None if found is None else found[:3]


def _card(
    objects: Iterable[Mapping], product: str
) -> Optional[Tuple[int, str, Optional[int], Optional[int]]]:
    """As ram_card, with the index of the card's "off" profile added."""
    for obj in objects:
        info = obj.get("info") or {}
        props = info.get("props") or {}
        if props.get("media.class") != "Audio/Device":
            continue
        if str(props.get("device.vendor.id", "")).lower() != VENDOR_ID:
            continue
        if str(props.get("device.product.id", "")).lower() != product:
            continue
        params = info.get("params") or {}
        active = next(iter(params.get("Profile") or []), {}).get("name", "")
        capture = [
            p for p in params.get("EnumProfile") or []
            if str(p.get("name", "")).startswith("input:") and p.get("available") != "no"
        ]
        best = max(capture, key=lambda p: p.get("priority", 0), default=None)
        off = next(
            (p["index"] for p in params.get("EnumProfile") or [] if p.get("name") == "off"),
            None,
        )
        return obj["id"], active, (best["index"] if best else None), off
    return None


def _listing(run: Run) -> Optional[list]:
    try:
        out = run(["pw-dump"], capture_output=True, text=True, timeout=5, check=True).stdout
        return json.loads(out)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def _set_profile(run: Run, card_id: int, index: int) -> bool:
    try:
        run(
            ["pw-cli", "set-param", str(card_id), "Profile",
             f"{{ index: {index}, save: false }}"],
            capture_output=True, text=True, timeout=5, check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return True


def switch_on(
    run: Run = subprocess.run,
    which: Callable = shutil.which,
    product: str = RAM_PRODUCT_ID,
) -> str:
    """Switch the camera's sound card to its capture profile: the RAM-booted
    firmware's card unless told otherwise.

    Call only while the video is streaming. Does nothing when the card is
    already on.
    """
    if not which("pw-dump") or not which("pw-cli"):
        return NO_PIPEWIRE
    objects = _listing(run)
    if objects is None:
        return NO_PIPEWIRE
    card = _card(objects, product)
    if card is None:
        return NO_CARD
    card_id, active, target, _off = card
    if active != "off":
        return ALREADY_ON
    if target is None or not _set_profile(run, card_id, target):
        return FAILED
    after = _card(_listing(run) or [], product)
    if after is not None and after[1] != "off":
        return SWITCHED_ON
    return FAILED


def switch_off(
    run: Run = subprocess.run,
    which: Callable = shutil.which,
    product: str = FLASH_PRODUCT_ID,
) -> str:
    """Switch the camera's sound card to its "off" profile, which closes the
    microphone whoever holds it. Not saved: the card is back on its usual
    profile the next time it appears."""
    if not which("pw-dump") or not which("pw-cli"):
        return NO_PIPEWIRE
    objects = _listing(run)
    if objects is None:
        return NO_PIPEWIRE
    card = _card(objects, product)
    if card is None:
        return NO_CARD
    card_id, active, _target, off = card
    if active == "off":
        return ALREADY_OFF
    if off is None or not _set_profile(run, card_id, off):
        return FAILED
    after = _card(_listing(run) or [], product)
    if after is not None and after[1] == "off":
        return SWITCHED_OFF
    return FAILED


def capture_open(product: str = FLASH_PRODUCT_ID, proc: Path = Path("/proc/asound")) -> bool:
    """Whether any program has the camera's microphone open, as the kernel
    reports it. This sees every holder, with or without PipeWire."""
    usbid = f"{VENDOR_ID[2:]}:{product[2:]}"
    for card in proc.glob("card*"):
        try:
            if (card / "usbid").read_text().strip().lower() != usbid:
                continue
            for status in card.glob("pcm*c/sub*/status"):
                if status.read_text().split("\n")[0].strip() != "closed":
                    return True
        except OSError:
            continue
    return False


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
