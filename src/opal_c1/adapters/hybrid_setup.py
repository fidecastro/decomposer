"""Setting up Call mode through opal-controller: the facts and the work.

core/hybrid_setup.py decides what is next; this module looks at the machine
and runs the commands. Nothing here needs root, and nothing writes to the
camera: the one step that talks to it copies its flash to a file.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Callable, List, Mapping, Optional, Sequence, Tuple

from opal_c1.adapters.controller_proc import data_dir, hybrid_switched_off
from opal_c1.core.hybrid_setup import (
    CONTROLLER_URL,
    FLASH_DUMP,
    HYBRID_FILES,
    MICROPHONE_RULES,
    SetupFacts,
    parse_status,
)

Run = Callable[..., subprocess.CompletedProcess]

BUILD_TOOLS = ("git", "cmake", "ninja", "c++", "python3")
BUILD_LIBRARIES = ("libusb-1.0", "zlib")
UDEV_RULE = "60-opal-c1.rules"


def _home(env: Mapping[str, str]) -> Path:
    return Path(env.get("HOME", "~")).expanduser()


def source_dir(env: Mapping[str, str] = os.environ) -> Path:
    """Where setup keeps its checkout of the controller."""
    base = env.get("XDG_DATA_HOME") or str(_home(env) / ".local/share")
    return Path(base) / "decomposer" / "opal-controller"


def rules_dir(env: Mapping[str, str] = os.environ) -> Path:
    base = env.get("XDG_CONFIG_HOME") or str(_home(env) / ".config")
    return Path(base) / "wireplumber/wireplumber.conf.d"


def packaging_dir() -> Optional[Path]:
    """decomposer's packaging/, when running from a checkout."""
    candidate = Path(__file__).resolve().parents[3] / "packaging"
    return candidate if (candidate / MICROPHONE_RULES[-1]).is_file() else None


def is_controller_source(path: Path) -> bool:
    return (path / "deps/build.sh").is_file() and (path / "tools/backup_flash.py").is_file()


def find_opalctl(env: Mapping[str, str] = os.environ,
                 which: Callable[..., Optional[str]] = shutil.which) -> Optional[str]:
    binary = env.get("DECOMPOSER_OPALCTL") or which("opalctl", path=env.get("PATH"))
    if binary:
        return binary
    candidate = _home(env) / ".local/bin/opalctl"
    return str(candidate) if candidate.is_file() else None


