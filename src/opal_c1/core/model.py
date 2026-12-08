"""Domain model: the facts of the hardware, as data.

The C1 runs one of two firmwares and cannot run both. Everything else in the
system is a consequence of that fact, so it lives here, once, as data that the
rest of the code consults instead of re-deriving in scattered branches.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

# USB identities. These are domain facts, not configuration: f63d is Opal's
# firmware (UVC + microphone), f63b is stock DepthAI firmware (XLink only),
# f63c is the Luxonis bootloader the device falls back to between the two.
USB_VID = "03e7"
PID_CALL = "f63d"
PID_STUDIO = "f63b"
PID_BOOTLOADER = "f63c"
# Opal's own firmware reports version 4.10 in bcdDevice, on flash (f63d) and
# equally when it has been booted into RAM by a host, where it enumerates
# under the generic f63b. Stock DepthAI firmware under f63b reports 1.00.
BCD_OPAL_FIRMWARE = "0410"

# Opal's firmware must not be asked to stream too soon after it enumerates.
# Measured on fw 4.10 (2026-11-18): with the video stream opened 3 s or 5 s
# after the device appeared, the firmware dropped off the bus one to two
# seconds into streaming and rebooted, 6 times out of 6; opened at 6, 7, 10
# and 15 s it streamed, 10 times out of 10. A supervisor that reopens the
# camera the moment it reappears therefore kills it again, every time: the
# "dies young" crash loop. Eight seconds leaves margin over the measured
# threshold.
CALL_STREAM_SETTLE_SECONDS = 8.0


def call_settle_remaining(seconds_since_enumeration: Optional[float]) -> float:
    """How much longer to wait before opening the Call-mode video stream.

    `None` means the bus could not say how long the camera has been there;
    the full settle time is then the only safe answer.
    """
    if seconds_since_enumeration is None:
        return CALL_STREAM_SETTLE_SECONDS
    return max(0.0, CALL_STREAM_SETTLE_SECONDS - seconds_since_enumeration)


class Mode(Enum):
    CALL = "call"
    STUDIO = "studio"

    @property
    def pid(self) -> str:
        return PID_CALL if self is Mode.CALL else PID_STUDIO


@dataclass(frozen=True)
class Capabilities:
    microphone: bool
    video_node: bool
    manual_focus: bool
    manual_white_balance: bool
    manual_exposure: bool
    looks: bool = True


CAPABILITIES = {
    Mode.CALL: Capabilities(
        microphone=True, video_node=True,
        manual_focus=False, manual_white_balance=False, manual_exposure=True,
    ),
    Mode.STUDIO: Capabilities(
        microphone=False, video_node=False,
        manual_focus=True, manual_white_balance=True, manual_exposure=True,
    ),
}

# Which control is reachable in which mode. This is the single routing table:
# anything that wants to know "can this mode do that" asks here, rather than
# keeping its own if-studio branch that can drift.
CALL_ONLY_CONTROLS = frozenset({
    "brightness", "contrast", "saturation", "hue", "sharpness",
})
SHARED_CONTROLS = frozenset({"exposure", "iso"})
STUDIO_ONLY_CONTROLS = frozenset({
    "focus", "wb", "af_region", "ae_region", "effect", "scene",
})
# What Call mode gains when Opal's firmware runs from RAM under a host
# controller ("hybrid"): the firmware then serves a control channel next to
# its UVC video and microphone, and every Studio control works over it.
# Each one was verified on the camera by its effect on the picture.
HYBRID_CALL_CONTROLS = frozenset(STUDIO_ONLY_CONTROLS)

# The camera's effect and scene programs, "off" first. Shared by both
# firmware paths; the names are the firmware's own.
EFFECTS = (
    "off", "mono", "negative", "solarize", "sepia", "posterize",
    "whiteboard", "blackboard", "aqua",
)
SCENES = (
    "off", "face_priority", "action", "portrait", "landscape", "night",
    "night_portrait", "theatre", "beach", "snow", "sunset", "steadyphoto",
    "fireworks", "sports", "party", "candlelight", "barcode",
)
# The 16:9 sensor area every Call-mode frame is scaled from. Regions are
# given in output-frame coordinates and aimed in these.
CALL_SENSOR_SIZE = (3840, 2160)


# How long a feed must live before a hybrid session counts as healthy, and
# what to do when feeds keep dying young under the controller.
HYBRID_HEALTHY_SECONDS = 30.0


# What a closed stream leaves in the firmware's video sender can stop the
# next stream from starting: after a 4K stream it always does. The daemon
# therefore tells opal-controller before it stops the engine ("drain": the
# camera stops feeding the sender), waits this long for the sender to run
# empty, and tells it again once the next engine has the stream open
# ("resume"). Measured with half a second: 32 streams closed this way, 12 of
# them 4K, and all 30 stream starts that followed were clean. 0.3 s and
# 1.5 s were clean too, 5 starts of 5.
HYBRID_DRAIN_SECONDS = 0.5
# How long a started engine is given to report its stream open before
# opal-controller is told anyway. The engine reports within its first read,
# a tenth of a second; only an engine older than the report never does.
HYBRID_STREAM_OPEN_WAIT = 4.0


# The camera's stored firmware resets about two seconds into the first video
# stream after it booted if its microphone has been streaming since the boot
# (a dictation tool that keeps inputs ready does that): 7 times in 7. Closed
# for that first start it was clean 12 times in 12, and afterwards a
# streaming microphone did no harm: switched on six seconds into the stream
# 3 times, and through 13 later stream starts. So the daemon
# closes the microphone for the first start after each boot of the camera,
# and switches it back on this long after the engine started.
FLASH_MICROPHONE_SECONDS = 6.0
# How often, and how many times, switching it back on is tried.
FLASH_MICROPHONE_RETRY_SECONDS = 1.5
FLASH_MICROPHONE_RETRIES = 8


# Run from RAM, the camera's firmware drops off the bus if its microphone is
# streaming in the seconds before the video is opened; with the video open a
# held microphone is harmless (opened 0.9 s and 2.9 s after the video, and
# held for 12 s, without a fault). The camera's sound card is therefore kept
# off through the boot and switched on this long after the feed starts.
HYBRID_MICROPHONE_SECONDS = 5.0
# Afterwards the card is looked at this often, in case WirePlumber was
# restarted and switched it off again, and this many failed attempts in a
# row are worth a line in the log.
HYBRID_MICROPHONE_CHECK_SECONDS = 10.0
HYBRID_MICROPHONE_FAILURES = 8


def hybrid_microphone_due(feed_seconds: float) -> bool:
    """Whether a hybrid feed has streamed long enough for the microphone to
    be switched on."""
    return feed_seconds >= HYBRID_MICROPHONE_SECONDS


# A controller session that ends by itself is restarted at once, so that it
# is not discovered at the start of a call. This many endings inside the
# window mean the session cannot be kept, and Call mode stops asking for it.
HYBRID_LOSS_WINDOW_SECONDS = 3600.0
HYBRID_LOSS_LIMIT = 3
# A camera that crashed out of a session is back on its stored firmware
# within about 20 s; one that takes longer than this was unplugged.
HYBRID_REBOOT_SECONDS = 45.0


def hybrid_losses_exceeded(loss_times, now: float) -> bool:
    """True when the controller's session has ended by itself too often."""
    recent = [t for t in loss_times if now - t <= HYBRID_LOSS_WINDOW_SECONDS]
    return len(recent) >= HYBRID_LOSS_LIMIT


