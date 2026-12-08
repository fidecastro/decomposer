"""What the daemon does around every close and open of the camera's stream.

Under opal-controller the camera is told before its stream is closed and
again once the next one is open: what a closed stream leaves in the
firmware's video sender can stop the next stream from starting, and after a
4K stream it always does.

On the stored firmware the microphone is closed for the first video start
after each boot of the camera: held open since the boot, it resets the
camera two seconds into that stream.
"""

import stat
import time

import pytest

from opal_c1 import modes
from opal_c1.adapters import microphone
from opal_c1.adapters.engine_proc import EngineHandle
from opal_c1.core import model
from opal_c1.core.model import EngineConfig
from opal_c1.daemon import Daemon

from test_hybrid_microphone import FakePipeWire, card, everything


# ---- the engine handle: every stop and start passes through it ------------

FAKE_ENGINE = """#!/bin/sh
while [ $# -gt 0 ]; do [ "$1" = "--control" ] && control="$2"; shift; done
echo "input  /dev/video0 3840x2160 NV12" >&2
echo "stream open 3840x2160" >&2
: > "$control"
exec sleep 30
"""


@pytest.fixture
def handle(tmp_path):
    binary = tmp_path / "engine"
    binary.write_text(FAKE_ENGINE)
    binary.chmod(binary.stat().st_mode | stat.S_IXUSR)
    h = EngineHandle(str(binary), tmp_path / "engine.sock", tmp_path / "preview.sock")
    yield h
    h.on_closing = None
    h.stop()


def _wait(condition, seconds=2.0):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        time.sleep(0.01)
    return condition()


def test_a_started_engine_is_announced_and_reports_its_stream(handle):
    seen = []
    handle.on_started = seen.append
    config = EngineConfig()
    handle.start(config)
    assert seen == [config]
    assert _wait(lambda: handle.stream_size == (3840, 2160))


def test_a_live_engine_is_announced_before_it_is_stopped(handle):
    events = []
    handle.on_closing = lambda: events.append(("closing", handle.alive()))
    handle.start(EngineConfig())
    handle.stop()
    assert events == [("closing", True)]
    # Stopped already: there is no stream left to announce the end of.
    handle.stop()
    assert events == [("closing", True)]


def test_an_engine_that_died_by_itself_is_not_announced(handle):
    events = []
    handle.on_closing = lambda: events.append("closing")
    handle.start(EngineConfig())
    handle._proc.kill()
    handle._proc.wait(timeout=2)
    handle.stop()
    assert events == []


def test_a_hook_that_fails_does_not_stop_the_engine_from_stopping(handle):
    def broken():
        raise OSError("nobody home")

    handle.on_closing = broken
    handle.start(EngineConfig())
    handle.stop()
    assert not handle.alive()


def test_the_stream_report_is_forgotten_at_the_next_start(handle, tmp_path):
    handle.start(EngineConfig())
    assert _wait(lambda: handle.stream_size is not None)
    handle.stop()
    # An engine from before the report: it opens its socket and says nothing.
    quiet = tmp_path / "quiet-engine"
    quiet.write_text(FAKE_ENGINE.replace('echo "stream open 3840x2160" >&2\n', ""))
    quiet.chmod(quiet.stat().st_mode | stat.S_IXUSR)
    handle._binary = str(quiet)
    seen = []
    handle.on_started = lambda _config: seen.append(handle.stream_size)
    handle.start(EngineConfig())
    assert seen == [None]


# ---- under opal-controller: drain before the close, resume after the open --

class FakeController:
    def __init__(self, refuse=None, up=True):
        self.lines, self.refuse, self.up = [], refuse, up

    def alive(self):
        return self.up

    def command(self, line):
        self.lines.append(line)
        if self.refuse is not None:
            raise self.refuse


class FakeEngine:
    def __init__(self, stream_size=None):
        self.stream_size = stream_size

    def alive(self):
        return True


@pytest.fixture
def daemon(monkeypatch):
    monkeypatch.setattr(model, "HYBRID_DRAIN_SECONDS", 0.0)
    monkeypatch.setattr(model, "HYBRID_STREAM_OPEN_WAIT", 0.05)
    return Daemon()


def test_the_controller_is_told_before_the_stream_closes(daemon):
    daemon._hybrid = FakeController()
    daemon._hybrid_streamed_4k = True
    daemon._camera_closing()
    assert daemon._hybrid.lines == ["drain"]
    # Told in time, a closed 4K stream leaves nothing behind.
    assert daemon._hybrid_streamed_4k is False


@pytest.mark.parametrize("refusal", [
    ValueError("unknown command"),              # a controller older than the command
    ValueError("the camera is not streaming"),
    OSError("opal-controller is not answering"),
])
def test_a_close_that_could_not_be_announced_keeps_the_4k_mark(daemon, refusal):
    daemon._hybrid = FakeController(refuse=refusal)
    daemon._hybrid_streamed_4k = True
    daemon._camera_closing()
    assert daemon._hybrid_streamed_4k is True
    assert model.hybrid_plan(0, after_4k=daemon._hybrid_streamed_4k) == "fresh"


