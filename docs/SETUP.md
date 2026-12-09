# System setup

Every command that touches your system lives on this page, and only on
this page — the application itself never runs a privileged command and
never tells you to from inside the code. `decomposer doctor` diagnoses
what is missing and points here; you decide what to run.

## GUI dependencies

The panel needs PyGObject with GTK4 and libadwaita, plus
gtk4-layer-shell for the overlay surface.

```
# Arch
sudo pacman -S python-gobject gtk4 libadwaita gtk4-layer-shell

# or, inside the virtualenv
pip install 'decomposer[gui]'
```

A virtualenv sees the system PyGObject only if it was created with
`python -m venv --system-site-packages .venv`.

### KDE Plasma

The panel is the same layer surface under KWin, takes its colours from the
Plasma colour scheme, and is opened from the system tray: run the daemon
with `--tray` (the service below does), or bind a shortcut to
`decomposer toggle`. The Omarchy bar widget and menu entries do not apply.

## The virtual cameras (v4l2loopback)

decomposer publishes the processed frame to two devices:

- `/dev/video10`, **decomposer Send Flip**, follows the panel's SEND flips.
- `/dev/video11`, **decomposer Normal**, always removes SEND flips. Select
  this once in Meet or any other app that should be excluded.

Both outputs subscribe to v4l2loopback's client-usage event. After one priming
frame makes a device discoverable, decomposer converts and writes frames only
while an application is actually streaming from that device, plus a
keep-warm frame every 100 ms so that the first frame a newly connected viewer
receives (and its timestamp) is recent. With nothing streaming from either
output and the panel closed for five seconds, Call mode stops the camera
altogether and both outputs keep publishing the last frame; the camera starts
again the moment a viewer does. While a SEND flip is on and something is watching the
Normal camera, the engine renders that frame a second time without the flip,
so overlays and replacement backgrounds stay in place on both feeds.

The Normal camera is optional. When `/dev/video11` is missing, busy, or not a
loopback output, the daemon publishes the SEND camera alone and `decomposer
status` says so.

The module options pin both node numbers, name the devices, and set
`exclusive_caps=1` so camera clients negotiate them correctly.

The udev rule makes both devices report as cameras from the moment they are
created, by setting v4l2loopback's `keep_format` control. Without it they
report as output-only until decomposer publishes its first frame. PipeWire
inspects a device once, when it appears, so it would never offer them, and
applications that take their cameras from PipeWire (Chrome and Zoom's web
client on Omarchy) would not list them. `decomposer doctor` checks that
PipeWire offers both. The rule needs `v4l2-ctl` (package `v4l-utils`).

The rule is not the whole of it. PipeWire asks a camera for its formats the
first time any program looks at it, and keeps that answer for as long as the
node exists. An idle loopback reports itself as a camera but cannot list its
formats: the driver allows that only while decomposer is streaming to it. A
camera first looked at while idle (the C1 unplugged or still starting at
login, a browser already open) is therefore listed with no formats, and
browsers leave it out of their camera lists until WirePlumber creates the
node again. The daemon checks for this each time it starts the camera, and
restarts WirePlumber when it finds it, which interrupts audio for about a
second; it does so only when the cameras are invisible to browsers anyway.
Set `DECOMPOSER_PIPEWIRE_REPAIR=0` for the daemon to have it leave
WirePlumber alone.

PipeWire also lists the C1's own video node, as "Opal C1", and ranks it above
the virtual cameras, so applications pick it by default and then wait forever
for a camera that decomposer is holding. To stop PipeWire offering it:

```
install -Dm644 packaging/52-opal-c1-raw-camera.conf \
  ~/.config/wireplumber/wireplumber.conf.d/52-opal-c1-raw-camera.conf
systemctl --user restart wireplumber
```

With that file installed, applications that take their cameras from PipeWire
can use the C1 only through decomposer; remove it to get the raw camera back.

```
sudo install -m 0644 packaging/v4l2loopback.conf /etc/modprobe.d/
sudo install -m 0644 packaging/v4l2loopback-load.conf /etc/modules-load.d/
sudo install -m 0644 packaging/59-decomposer-loopback.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
sudo modprobe v4l2loopback
```

### Upgrading

The original modprobe file created `/dev/video10` only. To add the Normal
camera to an existing install, reinstall the file and reload the module while
no application holds either camera:

```
sudo install -m 0644 packaging/v4l2loopback.conf /etc/modprobe.d/
sudo modprobe -r v4l2loopback && sudo modprobe v4l2loopback
systemctl --user restart wireplumber
```

The last line makes PipeWire create the camera nodes afresh, for the reason
given above. `decomposer doctor` reports a camera PipeWire lists without
formats as "PipeWire knows the camera's format".

Until then everything keeps working on `/dev/video10`; `decomposer doctor`
lists the second node as absent rather than as a fault.

## udev rules

Grants your seat access to the C1 in both firmware personalities. The
`60-` prefix matters: it must run before `73-seat-late.rules` or the
uaccess tag never applies.

```
sudo install -m 0644 packaging/60-opal-c1.rules /etc/udev/rules.d/
sudo udevadm control --reload
```

## USB quirk (optional, recommended)

Disables USB3 link power management for the C1's Opal personality.
Myriad X devices are documented to misbehave under U1/U2 transitions;
the quirk is harmless when not needed.

```
sudo install -m 0644 packaging/decomposer-usb.conf /etc/tmpfiles.d/
sudo systemd-tmpfiles --create
```

## USB autosuspend (if the camera takes the USB controller down)

Install this if, some minutes after the camera is plugged in, everything on
the same USB 3 controller goes offline at once: the camera, and with a dock
its Ethernet and anything else at USB 3 speed. The kernel log names it:

```
journalctl -k | grep -E 'not responding|HC died'
xhci_hcd 0000:00:0d.0: xHCI host controller not responding, assume dead
xhci_hcd 0000:00:0d.0: HC died; cleaning up
```

The kernel suspends an idle USB device after two seconds. Seen on a
Thunderbolt 4 laptop with the camera behind a dock: the controller died 22
and 33 minutes after the camera attached, each time with the camera idle,
suspended and decomposer not running. The NO_LPM quirk above does not
prevent this (it was active for one of those deaths): it turns off the
link's brief U1/U2 states, not the suspend. With the rule below the same
setup ran about seven hours and through a suspend and resume without a
fault.

```
sudo install -m 0644 packaging/61-opal-c1-no-autosuspend.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
```

Then unplug the camera and plug it back in. The rule keeps the camera awake
for as long as it is plugged in, so it draws its idle power the whole time.

A controller that has died stays dead until it is restarted, and until then
the camera can only show its bootloader and loops (see USB 2 recovery; here
turning the plug over does not help). Restart it without a reboot by
rebinding its driver, using the address from the log line:

```
echo 0000:00:0d.0 | sudo tee /sys/bus/pci/drivers/xhci_hcd/unbind
echo 0000:00:0d.0 | sudo tee /sys/bus/pci/drivers/xhci_hcd/bind
```

## Run the daemon as a service (optional)

```
decomposer install-service       # writes a user unit, no privileges needed
systemctl --user enable --now decomposer
```

Away from Omarchy the unit runs `daemon --tray`, so the system tray has a
button for the panel. `install-service --no-tray` leaves it out, and
`--tray` forces it.

## Recommended: Call mode through opal-controller