def captures_4k(width: int, height: int, in_width: int = 0, in_height: int = 0) -> bool:
    """True if these settings make the camera itself stream 4K: the capture
    size is the output size unless a separate one is set."""
    return (int(in_width or width), int(in_height or height)) == CALL_SENSOR_SIZE


def hybrid_plan(strikes: int, after_4k: bool = False) -> str:
    """What Call mode should run on after `strikes` feeds in a row died
    young under opal-controller.

    "reuse": keep the controller's session (an engine restart must not cost
    the camera a reboot). "fresh": the session itself is suspect, start a
    new one. "flash": stop trying and use the camera's stored firmware,
    which gives up the extra controls but is what the camera ships with.

    `after_4k`: a 4K stream of this session was closed without the camera
    being told first (HYBRID_DRAIN_SECONDS). The firmware in RAM then drops
    off the bus about a second into its next stream, whatever the size
    (measured 6 times in 6; opal-controller's known limits). A reboot that
    is chosen costs half a minute; one that is suffered costs that, a strike
    and a frozen picture first. So such a session is never reused.
    """
    if strikes >= 4:
        return "flash"
    if strikes >= 2 or after_4k:
        return "fresh"
    return "reuse"


def to_sensor_region(region, frame_size, sensor_size=CALL_SENSOR_SIZE) -> tuple:
    """Scale an (x, y, w, h) region from output-frame to sensor pixels,
    clamped to the sensor and never empty."""
    x, y, w, h = (int(v) for v in region)
    fw, fh = max(1, int(frame_size[0])), max(1, int(frame_size[1]))
    sw, sh = sensor_size
    sx, sy = sw / fw, sh / fh
    X = max(0, min(sw - 1, int(x * sx)))
    Y = max(0, min(sh - 1, int(y * sy)))
    W = max(1, min(sw - X, int(w * sx)))
    H = max(1, min(sh - Y, int(h * sy)))
    return X, Y, W, H


