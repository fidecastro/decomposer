"""Keeping the virtual cameras visible to PipeWire (adapters/pipewire.py).

Seen on 2026-12-04: the camera was off the bus at login, something looked at
the idle loopbacks, PipeWire kept their empty format lists, and Meet offered
only the raw camera the engine was holding.
"""
from opal_c1.adapters import pipewire
from opal_c1.daemon import Daemon

CAMS = ["/dev/video40", "/dev/video41"]


class World:
    """A PipeWire whose answers follow a script, and a record of what was
    done to it."""

    def __init__(self, answers, streaming=True, restart_ok=True):
        self.answers = list(answers)
        self.streaming = streaming
        self.restart_ok = restart_ok
        self.asked = 0
        self.restarts = 0
        self.log = []

    def list_cameras(self):
        self.asked += 1
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]

    def restart(self):
        self.restarts += 1
        return self.restart_ok

    def ensure(self, paths=CAMS):
        return pipewire.ensure_cameras_offered(
            paths, streaming=lambda p: self.streaming,
            list_cameras=self.list_cameras, restart=self.restart,
            sleep=lambda s: None, log=self.log.append)


GOOD = {"/dev/video40": True, "/dev/video41": True}
STALE = {"/dev/video40": False, "/dev/video41": False}


def test_healthy_cameras_are_left_alone():
    world = World([GOOD])
    assert world.ensure() == pipewire.OK
    assert world.restarts == 0 and world.log == []


def test_cameras_without_formats_are_repaired_by_one_restart():
    world = World([STALE, GOOD])
    assert world.ensure() == pipewire.REPAIRED
    assert world.restarts == 1


def test_one_stale_camera_is_enough():
    world = World([{"/dev/video40": True, "/dev/video41": False}, GOOD])
    assert world.ensure() == pipewire.REPAIRED


def test_a_camera_pipewire_does_not_list_at_all_is_repaired_too():
    world = World([{"/dev/video18": True}, GOOD])
    assert world.ensure() == pipewire.REPAIRED


def test_pipewire_is_not_asked_while_the_cameras_are_idle():
    # Asking is a first look, and a first look at an idle loopback is what
    # plants the empty list.
    world = World([STALE], streaming=False)
    assert world.ensure() == pipewire.NOT_STREAMING
    assert world.asked == 0 and world.restarts == 0


def test_no_pipewire_means_nothing_to_do():
    world = World([None])
    assert world.ensure() == pipewire.NO_PIPEWIRE
    assert world.restarts == 0


def test_wireplumber_slow_to_return_is_waited_for():
    world = World([STALE, None, {}, STALE, GOOD])
    assert world.ensure() == pipewire.REPAIRED
    assert world.restarts == 1


def test_a_restart_that_does_not_help_is_reported_and_not_repeated():
    world = World([STALE])
    assert world.ensure() == pipewire.UNREPAIRED
    assert world.restarts == 1


def test_a_failed_restart_is_reported():
    world = World([STALE], restart_ok=False)
    assert world.ensure() == pipewire.RESTART_FAILED
    assert any("systemctl --user restart wireplumber" in line for line in world.log)


def test_an_output_that_is_not_published_is_ignored():
    world = World([{"/dev/video40": True}])
    assert world.ensure(["/dev/video40", None]) == pipewire.OK


def test_a_daemon_outside_the_service_never_touches_pipewire():
    # Only serve() arms the guard: a Daemon built by a test or a script must
    # not be able to restart the desktop's session manager.
    assert Daemon()._pipewire_guard is None


def _run_check(daemon, outputs):
    import threading

    before = set(threading.enumerate())
    daemon._check_pipewire(outputs)
    for thread in set(threading.enumerate()) - before:
        thread.join(timeout=2)


def test_the_daemon_checks_the_outputs_the_engine_feeds():
    daemon, seen = Daemon(), []
    daemon._pipewire_guard = lambda paths: seen.append(paths) or pipewire.OK
    _run_check(daemon, ("/dev/video40", None))
    assert seen == [["/dev/video40"]]
    assert daemon._pipewire_guard is not None


def test_the_daemon_gives_up_after_a_repair_that_did_not_work():
    daemon = Daemon()
    daemon._pipewire_guard = lambda paths: pipewire.UNREPAIRED
    _run_check(daemon, ("/dev/video40", "/dev/video41"))
    assert daemon._pipewire_guard is None
