# Security and privacy

## Reporting a vulnerability

Please do **not** open a public issue for security problems. Use GitHub's
*Report a vulnerability* (Security tab → Advisories) or e-mail askebris@gmail.com.

## What Dust Hunt stores

- Your Roborock login token in `~/.roborock` (written by python-roborock).
- The camera's video monitoring code in the macOS keychain (service `roborock-kamera`).
- Settings, high scores, calibration, a floor‑plan cache, recordings and photos in `~/.dusthunt/`.

Dust Hunt sends nothing anywhere except to Roborock (cloud and your robot on the local network),
exactly like the Roborock app. The live map web server only listens on `127.0.0.1`.

When asking for help, never share your `~/.roborock` file, device ids, account e‑mail, camera code
or private floor plans/images.