# The LCM48/IMX582's three sensor configurations, read from the device
# itself (getConnectedCameraFeatures). These are the only frame geometries
# and rate ranges the Studio firmware can drive; Call mode's UVC firmware
# advertises its four 16:9 modes at a fixed 30 fps and nothing else.
SENSOR_CONFIGS = (
    # (width, height, min_fps, max_fps)
    (3840, 2160, 1.67, 42.0),   # 16:9 binned: feeds 720p through 4K
    (4000, 3000, 1.67, 30.0),   # 4:3, 12 MP
    (5312, 6000, 0.93, 10.0),   # near-full-res; the bus caps real delivery
)
CALL_FPS = 30.0

# What each mode can publish: (label, out_w, out_h, in_w, in_h). in 0 means
# capture at the output size; capturing 4K while publishing 1080p is what
# makes zoom lossless to 2x.
RESOLUTIONS_CALL = (
    ("720p", 1280, 720, 0, 0),
    ("1080p", 1920, 1080, 0, 0),
    ("1080p \u00b7 4K cap", 1920, 1080, 3840, 2160),
    ("1440p", 2560, 1440, 0, 0),
    ("4K", 3840, 2160, 0, 0),
)
RESOLUTIONS_STUDIO = RESOLUTIONS_CALL + (
    ("12 MP 4:3", 4000, 3000, 0, 0),
    # The 5312x6000 sensor config is real but RAW-only: an NV12 request at
    # that size is silently downgraded to 4000x3000 by the ISP (measured),
    # so offering it would only ever deliver garbage or an error.
)


def resolutions_for(mode: Mode) -> tuple:
    return RESOLUTIONS_CALL if mode is Mode.CALL else RESOLUTIONS_STUDIO


def _sensor_config_for(width: int, height: int):
    """Which sensor configuration serves a capture geometry."""
    for cw, ch, lo, hi in SENSOR_CONFIGS:
        if (width, height) == (cw, ch):
            return (cw, ch, lo, hi)
    # Everything 16:9 (and smaller) derives from the binned 4K config.
    return SENSOR_CONFIGS[0]


def fps_limits(mode: Mode, width: int, height: int) -> tuple:
    """(min_fps, max_fps) for a mode and capture geometry.

    Call mode's UVC descriptors advertise exactly 30 fps: the range
    collapses to a point. Studio follows the sensor configuration that
    serves the geometry.
    """
    if mode is Mode.CALL:
        return (CALL_FPS, CALL_FPS)
    _, _, lo, hi = _sensor_config_for(width, height)
    return (lo, hi)


def clamp_fps(mode: Mode, width: int, height: int, fps: float) -> float:
    lo, hi = fps_limits(mode, width, height)
    return max(lo, min(hi, float(fps)))


