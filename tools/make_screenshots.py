"""Makes the README screenshots from a made-up apartment – no real home, map or camera image.

Run from the repository root (with the package installed):
  python tools/make_screenshots.py

It writes a synthetic floor plan and a synthetic night-camera image into a temporary
DUSTHUNT_HOME, runs Dust Hunt in simulation and saves the images in docs/images/.
"""

import base64
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "images"
ROOMS = {16: "Living room", 17: "Kitchen", 18: "Hall", 19: "Bedroom", 20: "Office", 21: "Kids room"}


def floor_plan():
    """A 13 x 8.5 m apartment, 5 cm per pixel, in the format Dust Hunt caches."""
    w, h = 260, 170
    g = bytearray(w * h)

    def rect(x0, y0, x1, y1, v):
        for y in range(y0, y1):
            for x in range(x0, x1):
                g[y * w + x] = v

    rooms = {16: (10, 80, 130, 160), 17: (130, 80, 220, 160), 18: (10, 60, 250, 80),
             19: (10, 10, 100, 60), 20: (100, 10, 170, 60), 21: (170, 10, 250, 60)}
    for rid, (x0, y0, x1, y1) in rooms.items():
        rect(x0, y0, x1, y1, (rid << 3) | 7)
    # walls (2 px) around every room
    for x0, y0, x1, y1 in rooms.values():
        rect(x0 - 2, y0 - 2, x1 + 2, y0, 1)
        rect(x0 - 2, y1, x1 + 2, y1 + 2, 1)
        rect(x0 - 2, y0, x0, y1, 1)
        rect(x1, y0, x1 + 2, y1, 1)
    # doors (90 cm) from the hall and between living room and kitchen
    for x0, x1, y in ((40, 58, 79), (150, 168, 79), (40, 58, 59), (120, 138, 59), (200, 218, 59)):
        rect(x0, y - 2, x1, y + 2, (18 << 3) | 7)
    rect(128, 100, 132, 130, (16 << 3) | 7)
    # furniture seen by the lidar
    rect(20, 140, 70, 152, 16 << 3)   # sofa
    rect(150, 120, 190, 140, 17 << 3)  # table
    rect(20, 20, 60, 50, 19 << 3)      # bed
    rect(110, 20, 150, 30, 20 << 3)    # desk
    rect(200, 20, 240, 32, 21 << 3)    # bunk bed
    return {"raw": base64.b64encode(bytes(g)).decode(), "w": w, "h": h, "left": 400, "top": 400,
            "names": {str(k): v for k, v in ROOMS.items()}, "charger": [24.0, 92.0],
            "robot": [70.0, 120.0, 0.0]}


def camera_image(path):
    """A grey 'night vision' corridor seen from floor level."""
    random.seed(4)
    W, H = 640, 480
    im = Image.new("L", (W, H), 30)
    d = ImageDraw.Draw(im)
    vx, vy = 330, 250
    d.polygon([(0, H), (W, H), (vx + 60, vy), (vx - 60, vy)], fill=120)          # floor
    d.polygon([(0, 0), (vx - 60, vy - 140), (vx - 60, vy), (0, H)], fill=70)       # left wall
    d.polygon([(W, 0), (vx + 60, vy - 140), (vx + 60, vy), (W, H)], fill=55)       # right wall
    d.rectangle([vx - 60, vy - 140, vx + 60, vy], fill=40)                         # far wall
    d.rectangle([vx - 22, vy - 110, vx + 22, vy], fill=95)                         # doorway
    for i in range(-6, 7):                                                         # floor boards
        d.line([(vx + i * 10, vy), (W / 2 + i * 160, H)], fill=105, width=2)
    d.polygon([(40, 330), (210, 300), (210, 360), (40, 420)], fill=85)             # sofa side
    im = im.filter(ImageFilter.GaussianBlur(2))
    px = im.load()
    for y in range(H):                                                             # noise + vignette
        for x in range(W):
            r = ((x - W / 2) ** 2 + (y - H / 2) ** 2) ** 0.5 / (W / 1.6)
            px[x, y] = max(0, min(255, int(px[x, y] * (1.15 - r * 0.7) + random.gauss(0, 6))))
    im.convert("RGB").save(path)


def run(home, args, name, seconds):
    env = dict(os.environ, DUSTHUNT_HOME=str(home), SDL_VIDEODRIVER="dummy", SDL_AUDIODRIVER="dummy")
    cmd = [sys.executable, "-m", "dusthunt", "--sim", "--test-image", "--test-seconds", str(seconds),
           "--fake-name", "Dust Hunt"] + args
    subprocess.run(cmd, env=env, check=True, capture_output=True)
    shutil.move(home / "dusthunt-test.png", OUT / name)
    print("  ", name)


def settings_image(home):
    code = (
        "import pygame; pygame.init(); s=pygame.display.set_mode((1280,720));"
        "import dusthunt.game as D;"
        "f=(pygame.font.Font(None,56),pygame.font.Font(None,36),pygame.font.Font(None,28),pygame.font.Font(None,21));"
        "s.fill(D.C_BG); D.draw_settings(s,f,3); pygame.image.save(s, r'%s')" % (OUT / "settings.png")
    )
    env = dict(os.environ, DUSTHUNT_HOME=str(home), SDL_VIDEODRIVER="dummy", SDL_AUDIODRIVER="dummy")
    subprocess.run([sys.executable, "-c", code, "--sim"], env=env, check=True, capture_output=True)
    print("   settings.png")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    home = Path(tempfile.mkdtemp(prefix="dusthunt-shots-"))
    (home / "floorplan_cache.json").write_text(json.dumps(floor_plan()))
    cam = home / "camera.png"
    camera_image(cam)
    print("Writing screenshots to", OUT)
    run(home, [], "menu.png", 2)
    run(home, ["--demo", "--map"], "map.png", 20)
    run(home, ["--demo", "--freestyle", "--fake-camera", str(cam)], "fpv.png", 6)
    run(home, ["--demo", "--ar", "--vertical", "--fake-camera", str(cam)], "ar_vertical.png", 16)
    settings_image(home)
    shutil.rmtree(home, ignore_errors=True)


if __name__ == "__main__":
    main()
