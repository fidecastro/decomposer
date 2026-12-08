<p align="center">
  <img src="docs/img/mark.png" width="140" alt="the decomposer mark">
</p>

<h1 align="center">decomposer</h1>

<p align="center"><em>Linux software for the Opal C1 webcam.</em></p>

---

The Opal C1 was the best webcam you could buy, and then its maker moved on.
The software that made it special runs only on Macs, and it hasn't seen
much love in years. Plug the camera into a Linux box and it pretends to be
an ordinary webcam. The good parts stay locked inside.

decomposer opens them up. The looks, the manual focus, the background
blur, the frame rates the sensor could always do but was never asked to.
It gives the camera the second life it deserves.

<p align="center">
  <img src="docs/img/desktop-2.png" width="900" alt="decomposer on an Omarchy desktop: the panel dropped from the bar, over the tiling">
</p>

It is built for [Omarchy](https://omarchy.org). The panel drops from the
bar, follows your theme, and stays out of the way. There is also a plain
command line for everything, so nothing depends on the panel being open.

## How it was made

No modified firmware: the camera runs exactly what Opal shipped, and
nothing is ever written to it. Two AI agents, Fable and Grok, sat with the
camera and asked its endpoints questions until the answers made sense: what
the USB descriptors admit to, what the hidden XLink server will say, what
the sensor claims it can do and what it actually delivers. Every feature
here is built on a measured answer, and the measurements are written down.

The optional controller goes further, and came from carefully studying the
firmware and the hardware quirks around it: the pipeline the camera ships
with, how it boots, what makes it fall off the bus and what brings it back.

The color looks are the real Composer looks. They were extracted by
photographing test charts through Opal's own app and distilling the
difference into lookup tables. Zero guesswork, zero round-trip error.

## What it can do

Everything is listed in **[docs/FEATURES.md](docs/FEATURES.md)** — the
two capture modes, the looks, background blur and bokeh, your own ONNX
models over the feed, and the rest.

Out of the box, the camera makes you choose:

| | Microphone | Manual focus, white balance, tap-to-focus, effects | Frame rates above 30, 12 MP |
|---|---|---|---|
| **Call mode** | yes | no | no |
| **Call mode with opal-controller** | yes | **yes** | no |
| **Studio mode** | no | yes | yes |

Call mode and Studio mode are two firmwares, and the camera runs one at a
time. That is how it was built, and decomposer alone cannot change it. The
middle row is the way around it, and **if you use the camera for calls it
is the setup we recommend.**

## Get it running

There are two steps. The first gives you decomposer. The second adds
opal-controller and takes a few minutes, once.

### 1. decomposer

```
git clone https://github.com/fidecastro/decomposer
cd decomposer && cargo build --release --manifest-path engine/Cargo.toml
python -m venv .venv && .venv/bin/pip install -e .
.venv/bin/decomposer doctor        # tells you exactly what is missing
.venv/bin/decomposer daemon        # SEND /dev/video10 + Normal /dev/video11
```

`doctor` walks the whole stack and points at what is missing. Every
command that touches your system lives in
**[docs/SETUP.md](docs/SETUP.md)** — the app never runs a privileged
command, and never asks you to from inside the code.

### 2. opal-controller

[opal-controller](https://github.com/fidecastro/opal-controller) is a
separate small program that decomposer drives for you. It starts the
camera's own, unmodified firmware from RAM instead of from the camera's
storage. Started that way the same firmware also answers commands, so Call
mode keeps the microphone and gains the controls. Nothing is written to
the camera: unplug it and it is exactly as it was.

One command sets it up:

```
decomposer setup-hybrid
```

It says what each step involves and asks before doing it. Steps already
done are skipped, so you can stop and run it again, and
`decomposer setup-hybrid --check` only reports.

| Step | What happens | Takes |
|---|---|---|
| Build the controller | Fetches the controller release this version of decomposer was tested with, builds it and installs `opalctl` in `~/.local/bin`. | about 1.5 minutes, 190 MB of disk |
| Microphone rules | Installs two WirePlumber rules: one names the microphone "Opal C1 Microphone", the other keeps it closed while the camera starts. | seconds |
| Copy the firmware | Reads the firmware out of your own camera into `~/.local/share/opal-controller/`. Opal's firmware cannot be distributed, so nobody can hand it to you. decomposer's service is stopped for this and started again. | about a minute |

What it needs, and it names whatever is missing:

- The camera on a **USB 3 port**. The controller refuses to start it at
  USB 2 speed.
- git, CMake, Ninja, a C++17 compiler, Python 3 with `venv`, the
  development files of libusb-1.0 and zlib, and
  [uv](https://docs.astral.sh/uv/).
- The udev rules from [docs/SETUP.md](docs/SETUP.md#udev-rules). It never
  asks for root.

About 30 seconds after decomposer starts again, `decomposer status` shows
`hybrid    on`.

### Using it

There is nothing to switch on. From then on Call mode runs through the
controller whenever the controller and the firmware files are there.

- **In the panel**, the Call page has Focus and White balance rows, each
  with an Auto button, and you can click the preview to focus there.
- **On the command line**:

  ```
  decomposer set --focus 140           # 0-255; -1 hands focus back to the camera
  decomposer set --wb 4200             # kelvin; -1 for automatic
  decomposer set --af-region X,Y,W,H   # focus on part of the frame
  decomposer set --effect mono
  decomposer status                    # the "hybrid" line says what Call mode runs on
  ```

Three things to know:

- **The camera stays on**, light included, for as long as Call mode runs.
  decomposer does not pause it in this mode.
- **Starting takes about half a minute.** The camera has to rest on its
  stored firmware before the controller starts it, and decomposer waits
  for that itself.
- **It falls back by itself.** If the controller cannot start the camera,
  or keeps losing it, Call mode returns to the camera's stored firmware
  and `decomposer status` says so. You keep video and the microphone, and
  lose the extra controls until the next start.

To go back to the stored firmware without removing anything, set
`DECOMPOSER_HYBRID=0` for the daemon.
[docs/SETUP.md](docs/SETUP.md#recommended-call-mode-through-opal-controller)
has every step in full, the reasons behind them, and how to do the same by
hand. `decomposer doctor` tells you where you are at any point.

## The bar widget

The repo doubles as an **Omarchy plugin**: `manifest.json` and
`BarWidget.qml` at the root give the bar a pixel-mark button that
toggles the panel. Install it from the Omarchy plugin marketplace, or
locally with `decomposer install-plugin --add-to-bar`. The widget runs
`decomposer toggle`, so the app itself needs to be installed either way.

## Agents and developers

Read **[docs/ENGINEERING.md](docs/ENGINEERING.md)** to know more: the
hard questions this camera asked back, and exactly how each one was
answered. The raw lab notes live in
[docs/camera-notes.md](docs/camera-notes.md).

---

*decomposer is not affiliated with Opal. It exists because the C1 is too
good a camera to leave behind.*