def controls_for(mode: Mode, extra: frozenset = frozenset()) -> frozenset:
    """Controls reachable in `mode`. `extra` is what the attached backend
    adds beyond the mode's own set (a hybrid Call backend adds focus)."""
    if mode is Mode.CALL:
        return CALL_ONLY_CONTROLS | SHARED_CONTROLS | (extra & HYBRID_CALL_CONTROLS)
    return STUDIO_ONLY_CONTROLS | SHARED_CONTROLS


def mode_for_identity(product_id: str, bcd_device: str) -> Optional[Mode]:
    """Which mode a camera with this USB identity is in.

    The product id alone no longer decides: f63b is stock DepthAI firmware
    (Studio) unless it reports Opal's firmware version, in which case it is
    Opal's firmware booted into RAM and behaves as Call mode does.
    """
    if product_id == PID_CALL:
        return Mode.CALL
    if product_id == PID_STUDIO:
        return Mode.CALL if bcd_device == BCD_OPAL_FIRMWARE else Mode.STUDIO
    return None


# Controls whose requested values should be replayed after the firmware
# reboots. Every mode switch (and every Studio engine restart) boots a fresh
# firmware with default settings, so without replay the camera silently
# reverts while status keeps claiming the old values. Regions are excluded
# deliberately: a tap-to-focus was aimed at a moment, not a policy.
STICKY_CONTROLS = frozenset({
    "brightness", "contrast", "saturation", "hue", "sharpness",
    "exposure", "iso", "focus", "wb", "effect", "scene",
})


# Controls the camera can drive itself. Asking for -1 hands one back to the
# firmware; exposure and ISO go back together, since the ISP owns them as a
# pair. Effect and scene have no automatic mode but do have an "off".
AUTO_CONTROLS = frozenset({"focus", "wb", "exposure", "iso"})
CONTROL_RESET = {**{key: -1 for key in AUTO_CONTROLS}, "effect": "off", "scene": "off"}


def restore_values(touched, sticky: dict, readback: dict) -> tuple:
    """What to send the camera to undo a request that touched `touched`.

    A key the user had set before goes back to that request. One they had
    never set returns to automatic (or its reset value): re-sending the
    hardware readback would instead pin an auto-exposed camera to manual at
    whatever value it happened to be reporting. A plain slider with no
    request and no automatic mode goes back to what the camera reported
    before the request, which is the only previous value there is.

    Returns (values, unknown): unknown lists keys with nothing to restore.
    """
    values, unknown = {}, []
    for key in touched:
        if key in sticky:
            values[key] = sticky[key]
        elif key in CONTROL_RESET:
            values[key] = CONTROL_RESET[key]
        elif key in readback:
            values[key] = readback[key]
        else:
            unknown.append(key)
    return values, unknown


def remember_applied(sticky: dict, applied: dict) -> None:
    """Record what the camera accepted as the user's standing requests.

    Exposure and ISO are one pair to the ISP: automatic covers both, and
    setting either by hand ends automatic for both. So a manual value for
    one withdraws a remembered "automatic" for the other; it would otherwise
    keep reporting auto for a control that is now fixed.
    """
    for key, value in applied.items():
        if key in STICKY_CONTROLS:
            sticky[key] = value
    for key, partner in (("exposure", "iso"), ("iso", "exposure")):
        value = applied.get(key)
        if isinstance(value, (int, float)) and value >= 0 and partner not in applied:
            if sticky.get(partner) == -1:
                del sticky[partner]


def sticky_for_mode(sticky: dict, mode: Mode, extra: frozenset = frozenset()) -> dict:
    """The subset of remembered requests that this mode can replay."""
    reachable = controls_for(mode, extra)
    return {
        key: value
        for key, value in sticky.items()
        if key in STICKY_CONTROLS and key in reachable
    }


