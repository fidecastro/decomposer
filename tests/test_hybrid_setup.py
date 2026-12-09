"""`decomposer setup-hybrid`: the plan, the facts and the commands it runs.

No camera, no network and no build: the adapter's commands go to a fake.
"""

import subprocess
from pathlib import Path

import pytest

from opal_c1.adapters import hybrid_setup as setup
from opal_c1.core.hybrid_setup import (
    CONTROLLER_REF,
    FLASH_DUMP,
    HYBRID_FILES,
    MICROPHONE_RULES,
    SetupFacts,
    fit_to_copy,
    next_step,
    outdated,
    parse_status,
    plan,
    release_number,
)

CURRENT = CONTROLLER_REF.lstrip("v")
DONE = SetupFacts(opalctl="/usr/bin/opalctl", opalctl_version=CURRENT)


def _keys(steps):
    return [(s.key, s.done) for s in steps]


def test_nothing_left_when_everything_is_in_place():
    steps = plan(DONE)
    assert all(s.done for s in steps) and next_step(steps) is None


def test_a_bare_machine_starts_with_the_controller():
    bare = SetupFacts(files_missing=HYBRID_FILES, rules_missing=MICROPHONE_RULES)
    steps = plan(bare)
    # The rules go in before the camera's step: decomposer is started again
    # at the end of that one, and WirePlumber must not restart during a boot.
    assert _keys(steps) == [("controller", False), ("microphone", False),
                            ("firmware", False), ("on", True)]
    first = next_step(steps)
    assert first.key == "controller" and not first.blocked
    assert CONTROLLER_REF in first.what


def test_an_older_controller_is_updated_first():
    old = SetupFacts(opalctl="/x/opalctl")                 # cannot say what it is: before 1.1.0
    step = next_step(plan(old, "v1.1.0"))
    assert step.key == "controller" and "update it to v1.1.0" in step.what
    assert "a release before 1.1.0" in step.what
    behind = SetupFacts(opalctl="/x/opalctl", opalctl_version="1.1.0")
    assert next_step(plan(behind, "v1.2.0")).key == "controller"
    assert "installed: 1.1.0" in next_step(plan(behind, "v1.2.0")).what
    # The release wanted or a newer one is left alone, and so is any controller
    # when the reference is not a release (a branch named with --ref).
    assert next_step(plan(behind, "v1.1.0")) is None
    assert next_step(plan(SetupFacts(opalctl="/x", opalctl_version="2.0.0"), "v1.1.0")) is None
    assert next_step(plan(old, "main")) is None
    assert not outdated(SetupFacts(), "v1.1.0")            # nothing installed is not "older"


def test_release_numbers():
    assert release_number("v1.1.0") == (1, 1, 0) == release_number("1.1.0")
    assert release_number("v1.10.0") > release_number("v1.9.3")
    assert release_number("main") is None and release_number(None) is None


def test_missing_build_tools_stop_it_and_are_named():
    facts = SetupFacts(missing_tools=("ninja", "zlib (development files)"))
    step = next_step(plan(facts))
    assert step.key == "controller"
    assert "ninja" in step.blocked and "zlib" in step.blocked


def test_a_copy_made_earlier_is_used_without_the_camera():
    facts = SetupFacts(opalctl="/x/opalctl", opalctl_version=CURRENT, files_missing=("detection.blob",),
                       dump="/data/opal-c1-flash.bin", camera_access=False, uv=False)
    step = next_step(plan(facts))
    assert step.key == "firmware" and not step.blocked
    assert "not involved" in step.what


def test_copying_from_the_camera_needs_access_and_uv():
    base = dict(opalctl="/x/opalctl", opalctl_version=CURRENT, files_missing=HYBRID_FILES)
    no_access = next_step(plan(SetupFacts(camera_access=False, **base)))
    assert "udev" in no_access.blocked
    no_uv = next_step(plan(SetupFacts(uv=False, **base)))
    assert "uv" in no_uv.blocked
    ready = next_step(plan(SetupFacts(**base)))
    assert not ready.blocked and "never written" in ready.what


def test_switched_off_is_reported_last_and_not_changed():
    step = next_step(plan(SetupFacts(opalctl="/x/opalctl", opalctl_version=CURRENT, switched_off=True)))
    assert step.key == "on" and "DECOMPOSER_HYBRID=0" in step.blocked


