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

### The camera at its best: Call mode with opal-controller

Out of the box, the camera makes you choose. Call mode has the microphone
but leaves focus and white balance to the camera. Studio mode has every
control and no microphone. That is how the firmware stored on the camera
works, and decomposer alone cannot change it.

[opal-controller](https://github.com/fidecastro/opal-controller) can. It
starts the camera's own, unmodified firmware from RAM, where the firmware
also answers commands. With it, Call mode keeps the microphone **and** gets
manual focus and white balance, tap-to-focus, exposure regions and effects.
The controller also focuses the lens itself and then holds it still, which
on our test scene was sharper than the camera's own autofocus.

**If you use the camera for calls, this is the setup we recommend.** What
it asks of you:

- About half an hour, once: build the controller and copy the firmware out
  of your own camera. Nobody can hand you that file, and nothing is written
  to the camera to get it. The controller's guide,
  [Getting your camera's firmware](https://github.com/fidecastro/opal-controller/blob/main/docs/GETTING-THE-FIRMWARE.md), covers
  all of it.
- The camera stays on, light included, while Call mode runs.

decomposer works without it, and it is off until you switch it on:
[docs/SETUP.md](docs/SETUP.md#recommended-call-mode-through-opal-controller)
has the steps, and `decomposer doctor` tells you which are done.

## Get it running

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
