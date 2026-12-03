# Dust Hunt 🧹🎮

**FPV driving, AR games, a drone‑style OSD and 3D maps for Roborock robot vacuums.**

Drive your robot vacuum like an FPV drone – with a game controller or a real RC transmitter –
watch its live camera with a Betaflight‑style OSD, chase dust bunnies in augmented reality on
your actual floor plan, record clips for Reels/TikTok, and explore your home as a 3D map.

> **Not affiliated with Roborock.** "Roborock" is a trademark of Beijing Roborock Technology Co., Ltd.
> This is an unofficial hobby project built on the community library
> [python-roborock](https://github.com/Python-roborock/python-roborock). Use it at your own risk.

| FPV with drone OSD | Dust Hunt on the floor plan |
| --- | --- |
| ![FPV view with a Betaflight-style OSD](docs/images/fpv.png) | ![Dust Hunt map mode with dust bunnies](docs/images/map.png) |
| ![Mode menu](docs/images/menu.png) | ![Settings menu](docs/images/settings.png) |

<img src="docs/images/ar_vertical.png" alt="Dust Hunt AR in 9:16 portrait format" width="270" align="right">

*Screenshots show a made-up apartment and a synthetic camera image, generated with
`python tools/make_screenshots.py`. On the right: AR mode in 9:16 format.*

## Features

| Tool | Command | What it does |
| --- | --- | --- |
| **Dust Hunt** | `dusthunt` | A maze‑chase game on your real floor plan: collect dust, grab Super Suction orbs, avoid the dust bunnies. Modes: **Map**, **AR** (objects drawn into the camera image) and **Freestyle**. |
| **Dust Hunt 9:16** | `dusthunt-vertical` | The same in portrait format for phones, Reels and TikTok. |
| **FPV** | `dusthunt-fpv` | Drive with live video and a drone OSD (battery, link quality, compass, speed, throttle, home arrow, warnings). |
| **3D map** | `dusthunt-map3d` | Builds an interactive 3D model of your home from the robot's laser map. |
| **Live map** | `dusthunt-livemap` | The 3D map in your browser with the robot's live position, heading, path and battery. |
| **RC setup** | `dusthunt-rc-setup` | Learns the channel layout of an EdgeTX/OpenTX transmitter (e.g. Radiomaster TX16S). |

Also: suction control while driving, built‑in screen recording with game sound (the REC indicator
is never in the video), a settings menu (speeds, expo, OSD, difficulty, recording quality, players…),
high scores per player, and automatic adaptation to your Roborock model.

## Requirements

- **A Roborock robot vacuum** using the "V1" protocol (most S‑series and similar models) and the
  Roborock app (not Mi Home). Remote control (manual driving) must be supported by the model –
  the tools check this and tell you. Live video needs a model with **video monitoring**
  (e.g. S6 MaxV, S7 MaxV, S8 MaxV Ultra, Qrevo MaxV). See [docs/compatibility.md](docs/compatibility.md).
- **Python 3.11+**. Developed and tested on **macOS** (Apple Silicon). Linux/Windows may work
  but are untested; see [Platform notes](#platform-notes).
- **ffmpeg** for screen recording (`brew install ffmpeg` on macOS).
- **A controller**: a PlayStation/Xbox gamepad, or an RC transmitter in *USB Joystick (HID)* mode
  ([docs/rc-transmitter.md](docs/rc-transmitter.md)).

## Installation

```bash
python3 -m venv ~/.venvs/dusthunt
~/.venvs/dusthunt/bin/pip install git+https://github.com/askebreeze/dust-hunt.git
```

Or from a clone: `pip install .` (use `pip install -e .` while developing).
With [pipx](https://pipx.pypa.io): `pipx install git+https://github.com/askebreeze/dust-hunt.git`.

## Getting started

1. **Log in** with the e‑mail of your Roborock app account. Roborock e‑mails you a one‑time code:
   ```bash
   dusthunt-login you@example.com
   ```
   The login is stored in `~/.roborock` (delete it to log out).
2. **Try it without moving the robot** – the simulation uses your real floor plan:
   ```bash
   dusthunt --sim
   ```
3. **Play for real.** Clear the floor of cables and small objects, keep kids and pets in mind, then:
   ```bash
   dusthunt
   ```
   The first time you use the camera you are asked for the *video monitoring* code (PIN or
   pattern) you set in the Roborock app. On macOS it is stored in the keychain.
4. **Calibrate AR** once per robot model: in AR mode press **Create/Share** and use the right stick
   until the blue wall dots line up with the bottom of the real walls (L1/R1 adjust the delay).

## Controls

**Game controller** (PlayStation names, Xbox in brackets)

| Control | Action |
| --- | --- |
| R2 / L2 (RT / LT) | throttle / reverse |
| Left stick | steer (and forward/back) |
| Square (X) | turbo |
| Circle (B) | stop |
| Cross (A) | start / play again (FPV: robot says "I'm here") |
| D‑pad up/down | suction level (your model's levels, plus Off) |
| Touchpad or L3 / `R` key | start/stop recording |
| R1 (RB) | save a camera photo |
| Create/Share | AR calibration |
| Triangle (Y) | return to the dock and quit |
| Options (Start) | back to menu / quit |

**RC transmitter, drone Mode 2** – right stick drives (pitch) and turns (roll), left stick sets the
speed limit (throttle) and also turns (yaw). Switches: **ARM**, **TURBO**, **SUCTION** (3‑position),
**RECORD**. Arming works like Betaflight: switch must have been off, throttle at the bottom.
Details in [docs/rc-transmitter.md](docs/rc-transmitter.md).

## Command‑line options

| Option | Tools | Meaning |
| --- | --- | --- |
| `--sim` | dusthunt, dusthunt-fpv | Simulation – the robot does not move |
| `--map` / `--ar` / `--freestyle` | dusthunt | Skip the menu and start that mode |
| `--robot "Name"` | all | Choose a robot if the account has several |
| `--room "Living room"` | dusthunt | Play in one room only |
| `--time 120` | dusthunt | Game time in seconds (overrides the setting) |
| `--no-camera` | dusthunt, dusthunt-fpv | No live video |
| `--no-rec-audio` | dusthunt | Record without sound |
| `--pan -0.7` | dusthunt-vertical | Move the 9:16 crop left/right (−1…1) |
| `--no-open` | dusthunt-map3d, dusthunt-livemap | Don't open the browser |

Most behaviour is set in the in‑game **Settings** menu (saved in `~/.dusthunt/settings.json`).

## Where your data is

Everything stays on your computer:

| What | Where |
| --- | --- |
| Roborock login | `~/.roborock` (python-roborock) |
| Settings, high scores, RC mapping, AR calibration, floor‑plan cache | `~/.dusthunt/` |
| Recordings / photos | `~/.dusthunt/recordings/`, `~/.dusthunt/photos/` |
| Camera code | macOS keychain, service `roborock-kamera` |

Set `DUSTHUNT_HOME` to use another folder. Nothing is uploaded by Dust Hunt itself. Commands and
live video go through Roborock's own servers/local network exactly as with the Roborock app.

## Safety

- The robot really moves. Drive carefully, especially near stairs, pets and children.
- With suction on, Dust Hunt starts a normal cleaning run and takes it over with remote control.
  If the program crashes or loses the connection, the robot may **continue cleaning on its own** –
  stop it in the Roborock app or with the button on the robot.
- The camera shows your home. Think twice before sharing recordings or screenshots publicly.

## Platform notes

Developed on macOS. On other systems: the camera code is asked for in the terminal (and not
stored), recordings use `libx264` instead of the macOS hardware encoder, the OSD uses pygame's
default font, and the login code is typed in the terminal. Please report what works for you.

## Troubleshooting

- **"No supported Roborock found"** – log in again with `dusthunt-login`; models using a newer
  protocol (e.g. some Q‑series) are not supported.
- **"does not support remote control"** – your model has no manual driving. The 3D and live maps still work.
- **Only a few dust / "the robot seems shut in"** – the robot is in an area it cannot leave (closed door?).
- **Camera does not start** – check the video monitoring code in the Roborock app. Test with `dusthunt-camera-test`.
- **Left/right swapped** – Settings → Invert left/right.
- **Program hangs on exit** – please open an issue with the console output.

## Rebuilding the screenshots and 3D figures

The README screenshots come from a made-up apartment, so no real home is shown:

```bash
python tools/make_screenshots.py
```


The dust bunny, dust, Super Suction and robot sprites are made with Blender from a script:

```bash
blender -b -P tools/build_models.py
```

## Contributing

Bug reports, model compatibility reports and pull requests are welcome – see
[CONTRIBUTING.md](CONTRIBUTING.md).

## License and credits

MIT © 2026 [askebreeze](https://github.com/askebreeze) · askebris@gmail.com – see [LICENSE](LICENSE).

Built on the shoulders of [python-roborock](https://github.com/Python-roborock/python-roborock) (Apache‑2.0),
[vacuum-map-parser-roborock](https://github.com/PiotrMachowski/Python-package-vacuum-map-parser-roborock) (Apache‑2.0),
[aiortc](https://github.com/aiortc/aiortc) (BSD), [pygame-ce](https://pyga.me) (LGPL),
[three.js](https://threejs.org) (MIT, loaded from a CDN by the 3D map) and [Blender](https://www.blender.org).
Developed with AI assistance (Claude by Anthropic).
