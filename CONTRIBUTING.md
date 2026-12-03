# Contributing

Thanks for helping! Bug reports, model reports and pull requests are all welcome.

## Reporting

- **Bugs:** use the *Bug report* issue template. Include the console output, your OS, Python
  version, robot model (the line Dust Hunt prints on connect) and controller/transmitter.
- **Models:** use the *Model report* template so [docs/compatibility.md](docs/compatibility.md) can grow.
- **Never post** your `~/.roborock` file, device ids, account e‑mail, camera code, floor plans
  or camera images you don't want public.

## Development

```bash
git clone https://github.com/askebreeze/dust-hunt.git
cd dust-hunt
python3 -m venv .venv && .venv/bin/pip install -e .
.venv/bin/dusthunt --sim          # no robot movement
```

- Keep `--sim` working – it lets people (and CI) test without a robot.
- The code lives in `src/dusthunt/`; assets in `src/dusthunt/assets/`.
- User data must go to `paths.DATA` (`~/.dusthunt`), never next to the code.
- python-roborock is pinned to 7.x because Dust Hunt uses some of its internals
  (CLI context and device manager). Upgrades need testing against a real robot.
- Sprites are generated with `blender -b -P tools/build_models.py`; commit the PNGs, not the `.blend`.

## Pull requests

Small, focused PRs are easiest to review. Describe what you tested and on which robot model.