def test_rules_that_cannot_be_found_are_said_so():
    facts = SetupFacts(opalctl="/x", opalctl_version=CURRENT, rules_missing=MICROPHONE_RULES[1:], rules_available=False)
    step = next_step(plan(facts))
    assert step.key == "microphone" and "packaging/" in step.blocked


@pytest.mark.parametrize("text, expected", [
    ("flash  port 4-1  5000 Mbps\n", ("flash", 5000)),
    ("flash  port 2-1  480 Mbps\n", ("flash", 480)),
    ("ram-opal  port 4-1  5000 Mbps\n", ("ram-opal", 5000)),
    ("absent\n", ("absent", 0)),
    ("", ("absent", 0)),
])
def test_reading_opalctl_status(text, expected):
    assert parse_status(text) == expected


def test_the_flash_is_copied_only_from_a_resting_camera_at_usb3():
    assert fit_to_copy("flash", 5000) == ""
    assert "480" in fit_to_copy("flash", 480)
    assert "ram-opal" in fit_to_copy("ram-opal", 5000)
    assert fit_to_copy("absent", 0)


# -- the adapter -------------------------------------------------------------

class Runs:
    """Stands in for subprocess.run and remembers what it was asked."""

    def __init__(self, fail_on=None, stdout=""):
        self.calls, self.fail_on, self.stdout = [], fail_on, stdout

    def __call__(self, command, **kwargs):
        self.calls.append((list(command), kwargs))
        failed = self.fail_on is not None and self.fail_on in command
        return subprocess.CompletedProcess(command, 1 if failed else 0, stdout=self.stdout, stderr="")


def _env(tmp_path, **more):
    return {"HOME": str(tmp_path), "PATH": "", **more}


def _everything_on_path(tool, path=None):
    return f"/usr/bin/{tool}"


def test_facts_of_a_bare_home(tmp_path):
    facts = setup.gather(_env(tmp_path), which=lambda tool, path=None: None,
                         run=Runs(), udev_places=(tmp_path / "udev",))
    assert facts.opalctl is None and facts.source is None and facts.dump is None
    assert set(facts.missing_tools) == set(setup.BUILD_TOOLS)
    assert not facts.uv and not facts.camera_access
    assert facts.files_missing == HYBRID_FILES
    assert not facts.switched_off


def test_facts_of_a_finished_setup(tmp_path):
    data = tmp_path / ".local/share/opal-controller"
    data.mkdir(parents=True)
    for name in HYBRID_FILES + (FLASH_DUMP,):
        (data / name).write_bytes(b"x")
    binary = tmp_path / ".local/bin/opalctl"
    binary.parent.mkdir(parents=True)
    binary.write_text("")
    rules = tmp_path / ".config/wireplumber/wireplumber.conf.d"
    rules.mkdir(parents=True)
    for name in MICROPHONE_RULES:
        (rules / name).write_text("")
    udev = tmp_path / "udev"
    udev.mkdir()
    (udev / setup.UDEV_RULE).write_text("")
    checkout = tmp_path / "src"
    (checkout / "deps").mkdir(parents=True)
    (checkout / "tools").mkdir()
    (checkout / "deps/build.sh").write_text("")
    (checkout / "tools/backup_flash.py").write_text("")

    def which(tool, path=None):
        return None if tool == "opalctl" else f"/usr/bin/{tool}"

    facts = setup.gather(_env(tmp_path), source=checkout, which=which,
                         run=Runs(stdout=f"opalctl {CURRENT}\n"), udev_places=(udev,))
    assert facts.opalctl == str(binary)          # found in ~/.local/bin
    assert facts.opalctl_version == CURRENT
    assert facts.source == str(checkout)
    assert facts.missing_tools == () and facts.uv and facts.camera_access
    assert facts.files_missing == () and facts.rules_missing == ()
    assert facts.dump == str(data / FLASH_DUMP)
    assert next_step(plan(facts)) is None


def test_the_services_own_setting_is_read(tmp_path):
    on = Runs(stdout="Environment=FOO=1 DECOMPOSER_HYBRID=1\n")
    off = Runs(stdout="Environment=DECOMPOSER_HYBRID=0 FOO=1\n")
    assert not setup.service_switched_off(_everything_on_path, on)
    assert setup.service_switched_off(_everything_on_path, off)
    assert not setup.service_switched_off(lambda tool, path=None: None, off)
    facts = setup.gather(_env(tmp_path), which=_everything_on_path, run=off, udev_places=())
    assert facts.switched_off


def test_missing_development_files_are_found_with_pkg_config(tmp_path):
    facts = setup.gather(_env(tmp_path), which=_everything_on_path,
                         run=Runs(fail_on="zlib"), udev_places=())
    assert facts.missing_tools == ("zlib (development files)",)


