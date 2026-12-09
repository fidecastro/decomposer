"""Setting up Call mode through opal-controller, as a plan.

Pure: given what is true of the machine, say which steps are done, which is
next, and what stands in its way. The adapter gathers the facts and does the
work; the command line asks before each step.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple

CONTROLLER_URL = "https://github.com/fidecastro/opal-controller.git"
# The controller release this version of decomposer was tested with.
CONTROLLER_REF = "v1.1.0"

HYBRID_FILES = ("firmware.mvcmd", "camTuning.bin", "detection.blob")
FLASH_DUMP = "opal-c1-flash.bin"
MICROPHONE_RULES = (
    "51-opal-c1-microphone.conf",
    "53-opal-c1-microphone-after-video.conf",
)


@dataclass(frozen=True)
class SetupFacts:
    opalctl: Optional[str] = None          # the controller, where found
    opalctl_version: Optional[str] = None  # what `opalctl version` says; None before 1.1.0
    source: Optional[str] = None           # a controller checkout, if there is one
    missing_tools: Tuple[str, ...] = ()    # what the build needs and lacks
    uv: bool = True                        # runs the flash copy
    camera_access: bool = True             # the udev rule is installed
    files_missing: Tuple[str, ...] = ()    # the camera's files not yet extracted
    dump: Optional[str] = None             # a copy of the flash made earlier
    rules_missing: Tuple[str, ...] = ()    # WirePlumber rules not installed
    rules_available: bool = True           # we have the rule files to install
    switched_off: bool = False             # DECOMPOSER_HYBRID=0


@dataclass(frozen=True)
class SetupStep:
    key: str        # controller | microphone | firmware | on
    title: str
    done: bool
    what: str = ""      # what doing it involves, for the person deciding
    blocked: str = ""   # why it cannot be done yet, and what would allow it


def release_number(text: Optional[str]) -> Optional[Tuple[int, ...]]:
    """'v1.1.0' or '1.1.0' -> (1, 1, 0). None for a branch name, or nothing."""
    text = (text or "").strip()
    parts = (text[1:] if text.startswith("v") else text).split(".")
    if len(parts) != 3 or not all(part.isdigit() for part in parts):
        return None
    return tuple(int(part) for part in parts)


def outdated(facts: SetupFacts, ref: str = CONTROLLER_REF) -> bool:
    """Whether the installed controller is older than the release wanted.
    Controllers before 1.1.0 cannot say what they are and count as older."""
    wanted = release_number(ref)
    if facts.opalctl is None or wanted is None:
        return False
    return (release_number(facts.opalctl_version) or (0, 0, 0)) < wanted


def plan(facts: SetupFacts, ref: str = CONTROLLER_REF) -> List[SetupStep]:
    steps = []

    blocked = ""
    if facts.missing_tools:
        blocked = "the build needs: " + ", ".join(facts.missing_tools)
    old = outdated(facts, ref)
    steps.append(SetupStep(
        "controller", "opal-controller", facts.opalctl is not None and not old,
        what=((f"update it to {ref} (installed: "
               f"{facts.opalctl_version or 'a release before 1.1.0'}): fetch that release and build it"
               if old else
               "build it from " + facts.source if facts.source
               else f"fetch opal-controller {ref} and build it"))
             + " (it compiles Luxonis's host library: 77 seconds on the "
               "laptop it was developed on) and install opalctl in "
               "~/.local/bin",
        blocked=blocked))

    steps.append(SetupStep(
        "microphone", "microphone rules", not facts.rules_missing,
        what="install the WirePlumber rules that name the microphone and "
             "keep it closed while the camera boots ("
             + ", ".join(facts.rules_missing or MICROPHONE_RULES) + ")",
        blocked="" if facts.rules_available else
                "the rule files are not beside this installation: copy them "
                "from decomposer's packaging/ (docs/SETUP.md)"))

    blocked = ""
    if facts.dump:
        what = f"take the three files out of {facts.dump} (the camera is not involved)"
    else:
        what = ("copy your camera's flash to a file, then take the three "
                "files out of it. The camera is only read, never written; "
                "it is taken from decomposer for about a minute")
        if not facts.camera_access:
            blocked = ("your user may not open the camera: install the udev "
                       "rules first (docs/SETUP.md, 'udev rules')")
        elif not facts.uv:
            blocked = "the copy runs under uv, which is not installed (https://docs.astral.sh/uv/)"
    steps.append(SetupStep(
        "firmware", "your camera's firmware files", not facts.files_missing,
        what=what, blocked=blocked))

    steps.append(SetupStep(
        "on", "switched on", not facts.switched_off,
        blocked="DECOMPOSER_HYBRID=0 is set, here or for the service: "
                "remove it (systemctl --user edit decomposer) to use the "
                "controller" if facts.switched_off else ""))
    # The rules come before the camera's step on purpose: decomposer is
    # started again at the end of that one, and WirePlumber must not be
    # restarted while the camera is booting.
    return steps


def next_step(steps: List[SetupStep]) -> Optional[SetupStep]:
    for step in steps:
        if not step.done:
            return step
    return None


def parse_status(text: str) -> Tuple[str, int]:
    """`opalctl status` -> (what is running, link speed in Mbit/s or 0)."""
    words = text.split()
    if not words:
        return "absent", 0
    speed = 0
    for i, word in enumerate(words):
        if word == "Mbps" and i and words[i - 1].isdigit():
            speed = int(words[i - 1])
    return words[0], speed


def fit_to_copy(state: str, speed: int) -> str:
    """Why the flash may not be copied now, or '' if it may."""
    if state != "flash":
        return f"the camera is not on its stored firmware (opalctl status: {state})"
    if speed != 5000:
        return (f"the camera's link is at {speed} Mbit/s, not 5000: turn the "
                "USB-C plug over at the camera, or try another cable")
    return ""