def merge_reported(live: dict, sticky: dict) -> dict:
    """Combine hardware readback with remembered intent for status.

    An explicit request for automatic (-1) outranks whatever value the ISP
    reports while it hunts, and effect/scene have no readback at all — the
    remembered request is the only truth available.
    """
    out = dict(live)
    for key in ("focus", "wb", "exposure", "iso"):
        if sticky.get(key) == -1:
            out[key] = -1
    for key in ("effect", "scene"):
        if key in sticky:
            out[key] = sticky[key]
    return out


def refusal_reason(mode: Mode, control: str, extra: frozenset = frozenset()) -> Optional[str]:
    """Why `control` cannot be applied in `mode`, or None if it can."""
    if control in controls_for(mode, extra):
        return None
    if mode is Mode.CALL and control in HYBRID_CALL_CONTROLS:
        return (
            f"{control} needs Studio mode, or Call mode with the camera's "
            "firmware running under opal-controller; it is on its flash "
            "firmware now"
        )
    if control in STUDIO_ONLY_CONTROLS:
        return (
            f"{control} needs Studio mode; it is an XLink control the "
            "Call-mode firmware does not expose"
        )
    if control in CALL_ONLY_CONTROLS:
        return (
            f"{control} needs Call mode; Studio firmware has no UVC "
            "processing block for it"
        )
    return f"unknown control {control!r}"


@dataclass
class EngineConfig:
    """Everything the engine needs to know, in one place.

    This is the chokepoint that ends the argv-versus-control-socket split:
    spawn arguments and runtime commands are both derived from an instance of
    this, so a restarted engine always comes back with the full desired state
    rather than whichever subset happened to be on its command line.
    """

    input: str = "/dev/video0"          # a V4L2 node, or "-" for stdin
    output: str = "/dev/video10"
    normal_output: Optional[str] = None
    # Never pause the camera while unwatched. Set for hybrid Call mode,
    # where a stream that has been stopped does not reliably start again.
    keep_camera_on: bool = False
    width: int = 1920
    height: int = 1080
    # Capture size; 0 means same as the output. Capturing 4K while publishing
    # 1080p is what makes zoom lossless up to 2x.
    in_width: int = 0
    in_height: int = 0
    look: str = "none"
    strength: float = 0.5
    flip: int = 0                        # bit 0 mirror-h, bit 1 mirror-v
    overlay: Optional[str] = None
    overlay_x: int = 0
    overlay_y: int = 0
    overlay_w: int = 0
    overlay_h: int = 0
    overlay_opacity: float = 1.0
    lut_dir: Optional[str] = None
    zoom: float = 1.0
    pan_x: float = 0.0
    pan_y: float = 0.0
    clahe: float = 0.0
    # Background effect: blur strength (0 = off), style (0 smooth,
    # 1 bokeh), and replacement image.
    blur: float = 0.0
    blur_style: int = 0
    background: Optional[str] = None
    # Person segmentation: model file and device. The ONNX session is built
    # at engine startup, so changing either restarts the engine; None means
    # the engine's own default (the vendored MediaPipe model, on cpu).
    seg_model: Optional[str] = None
    seg_device: Optional[str] = None
    # The user's model chain: ((path, device), ...) plus one strength per
    # entry. Membership and devices are session facts (restart); strengths
    # are live protocol lines.
    models: tuple = ()
    model_strengths: tuple = ()

    # Fields whose change cannot be applied over the control socket: the
    # engine has to be restarted for them. Everything else is a live update.
    RESTART_FIELDS = (
        "input", "output", "normal_output", "keep_camera_on", "width", "height",
        "in_width", "in_height",
        "lut_dir", "seg_model", "seg_device", "models",
    )

    def needs_restart_from(self, other: "EngineConfig") -> bool:
        return any(
            getattr(self, f) != getattr(other, f) for f in self.RESTART_FIELDS
        )