def test_the_build_runs_at_low_priority_with_the_jobs_asked_for(tmp_path):
    (tmp_path / "build").mkdir()
    (tmp_path / "build/opalctl").write_text("")
    runs = Runs()
    binary = setup.build(tmp_path, jobs=4, run=runs, env={})
    assert binary == tmp_path / "build/opalctl"
    commands = [c for c, _ in runs.calls]
    assert commands[0] == ["nice", "-n", "10", str(tmp_path / "deps/build.sh")]
    assert ["nice", "-n", "10", "cmake", "--build", "build", "-j", "4"] in commands
    assert commands[-1][0] == "ctest"
    assert all(k["env"]["CMAKE_BUILD_PARALLEL_LEVEL"] == "4" for _, k in runs.calls)


def test_a_failed_build_step_stops_the_setup(tmp_path):
    with pytest.raises(setup.SetupFailed, match="building opalctl"):
        setup.build(tmp_path, jobs=2, run=Runs(fail_on="--build"), env={})


def test_fetch_takes_one_release(tmp_path):
    runs = Runs()
    setup.fetch(tmp_path / "a/checkout", "v9", run=runs)
    command = runs.calls[0][0]
    assert command[:2] == ["git", "clone"] and "--depth" in command
    assert command[command.index("--branch") + 1] == "v9"
    assert (tmp_path / "a").is_dir()


def test_an_existing_checkout_is_moved_to_the_release_wanted(tmp_path):
    runs = Runs()
    setup.update(tmp_path, "v9", run=runs)
    fetch, switch = [c for c, _ in runs.calls]
    assert fetch == ["git", "-C", str(tmp_path), "fetch", "--depth", "1", "origin", "v9"]
    assert switch[:4] == ["git", "-C", str(tmp_path), "checkout"] and switch[-1] == "FETCH_HEAD"
    with pytest.raises(setup.SetupFailed, match="fetching opal-controller v9"):
        setup.update(tmp_path, "v9", run=Runs(fail_on="fetch"))


def test_the_installed_controller_is_asked_what_it_is():
    assert setup.opalctl_version("/x/opalctl", Runs(stdout="opalctl 1.1.0\n")) == "1.1.0"
    # A release before 1.1.0 prints its usage and fails.
    assert setup.opalctl_version("/x/opalctl", Runs(fail_on="version", stdout="usage: opalctl status | reset\n")) is None
    assert setup.opalctl_version("/x/opalctl", Runs(stdout="usage: opalctl status\n")) is None
    assert setup.opalctl_version(None, Runs()) is None

    def gone(command, **kwargs):
        raise FileNotFoundError(command[0])
    assert setup.opalctl_version("/x/opalctl", gone) is None


def test_install_replaces_opalctl_in_one_move(tmp_path):
    built = tmp_path / "opalctl-built"
    built.write_text("new")
    target = tmp_path / ".local/bin/opalctl"
    target.parent.mkdir(parents=True)
    target.write_text("old")
    assert setup.install(built, _env(tmp_path)) == target
    assert target.read_text() == "new" and target.stat().st_mode & 0o111
    assert not target.with_name("opalctl.new").exists()


def test_the_copy_is_made_by_the_controllers_script_and_kept_private(tmp_path):
    out = tmp_path / "data/opal-c1-flash.bin"

    def run(command, **kwargs):
        Path(command[-1]).write_bytes(b"flash")
        assert kwargs["cwd"] == str(tmp_path / "src")
        assert command[:5] == ["uv", "run", "--with", "depthai<3", "python"]
        assert command[5] == "tools/backup_flash.py"
        return subprocess.CompletedProcess(command, 0)

    setup.copy_flash(tmp_path / "src", out, run=run)
    assert out.stat().st_mode & 0o777 == 0o600


def test_rules_go_to_the_users_wireplumber_directory(tmp_path):
    packaging = Path(__file__).resolve().parents[1] / "packaging"
    written = setup.install_rules(MICROPHONE_RULES, _env(tmp_path), packaging)
    target = tmp_path / ".config/wireplumber/wireplumber.conf.d"
    assert [w.parent for w in written] == [target, target]
    assert (target / MICROPHONE_RULES[1]).read_text() == (packaging / MICROPHONE_RULES[1]).read_text()


def test_the_rule_files_ship_with_the_checkout():
    assert setup.packaging_dir() is not None