Call mode normally runs the camera's stored firmware, which offers video and
the microphone but keeps focus and white balance automatic. With
[opal-controller](https://github.com/fidecastro/opal-controller) installed,
decomposer instead has it boot the camera's own, unmodified firmware into
RAM. The camera then presents the same video and microphone, plus a control
channel, and Call mode gains everything Studio has: manual focus and white
balance (each with an auto button), tap-to-focus, exposure metering regions,
effects and scenes. Nothing is written to the camera's flash; unplugging it
returns it to the stored firmware.

What stays Studio-only: frame rates above 30, the 4:3 12 MP mode and the
on-camera person mask.

This is the setup we recommend for calls: it is the only one in which the
camera's microphone and its full set of controls work together.

It has one limit: in this mode decomposer does not pause the camera.
**It stays on, light included, for as long as Call mode runs.**
Kept on, it ran three one-hour soaks and a real call without a fault.
Pausing through decomposer cost the session twice in 60 pauses, and a call
must not begin with a 40-second wait. A pause also closes the video stream
without the notice described next, which is now known to cost a session
sooner or later. `DECOMPOSER_HYBRID_PAUSE=1` lets you try pausing all the
same.

Changing the resolution restarts the video stream, not the camera. The
firmware in RAM has a weakness there: what a closed stream leaves in its
video sender stops a later stream from starting. After a 4K stream (the
"4K" and "1080p · 4K cap" sizes) it is the very next one, every time: the
camera drops off the USB bus about a second in. At the smaller sizes it is
a stream some closes later; in tests that opened and closed the video
without precautions, between the third and the eighteenth. decomposer
therefore tells opal-controller before it closes a stream, half a second
ahead, so that the sender is empty by then, and again once the next stream
is open. Closed that way, 88 streams were followed by 83 clean starts,
among them 22 stream starts in one session through decomposer, six of
them straight after a 4K stream. The tests and what is still unexplained
are in opal-controller's
[short account](https://github.com/fidecastro/opal-controller/blob/main/docs/knowledge-base/13-starting-and-stopping.md).

This needs opal-controller v1.1.0 or later. `decomposer doctor` says
which release is installed, and `decomposer setup-hybrid` updates an older
one: it fetches the release and builds it again, without touching the
camera. With an older one decomposer
starts the camera again after every 4K stream instead, which takes about
half a minute; it does the same if a 4K stream ended without notice, for
example because the engine crashed. If a stream at a smaller size ended
without notice, nothing is done at once. Should a later start then fail,
the controller's session ends in most cases and decomposer starts the
camera again; if the picture stays black instead, restart decomposer.

### Setting it up

```
decomposer setup-hybrid
```

It does the whole setup, says what each step involves and asks before
doing it. Steps already done are skipped, so it can be stopped and run
again; `decomposer setup-hybrid --check` only reports.

1. **Builds opal-controller.** It fetches the controller release this
   version of decomposer was tested with into
   `~/.local/share/decomposer/opal-controller`, builds it at low priority
   and installs `opalctl` in `~/.local/bin`. The controller needs one
   particular 2022 version of Luxonis's host library and compiles it: 77
   seconds on the laptop this was developed on, downloads included, and
   about 190 MB of disk. It needs git, CMake, Ninja, a C++17 compiler, Python 3
   with `venv`, and the development files of libusb-1.0 and zlib; it names
   whatever is missing and stops. It never asks for root.
2. **Installs the two microphone rules** described below into
   `~/.config/wireplumber/wireplumber.conf.d/`, and offers to restart
   WirePlumber so that they take effect.
3. **Copies the firmware out of your camera.** Opal's firmware cannot be
   distributed, so the only copy you may use is the one in the camera you
   own. The copy reads the camera's flash and writes nothing to it. For
   about a minute the camera is taken from decomposer, whose service is
   stopped, and started again once the files are there. The result is one file,
   `~/.local/share/opal-controller/opal-c1-flash.bin`, and three taken out
   of it beside it: `firmware.mvcmd`, `camTuning.bin` and `detection.blob`.
   Keep the first; publish none of them. This step needs
   [uv](https://docs.astral.sh/uv/) and the udev rules above.
4. **Done.** About 30 seconds after decomposer has started again,
   `decomposer status` shows `hybrid    on`, and the Call page of the panel
   has Focus and White balance rows.

From then on Call mode runs through the controller whenever `opalctl` and
the three files are there. There is no switch to set: having copied the
firmware out of your own camera is the choice. To go back to the stored
firmware without removing anything, set `DECOMPOSER_HYBRID=0` for the
daemon (`systemctl --user edit decomposer`, then under `[Service]`:
`Environment=DECOMPOSER_HYBRID=0`).

decomposer looks for `opalctl` on `PATH`, then at `~/.local/bin/opalctl`
(`DECOMPOSER_OPALCTL` names another place), and needs all three files.

To do the same by hand, or to use the controller without decomposer, the
controller's own guide is
[Getting your camera's firmware](https://github.com/fidecastro/opal-controller/blob/main/docs/GETTING-THE-FIRMWARE.md).

### The microphone rules

`setup-hybrid` installs both of these; this is what they are for, and how
to install them by hand.

Run this way the camera's microphone carries a generic USB name, and
applications list it as "Myriad VPU [Movidius Neural Compute Stick]". To
have it called "Opal C1 Microphone":

```
install -Dm644 packaging/51-opal-c1-microphone.conf \
  ~/.config/wireplumber/wireplumber.conf.d/51-opal-c1-microphone.conf
systemctl --user restart wireplumber
```

**Install this one too; it protects the boot.** The firmware in RAM drops off
the USB bus if the computer is streaming the camera's microphone in the
seconds before the video is opened. PipeWire's own brief look at a new
microphone is survived, narrowly. A program that keeps the microphone open
is not: a dictation tool that holds inputs ready, a recorder, a call already
running. Each boot then dies about three seconds in, and decomposer ends up
on the stored firmware. The rule below makes the RAM-booted camera's sound
card start switched off, and decomposer switches it on five seconds after
the video starts, when a held microphone is harmless:

```
install -Dm644 packaging/53-opal-c1-microphone-after-video.conf \
  ~/.config/wireplumber/wireplumber.conf.d/53-opal-c1-microphone-after-video.conf
systemctl --user restart wireplumber
```

Three things to know about it:

- The microphone appears in applications about five seconds after the
  picture, not with it. `decomposer status` says `mic off` until then.
- Restarting WirePlumber during a session switches the microphone off
  again; decomposer switches it back on within about ten seconds.
- It applies only to the firmware booted into RAM. The stored firmware
  needs no rule; see below.
- WirePlumber remembers a sound-card profile chosen by hand (in pavucontrol,
  say) and restores it the moment the card appears, ahead of this rule. If
  you ever choose one for the camera, the protection is gone until the
  camera's line is removed from `~/.local/state/wireplumber/default-profile`.
  `decomposer doctor` reports both a missing rule and a stored profile.

Running `opalctl` yourself, without decomposer, leaves the microphone off
with this rule installed. Switch it on in your sound settings (the card's
profile), or run `pw-cli set-param <card id> Profile '{ index: 1, save: false }'`.

### The microphone on the camera's own firmware

The stored firmware has a narrower form of the same weakness, and it
matters with or without opal-controller: if a program has held the
microphone open since the camera booted (a dictation tool that keeps
inputs ready does), the camera resets about two seconds into its first
video stream, and again after every reboot that follows. Measured 7 times
in 7. With the microphone closed for that first start the camera was clean
12 times in 12, and from then on a streaming microphone did no harm.

decomposer therefore looks before it starts the video on the stored
firmware. If this is the first start since the camera booted and some
program has the microphone open, it switches the camera's sound card off,
starts the video, and switches the card back on six seconds later. Nothing
is saved, and nothing is installed for it. What you may notice: a program
that was recording from the camera's microphone loses it for those
seconds, once per boot of the camera. `DECOMPOSER_MICROPHONE_GUARD=0`
switches this off.

It protects the video that decomposer starts. A program that opens the
camera directly, while decomposer is not running, is not covered.

If the controller cannot start, or its session keeps ending, decomposer says
so in `decomposer status` and runs Call mode on the stored firmware.
`decomposer status` shows `hybrid` when it is in use.

Entering Call mode this way takes about 15 seconds longer the first time:
the camera reboots into RAM and the firmware is given time to settle before
anything asks it to stream. An engine restart does not repeat that.

Autofocus in this mode is done by opal-controller, not by the firmware. It
sweeps the lens once (about three seconds, when the camera first streams),
holds the sharpest position, and every 15 seconds tries one lens step either
side, too small to see, following it only if the picture gets clearly
sharper. The Focus row's auto button starts a new sweep; a tap on the
preview focuses on that spot, and auto undoes the tap.

## USB 2 recovery

If the C1 repeatedly enumerates as `03e7:f63c` (its bootloader), vanishes
and comes back, its USB 3 link is not working. The bootloader speaks USB 2;
the firmware needs USB 3 and does not fall back, so the camera loops.

**First, turn the USB-C plug over at the camera end** and plug it back in.
Each orientation uses different wires for USB 3, and one side can fail
alone: this cured hours of looping with the camera's own cable. Then try
the laptop end, another cable that carries USB 3 data, and a direct port.

If other devices on the same port or dock went offline at the moment the
looping began, the USB controller itself has died and no cable will help:
see USB autosuspend above.

If USB 3 cannot be had, an explicit USB 2 Studio connection may work:

```
DECOMPOSER_USB_SPEED=high decomposer daemon --mode studio --width 1280 --height 720 --fps 15
```

This waits for three seconds of stable bootloader enumeration, then boots
DepthAI into RAM without changing the stored Opal firmware. The lower
resolution and frame rate fit USB 2 bandwidth. Studio mode has no camera
microphone. For a user service, add `Environment=DECOMPOSER_USB_SPEED=high`
under `[Service]` and use the same mode, dimensions, and frame rate in
`ExecStart`. Preserve any custom virtual-camera output paths.

## Arch packaging

`packaging/PKGBUILD` is a starting point for an AUR package that
installs all of the above in their system locations.
