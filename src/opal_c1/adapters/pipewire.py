"""PipeWire's view of the virtual cameras, and putting it right.

Browsers on a PipeWire desktop take their cameras from PipeWire, not from
V4L2. PipeWire asks a camera for its formats the first time any program
looks at it and keeps that answer for as long as the node exists. A
v4l2loopback camera can answer only while its producer is streaming (see
v4l2.capture_formats_visible), so one that was looked at too early - the
physical camera absent or still booting at login, a browser already open -
stays listed with no formats and never appears in a camera picker, however
healthy it later is. Nothing short of creating the node again clears that,
and the node belongs to WirePlumber: restarting WirePlumber is the repair.

Asking is not harmless either: pw-dump is itself "a program looking". Every
function here that asks PipeWire must be called only while the cameras are
streaming, or the question plants the fault it is looking for.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from typing import Callable, Iterable, Optional

from opal_c1 import v4l2

OK = "ok"                        # PipeWire offers every camera with formats
REPAIRED = "repaired"            # it did not; it does now
NOT_STREAMING = "not-streaming"  # the cameras never became askable: left alone
NO_PIPEWIRE = "no-pipewire"      # nothing to ask
UNREPAIRED = "unrepaired"        # restarted WirePlumber, still not offered
RESTART_FAILED = "restart-failed"


def cameras(objects) -> dict:
    """From a pw-dump listing: each V4L2 path PipeWire offers as a camera
    source, and whether PipeWire knows a picture format for it. A source
    without formats is listed by PipeWire but hidden by browsers."""
    found = {}
    for obj in objects:
        info = obj.get("info") or {}
        props = info.get("props") or {}
        if props.get("media.class") == "Video/Source" and props.get("api.v4l2.path"):
            found[props["api.v4l2.path"]] = bool((info.get("params") or {}).get("EnumFormat"))
    return found


def camera_paths() -> Optional[dict]:
    """cameras() for the running PipeWire, or None if it cannot be asked."""
    if not shutil.which("pw-dump"):
        return None
    try:
        out = subprocess.run(["pw-dump"], capture_output=True, text=True,
                             timeout=5, check=True).stdout
        objects = json.loads(out)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return cameras(objects)


def restart_session_manager() -> bool:
    """Restart WirePlumber, which makes it create every camera node afresh.
    Audio pauses for about a second while it comes back."""
    try:
        subprocess.run(["systemctl", "--user", "restart", "wireplumber.service"],
                       capture_output=True, timeout=30, check=True)
    except (OSError, subprocess.SubprocessError):
        return False
    return True


def _wait(condition: Callable[[], bool], seconds: float, sleep, step: float = 0.5) -> bool:
    waited = 0.0
    while True:
        if condition():
            return True
        if waited >= seconds:
            return False
        sleep(step)
        waited += step


def ensure_cameras_offered(
    paths: Iterable[str],
    *,
    streaming: Callable[[str], bool] = v4l2.capture_formats_visible,
    list_cameras: Callable[[], Optional[dict]] = camera_paths,
    restart: Callable[[], bool] = restart_session_manager,
    sleep: Callable[[float], None] = time.sleep,
    log: Callable[[str], None] = print,
    wait_streaming: float = 60.0,
    wait_repair: float = 15.0,
) -> str:
    """Make sure PipeWire offers each of `paths` as a camera with formats,
    restarting WirePlumber once if it does not. Call after starting the
    producer; returns one of the outcomes above.

    Asking PipeWire while the cameras stream also settles the matter for the
    life of the nodes: the list it keeps from then on is the good one, even
    if the producer later stops.
    """
    paths = [p for p in paths if p]
    if not paths:
        return OK
    if not _wait(lambda: all(streaming(p) for p in paths), wait_streaming, sleep):
        return NOT_STREAMING

    def missing() -> Optional[list]:
        offered = list_cameras()
        if offered is None:
            return None
        return [p for p in paths if not offered.get(p)]

    broken = missing()
    if broken is None:
        return NO_PIPEWIRE
    if not broken:
        return OK

    log("PipeWire lists " + ", ".join(broken) + " without picture formats, so "
        "browsers cannot see it; restarting WirePlumber to put that right "
        "(audio pauses for a moment)")
    if not restart():
        log("could not restart WirePlumber; run: systemctl --user restart wireplumber")
        return RESTART_FAILED
    # WirePlumber needs a moment to come back and list its devices. None
    # (PipeWire not answering yet) is "not yet", the same as still missing.
    if _wait(lambda: missing() == [], wait_repair, sleep, step=1.0):
        log("PipeWire now offers the virtual cameras; reload the page in the browser")
        return REPAIRED
    log("PipeWire still does not offer the virtual cameras; run `decomposer doctor`")
    return UNREPAIRED