def opalctl_version(binary: Optional[str], run: Run = subprocess.run) -> Optional[str]:
    """What the installed controller calls itself, as "1.1.0". None for a
    release before 1.1.0: those have no such command and print their usage,
    without touching the camera."""
    if not binary:
        return None
    try:
        said = run([binary, "version"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r"^opalctl (\d+\.\d+\.\d+)\s*$", said.stdout or "", re.MULTILINE)
    return match.group(1) if said.returncode == 0 and match else None


def _rule_places(env: Mapping[str, str]) -> Tuple[Path, ...]:
    return (
        rules_dir(env),
        Path("/etc/wireplumber/wireplumber.conf.d"),
        Path("/usr/share/wireplumber/wireplumber.conf.d"),
    )


def gather(
    env: Mapping[str, str] = os.environ,
    source: Optional[Path] = None,
    which: Callable[..., Optional[str]] = shutil.which,
    run: Run = subprocess.run,
    udev_places: Sequence[Path] = (Path("/etc/udev/rules.d"), Path("/usr/lib/udev/rules.d")),
    packaging: Optional[Path] = None,
) -> SetupFacts:
    path = env.get("PATH")
    missing = [tool for tool in BUILD_TOOLS if not which(tool, path=path)]
    if which("pkg-config", path=path):
        for library in BUILD_LIBRARIES:
            found = run(["pkg-config", "--exists", library], capture_output=True)
            if found.returncode != 0:
                missing.append(f"{library} (development files)")

    checkout = source or source_dir(env)
    data = data_dir(env)
    dump = data / FLASH_DUMP
    binary = find_opalctl(env, which)
    return SetupFacts(
        opalctl=binary,
        opalctl_version=opalctl_version(binary, run),
        source=str(checkout) if is_controller_source(checkout) else None,
        missing_tools=tuple(missing),
        uv=bool(which("uv", path=path)),
        camera_access=any((place / UDEV_RULE).is_file() for place in udev_places),
        files_missing=tuple(n for n in HYBRID_FILES if not (data / n).is_file()),
        dump=str(dump) if dump.is_file() else None,
        rules_missing=tuple(
            name for name in MICROPHONE_RULES
            if not any((place / name).is_file() for place in _rule_places(env))),
        rules_available=(packaging or packaging_dir()) is not None,
        switched_off=hybrid_switched_off(env) or service_switched_off(which, run),
    )


def service_switched_off(which: Callable[..., Optional[str]] = shutil.which,
                         run: Run = subprocess.run) -> bool:
    """Whether the user service carries DECOMPOSER_HYBRID=0. The daemon's
    environment decides, and a shell does not show it."""
    if not which("systemctl"):
        return False
    shown = run(["systemctl", "--user", "show", "decomposer", "--property=Environment"],
                capture_output=True, text=True)
    for word in (shown.stdout or "").replace("Environment=", " ").split():
        name, _, value = word.partition("=")
        if name == "DECOMPOSER_HYBRID":
            return hybrid_switched_off({"DECOMPOSER_HYBRID": value})
    return False


class SetupFailed(RuntimeError):
    pass


def _checked(run: Run, command: List[str], what: str, **kwargs) -> None:
    done = run(command, **kwargs)
    if done.returncode != 0:
        raise SetupFailed(f"{what} failed (exit {done.returncode}): {' '.join(command)}")


def fetch(dest: Path, ref: str, run: Run = subprocess.run) -> None:
    """A shallow checkout of the controller at one release."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    _checked(run, ["git", "clone", "--depth", "1", "--branch", ref, CONTROLLER_URL, str(dest)],
             f"fetching opal-controller {ref}")


def update(dest: Path, ref: str, run: Run = subprocess.run) -> None:
    """Move setup's own checkout to another release. What is already built
    there, the host library above all, is kept."""
    _checked(run, ["git", "-C", str(dest), "fetch", "--depth", "1", "origin", ref],
             f"fetching opal-controller {ref}")
    _checked(run, ["git", "-C", str(dest), "checkout", "--quiet", "--detach", "FETCH_HEAD"],
             f"switching to opal-controller {ref}")


def build(source: Path, jobs: int, run: Run = subprocess.run,
          env: Mapping[str, str] = os.environ) -> Path:
    """Build opalctl in the checkout, at low priority. Returns the binary."""
    build_env = dict(env)
    build_env["CMAKE_BUILD_PARALLEL_LEVEL"] = str(jobs)
    nice = ["nice", "-n", "10"]
    _checked(run, nice + [str(source / "deps/build.sh")], "building the host library",
             cwd=str(source), env=build_env)
    _checked(run, ["cmake", "-S", ".", "-B", "build", "-G", "Ninja"], "configuring opalctl",
             cwd=str(source), env=build_env)
    _checked(run, nice + ["cmake", "--build", "build", "-j", str(jobs)], "building opalctl",
             cwd=str(source), env=build_env)
    _checked(run, ["ctest", "--test-dir", "build", "--output-on-failure"], "the controller's tests",
             cwd=str(source), env=build_env)
    binary = source / "build/opalctl"
    if not binary.is_file():
        raise SetupFailed(f"the build finished without producing {binary}")
    return binary


def install(binary: Path, env: Mapping[str, str] = os.environ) -> Path:
    target = _home(env) / ".local/bin/opalctl"
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = target.with_name(target.name + ".new")
    shutil.copy2(binary, staged)
    staged.chmod(0o755)
    staged.replace(target)   # atomic: a running opalctl keeps its old file
    return target


def camera_state(opalctl: str, run: Run = subprocess.run) -> Tuple[str, int]:
    done = run([opalctl, "status"], capture_output=True, text=True, timeout=15)
    return parse_status(done.stdout or "")


def copy_flash(source: Path, out: Path, run: Run = subprocess.run) -> None:
    """Copy the camera's flash to a file. Reads only; see the script."""
    out.parent.mkdir(parents=True, exist_ok=True)
    _checked(run, ["uv", "run", "--with", "depthai<3", "python", "tools/backup_flash.py", str(out)],
             "copying the camera's flash", cwd=str(source))
    out.chmod(0o600)


def extract(opalctl: str, dump: Path, env: Mapping[str, str] = os.environ,
            run: Run = subprocess.run) -> None:
    _checked(run, [opalctl, "extract", str(dump), "--out", str(data_dir(env))],
             "taking the files out of the copy")


def install_rules(names: Sequence[str], env: Mapping[str, str] = os.environ,
                  packaging: Optional[Path] = None) -> List[Path]:
    packaging = packaging or packaging_dir()
    if packaging is None:
        raise SetupFailed("the rule files are not beside this installation")
    target = rules_dir(env)
    target.mkdir(parents=True, exist_ok=True)
    written = []
    for name in names:
        shutil.copy2(packaging / name, target / name)
        written.append(target / name)
    return written
