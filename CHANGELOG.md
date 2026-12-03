# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/)
and the project uses [Semantic Versioning](https://semver.org/).

## [0.1.0] – 2026-12-03

First public release.

### Added
- **Dust Hunt**: maze‑chase game on the real floor plan with Map, AR and Freestyle modes, 16:9 and 9:16 layouts.
- **FPV** driving with live camera and a Betaflight‑style OSD (battery, link quality, compass, speed,
  throttle, home arrow, warnings).
- Game controller and RC transmitter (EdgeTX/OpenTX USB joystick, Mode 2) support with Betaflight‑style arming.
- Suction control while driving.
- Built‑in recording to MP4 with game sound; the REC indicator is never in the video.
- Settings menu: driving, game, display, recording, sound and players.
- 3D map and live 3D map of the home in the browser.
- Automatic adaptation to the robot model (remote control, camera, suction levels); `--robot` selection.
- Blender‑made sprites for the dust bunnies, dust, Super Suction and robot.
- README screenshots generated from a made‑up apartment (`tools/make_screenshots.py`).