def test_nothing_is_announced_without_a_controller(daemon):
    daemon._camera_closing()
    daemon._hybrid = FakeController(up=False)
    daemon._camera_closing()
    assert daemon._hybrid.lines == []


def test_the_controller_is_told_the_size_the_engine_opened(daemon):
    daemon._hybrid = FakeController()
    daemon._engine = FakeEngine(stream_size=(3840, 2160))
    # The output is 1080p; the camera itself streams what the engine reports.
    daemon._camera_opened(EngineConfig(width=1920, height=1080, in_width=3840, in_height=2160))
    assert daemon._hybrid.lines == ["resume 3840 2160"]
    assert daemon._hybrid_streamed_4k is True


def test_a_stream_below_4k_leaves_no_mark(daemon):
    daemon._hybrid = FakeController()
    daemon._engine = FakeEngine(stream_size=(1920, 1080))
    daemon._camera_opened(EngineConfig())
    assert daemon._hybrid.lines == ["resume 1920 1080"]
    assert daemon._hybrid_streamed_4k is False


def test_an_engine_that_never_reports_is_taken_at_its_configuration(daemon):
    daemon._hybrid = FakeController()
    daemon._engine = FakeEngine(stream_size=None)
    daemon._camera_opened(EngineConfig(width=1280, height=720))
    assert daemon._hybrid.lines == ["resume 1280 720"]


def test_studio_frames_from_stdin_are_no_camera_stream(daemon):
    daemon._hybrid = FakeController()
    daemon._engine = FakeEngine(stream_size=(1920, 1080))
    daemon._camera_opened(EngineConfig(input="-"))
    assert daemon._hybrid.lines == []


def test_an_older_controller_is_not_an_error(daemon):
    daemon._hybrid = FakeController(refuse=ValueError("unknown command"))
    daemon._engine = FakeEngine(stream_size=(1920, 1080))
    daemon._camera_opened(EngineConfig())


def test_the_daemon_puts_both_hooks_on_its_engine(daemon, monkeypatch, tmp_path):
    monkeypatch.setattr("opal_c1.daemon.find_engine", lambda: "/bin/true")
    monkeypatch.setattr("opal_c1.daemon.runtime_dir", lambda: tmp_path)
    engine = daemon._handle()
    assert engine.on_closing == daemon._camera_closing
    assert engine.on_started == daemon._camera_opened


# ---- the stored firmware: the microphone, closed for the first start ------

def _asound(tmp_path, usbid, status):
    sub = tmp_path / "card3" / "pcm0c" / "sub0"
    sub.mkdir(parents=True)
    (tmp_path / "card3" / "usbid").write_text(usbid + "\n")
    (sub / "status").write_text(status)
    other = tmp_path / "card0" / "pcm0c" / "sub0"
    other.mkdir(parents=True)
    (tmp_path / "card0" / "usbid").write_text("046d:0825\n")
    (other / "status").write_text("state: RUNNING\nowner_pid   : 1\n")
    return tmp_path


def test_an_open_microphone_is_seen_whoever_holds_it(tmp_path):
    proc = _asound(tmp_path, "03e7:f63d", "state: RUNNING\nowner_pid   : 4242\n")
    assert microphone.capture_open(proc=proc) is True
    # Another firmware's card is another card.
    assert microphone.capture_open(microphone.RAM_PRODUCT_ID, proc=proc) is False


def test_a_closed_microphone_and_a_missing_camera_are_not_open(tmp_path):
    assert microphone.capture_open(proc=_asound(tmp_path, "03e7:f63d", "closed\n")) is False
    assert microphone.capture_open(proc=tmp_path / "nothing") is False


def test_the_stored_firmwares_card_is_switched_off_and_on_unsaved():
    pw = FakePipeWire([card("input:analog-stereo", product="0xf63d")])
    assert microphone.switch_off(run=pw, which=everything) == microphone.SWITCHED_OFF
    assert microphone.switch_off(run=pw, which=everything) == microphone.ALREADY_OFF
    on = microphone.switch_on(run=pw, which=everything, product=microphone.FLASH_PRODUCT_ID)
    assert on == microphone.SWITCHED_ON
    sets = [argv for argv in pw.calls if argv[:2] == ["pw-cli", "set-param"]]
    assert [argv[4] for argv in sets] == ["{ index: 0, save: false }", "{ index: 1, save: false }"]


def test_switching_off_leaves_the_ram_firmwares_card_alone():
    pw = FakePipeWire([card("input:analog-stereo", product="0xf63b")])
    assert microphone.switch_off(run=pw, which=everything) == microphone.NO_CARD