def engine_cli_args(config: EngineConfig) -> list:
    """The engine's command line, derived from the config and nowhere else.

    Socket paths are the adapter's business; everything the engine needs to
    *reproduce a session* comes from here, which is why a restarted engine
    cannot come back missing settings: its argv and the runtime protocol are
    two projections of the same struct.
    """
    args = [
        "--input", config.input,
        "--output", config.output,
        "--width", str(config.width),
        "--height", str(config.height),
        "--look", config.look,
        "--strength", str(config.strength),
        "--flip", str(config.flip),
        "--overlay-rect",
        f"{config.overlay_x},{config.overlay_y},"
        f"{config.overlay_w},{config.overlay_h}",
        "--overlay-opacity", str(config.overlay_opacity),
    ]
    if config.normal_output:
        args += ["--normal-output", config.normal_output]
    if config.keep_camera_on:
        args.append("--keep-camera-on")
    if config.in_width and config.in_height:
        args += ["--in-width", str(config.in_width),
                 "--in-height", str(config.in_height)]
    if config.zoom != 1.0:
        args += ["--zoom", str(config.zoom)]
    if config.clahe > 0.0:
        args += ["--clahe", str(config.clahe)]
    if config.pan_x or config.pan_y:
        # Equals form: a negative pan as a separate token ("--pan-x -0.8")
        # reads to the argv parser as an unknown flag, and the engine dies
        # at spawn - measured in the field, not imagined.
        args += [f"--pan-x={config.pan_x}", f"--pan-y={config.pan_y}"]
    if config.blur > 0.0:
        args += ["--blur", str(config.blur)]
    if config.blur_style:
        args += ["--blur-style", str(config.blur_style)]
    if config.background:
        args += ["--background", config.background]
    if config.seg_model:
        args += ["--seg-model", config.seg_model]
    if config.seg_device:
        args += ["--seg-device", config.seg_device]
    for i, (path, device) in enumerate(config.models):
        strength = (
            config.model_strengths[i]
            if i < len(config.model_strengths) else 1.0
        )
        args += ["--model", f"{path}:{device}:{strength}"]
    if config.lut_dir:
        args += ["--lut-dir", config.lut_dir]
    if config.overlay:
        args += ["--overlay", config.overlay]
    return args


def engine_delta_lines(old: EngineConfig, new: EngineConfig) -> list:
    """Control-socket lines that turn a running engine's `old` into `new`.

    The only place protocol strings are composed. Restart-only differences
    are not expressible as lines — needs_restart_from decides that first.
    """
    lines = []
    if new.look != old.look:
        lines.append(f"look {new.look}")
    if new.strength != old.strength:
        lines.append(f"strength {new.strength}")
    if new.flip != old.flip:
        lines.append(f"flip {new.flip}")
    rect = (new.overlay_x, new.overlay_y, new.overlay_w, new.overlay_h)
    if rect != (old.overlay_x, old.overlay_y, old.overlay_w, old.overlay_h):
        lines.append("overlay-rect {} {} {} {}".format(*rect))
    if new.overlay_opacity != old.overlay_opacity:
        lines.append(f"overlay-opacity {new.overlay_opacity}")
    if new.overlay != old.overlay:
        lines.append(f"overlay {new.overlay or 'off'}")
    if new.zoom != old.zoom:
        lines.append(f"zoom {new.zoom}")
    if (new.pan_x, new.pan_y) != (old.pan_x, old.pan_y):
        lines.append(f"pan {new.pan_x} {new.pan_y}")
    if new.clahe != old.clahe:
        lines.append(f"clahe {new.clahe}")
    if new.blur != old.blur:
        lines.append(f"blur {new.blur}")
    if new.blur_style != old.blur_style:
        lines.append(f"blur-style {new.blur_style}")
    if new.background != old.background:
        lines.append(f"background {new.background or 'off'}")
    if len(new.model_strengths) == len(old.model_strengths):
        for i, (a, b) in enumerate(zip(old.model_strengths, new.model_strengths)):
            if a != b:
                lines.append(f"model-strength {i} {b}")
    return lines


@dataclass
class ControlsState:
    """Last known control values, plus which of them were explicit requests.

    `sticky` records what the user asked for (e.g. focus 150, effect sepia) so
    it can be replayed after the firmware reboots — Studio-mode settings die
    with the firmware on every exit or engine restart, and status must not
    keep claiming values the camera no longer holds.
    """

    live: dict = field(default_factory=dict)
    sticky: dict = field(default_factory=dict)