def test_a_card_that_stays_on_is_a_failure():
    stubborn = FakePipeWire([card("input:analog-stereo", product="0xf63d")], obey=False)
    assert microphone.switch_off(run=stubborn, which=everything) == microphone.FAILED
    assert microphone.switch_off(run=stubborn, which=lambda _n: None) == microphone.NO_PIPEWIRE


@pytest.fixture
def flash(monkeypatch):
    """A daemon beside a camera on its stored firmware, with a microphone
    whose state the test sets."""

    class World:
        boot = "4-1:17"
        mic_open = True
        switched = []

    world = World()
    world.switched = []
    monkeypatch.setattr(modes, "camera_boot", lambda: world.boot)
    monkeypatch.setattr(modes, "on_flash_firmware", lambda: True)
    monkeypatch.setattr(microphone, "capture_open", lambda *a, **k: world.mic_open)

    def off(**_kw):
        world.switched.append("off")
        world.mic_open = False
        return microphone.SWITCHED_OFF

    def on(**kw):
        world.switched.append(("on", kw.get("product")))
        return microphone.SWITCHED_ON

    monkeypatch.setattr(microphone, "switch_off", off)
    monkeypatch.setattr(microphone, "switch_on", on)
    monkeypatch.setattr(model, "FLASH_MICROPHONE_SECONDS", 0.0)
    world.daemon = Daemon()
    return world


class FakeHandle:
    def __init__(self, world):
        self.world, self.config = world, None

    def stop(self):
        pass

    def start(self, config):
        self.world.switched.append("video")
        self.config = config


def _engine_up(world):
    import threading

    daemon = world.daemon
    daemon._engine = FakeHandle(world)
    daemon._engine_config = lambda from_stdin: EngineConfig(input="-" if from_stdin else "/dev/video0")
    before = set(threading.enumerate())
    daemon._engine_up(from_stdin=False)
    for thread in set(threading.enumerate()) - before:
        thread.join(timeout=2)


def test_a_daemon_outside_the_service_never_touches_the_microphone(flash):
    assert flash.daemon._flash_microphone_guard is False
    _engine_up(flash)
    assert flash.switched == ["video"]


def test_a_held_microphone_is_closed_for_the_first_video_start(flash):
    flash.daemon._flash_microphone_guard = True
    _engine_up(flash)
    assert flash.switched == ["off", "video", ("on", microphone.FLASH_PRODUCT_ID)]


def test_later_starts_in_the_same_boot_leave_the_microphone_alone(flash):
    flash.daemon._flash_microphone_guard = True
    _engine_up(flash)
    flash.mic_open, flash.switched[:] = True, []
    _engine_up(flash)
    assert flash.switched == ["video"]
    # The camera booted again: its first start is ahead of it once more.
    flash.boot, flash.switched[:] = "4-1:18", []
    _engine_up(flash)
    assert flash.switched == ["off", "video", ("on", microphone.FLASH_PRODUCT_ID)]


def test_a_closed_microphone_is_left_closed(flash):
    flash.daemon._flash_microphone_guard = True
    flash.mic_open = False
    _engine_up(flash)
    assert flash.switched == ["video"]
    # And that start counts: the microphone may be opened freely afterwards.
    flash.mic_open = True
    _engine_up(flash)
    assert flash.switched == ["video", "video"]


def test_under_the_controller_the_stored_firmwares_card_is_not_touched(flash):
    flash.daemon._flash_microphone_guard = True
    flash.daemon._hybrid = FakeController()
    _engine_up(flash)
    assert flash.switched == ["video"]


def test_the_microphone_comes_back_even_if_the_engine_does_not_start(flash, monkeypatch):
    flash.daemon._flash_microphone_guard = True
    monkeypatch.setattr(time, "sleep", lambda _s: None)

    class Broken(FakeHandle):
        def start(self, config):
            raise RuntimeError("engine exited immediately")

    import threading

    flash.daemon._engine = Broken(flash)
    flash.daemon._engine_config = lambda from_stdin: EngineConfig()
    before = set(threading.enumerate())
    with pytest.raises(RuntimeError):
        flash.daemon._engine_up(from_stdin=False)
    for thread in set(threading.enumerate()) - before:
        thread.join(timeout=2)
    assert flash.switched == ["off", ("on", microphone.FLASH_PRODUCT_ID)]
    # No clean start happened, so the next one is still the first.
    assert flash.daemon._flash_video_started is None


def test_a_microphone_left_off_by_a_killed_daemon_is_switched_on_at_start(flash, monkeypatch):
    monkeypatch.setattr(microphone, "stored_profile", lambda: None)
    flash.daemon._flash_microphone_repair()
    assert flash.switched == [("on", microphone.FLASH_PRODUCT_ID)]
    # A card the user switched off and saved that way is theirs.
    flash.switched[:] = []
    monkeypatch.setattr(microphone, "stored_profile", lambda: "off")
    flash.daemon._flash_microphone_repair()
    assert flash.switched == []
