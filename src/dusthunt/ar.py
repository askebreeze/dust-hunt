"""AR for Dust Hunt: draws the game objects into the robot's camera image.

A simple pinhole camera model sits at the front of the robot. The camera's field of view,
tilt and delay are calibrated in the game (Create/Share button) by overlaying the walls from
the laser map on the image and adjusting until they line up. Values are saved per robot model
in ~/.dusthunt/ar_calibration_<model>.json.
"""

import json
import math
from collections import deque
from pathlib import Path

import pygame

from . import paths

CALIB_FILE = paths.DATA / "ar_calibration.json"
SPRITE_DIR = paths.ASSETS / "sprites"
SPRITE_CANVAS = 2.8   # same as CANVAS in tools/build_models.py
BUNNY_ANGLES = 16
# radius of the figures in metres in the game world
RADIUS = {"dot": 0.035, "super": 0.06, "bunny": 0.13}


class Sprites:
    """Images rendered in Blender (assets/sprites). Without them simple shapes are drawn."""

    def __init__(self):
        self.images = {}
        self.cache = {}
        if SPRITE_DIR.exists():
            for f in SPRITE_DIR.glob("*.png"):
                self.images[f.stem] = pygame.image.load(str(f)).convert_alpha()
        self.ok = "bunny_normal_00_0" in self.images and "dot_0" in self.images

    def get(self, name, size, angle=0.0):
        size = max(4, min(900, int(size)))
        key = (name, size, int(angle) // 3)
        img = self.cache.get(key)
        if img is None:
            img = pygame.transform.smoothscale(self.images[name], (size, size))
            if angle:
                img = pygame.transform.rotate(img, int(angle) // 3 * 3)
            if len(self.cache) > 600:
                self.cache.clear()
            self.cache[key] = img
        return img

    def blit(self, surf, name, size, center, angle=0.0):
        img = self.get(name, size, angle)
        surf.blit(img, img.get_rect(center=(int(center[0]), int(center[1]))))


def bunny_sprite(game, b, view_yaw=None):
    """Picks the right dust bunny image: variant, angle to the viewer and walking step."""
    if game.super_on:
        variant = "flash" if game.super_until - game.t < 3 and int(game.t * 6) % 2 else "scared"
    else:
        variant = "normal"
    idx = 0
    if view_yaw is not None:
        rel = getattr(b, "heading", 0.0) - (view_yaw + math.pi)
        idx = int(round(rel / (2 * math.pi / BUNNY_ANGLES))) % BUNNY_ANGLES
    return f"bunny_{variant}_{idx:02d}_{int(game.t * 6) % 2}"
PX = 0.05  # metres per map pixel

DEFAULTS = {
    "hfov": 90.0,      # horisontell synvinkel i grader
    "tilt": 0.0,       # downward tilt in degrees
    "height": 0.08,    # camera height above the floor (m)
    "forward": 0.16,   # camera distance in front of the robot centre (m)
    "delay": 0.3,      # how much the video lags behind (s)
}


class Calib(dict):
    """AR camera calibration. Saved per robot model (cameras differ in height and field of view);
    a model without its own file starts from the general ar_calibration.json."""

    def __init__(self, model=None):
        super().__init__(DEFAULTS)
        self.file = CALIB_FILE.with_name(f"ar_calibration_{model}.json") if model else CALIB_FILE
        for f in dict.fromkeys((CALIB_FILE, self.file)):
            try:
                self.update(json.loads(f.read_text()))
            except Exception:
                pass

    def save(self):
        self.file.write_text(json.dumps(dict(self), indent=1))


class PoseHistory:
    """Keeps the robot pose history so AR can match the video delay."""

    def __init__(self):
        self.items: deque = deque(maxlen=200)

    def add(self, t, pose):
        self.items.append((t, pose))

    def at(self, t):
        if not self.items:
            return None
        for ts, pose in reversed(self.items):
            if ts <= t:
                return pose
        return self.items[0][1]


class Camera:
    def __init__(self, calib: Calib, pose, rect: pygame.Rect):
        x, y, th = pose
        self.c, self.s = math.cos(th), math.sin(th)
        self.cx = x * PX + calib["forward"] * self.c
        self.cy = y * PX + calib["forward"] * self.s
        self.h = calib["height"]
        t = math.radians(calib["tilt"])
        self.ct, self.st = math.cos(t), math.sin(t)
        self.rect = rect
        self.f = (rect.width / 2) / math.tan(math.radians(calib["hfov"]) / 2)

    def project(self, px, py, z=0.0):
        """Map pixel (+ height in metres) -> (screen x, screen y, depth) or None if behind the camera."""
        dx, dy = px * PX - self.cx, py * PX - self.cy
        fwd = dx * self.c + dy * self.s
        left = -dx * self.s + dy * self.c
        up = z - self.h
        depth = fwd * self.ct - up * self.st
        upc = up * self.ct + fwd * self.st
        if depth < 0.08:
            return None
        sx = self.rect.centerx - self.f * left / depth
        sy = self.rect.centery - self.f * upc / depth
        return sx, sy, depth


def visible(world, x0, y0, x1, y1) -> bool:
    """No wall between the robot and the point (simple ray through the grid)."""
    n = int(max(abs(x1 - x0), abs(y1 - y0)))
    for i in range(2, n - 1):
        x = int(round(x0 + (x1 - x0) * i / n))
        y = int(round(y0 + (y1 - y0) * i / n))
        if 0 <= x < world.w and 0 <= y < world.h and world.kind[y * world.w + x] == 2:
            return False
    return True


def draw(screen, rect, video, game, world, calib, pose, show_walls, calibrating, fonts, wall_points, sprites=None):
    """Draws the video in rect with the game objects on top."""
    if video is not None:
        screen.blit(pygame.transform.smoothscale(video, rect.size), rect.topleft)
    else:
        pygame.draw.rect(screen, (6, 7, 12), rect)
    if pose is None:
        return
    cam = Camera(calib, pose, rect)
    rx, ry = pose[0], pose[1]
    clip = screen.get_clip()
    screen.set_clip(rect)
    overlay = pygame.Surface(rect.size, pygame.SRCALPHA)
    ox, oy = rect.topleft
    max_d = 5.0 / PX

    if show_walls or calibrating:
        for (wx, wy) in wall_points:
            if abs(wx - rx) > max_d or abs(wy - ry) > max_d:
                continue
            for z, col in ((0.0, (80, 200, 255, 230)), (0.25, (80, 200, 255, 120))):
                p = cam.project(wx, wy, z)
                if p and p[2] < 5:
                    pygame.draw.circle(overlay, col, (p[0] - ox, p[1] - oy), max(1.5, 6 / p[2]))

    items = []
    for d in game.dots:
        items.append(("dot", d[0], d[1], None))
    for d in game.supers:
        items.append(("super", d[0], d[1], None))
    if game.state == "play" and game.t > 12:
        for b in game.bunnies:
            if game.t >= b.respawn_at:
                items.append(("bunny", b.x, b.y, b))
    drawn = []
    for kind, x, y, obj in items:
        if (x - rx) ** 2 + (y - ry) ** 2 > max_d ** 2:
            continue
        z = RADIUS[kind]
        p = cam.project(x, y, z)
        if p is None or not rect.inflate(200, 200).collidepoint(p[0], p[1]):
            continue
        if not visible(world, rx, ry, x, y):
            continue
        drawn.append((p[2], kind, p, obj, x, y))
    drawn.sort(key=lambda e: -e[0])  # furthest first
    pulse = 0.8 + 0.2 * math.sin(game.t * 6)
    for depth, kind, (sx, sy, _), obj, wx, wy in drawn:
        sx, sy = sx - ox, sy - oy
        size = cam.f / max(depth, 0.45)  # not gigantic right in front of the camera
        if sprites is not None and sprites.ok:
            px_size = SPRITE_CANVAS * RADIUS[kind] * size
            if kind == "bunny":
                from . import settings as cfg
                px_size *= float(cfg.S.get("ar_bunny_size", 1.0))
            if kind == "bunny":
                view = math.atan2(wy * PX - cam.cy, wx * PX - cam.cx)
                name = bunny_sprite(game, obj, view)
            else:
                name = f"{kind}_{int(game.t * 8) % 8}"
                if kind == "super":
                    px_size *= pulse
            sprites.blit(overlay, name, px_size, (sx, sy))
            continue
        if kind == "dot":
            r = max(2, 0.03 * size)
            pygame.draw.circle(overlay, (255, 214, 90, 90), (sx, sy), r * 2.2)
            pygame.draw.circle(overlay, (255, 225, 120, 255), (sx, sy), r)
        elif kind == "super":
            r = max(3, 0.06 * size * pulse)
            pygame.draw.circle(overlay, (255, 120, 200, 90), (sx, sy), r * 2.4)
            pygame.draw.circle(overlay, (255, 140, 210, 255), (sx, sy), r)
        else:
            r = max(4, 0.12 * size)
            col = (120, 170, 255, 235) if game.super_on else (200, 200, 210, 235)
            for i in range(10):
                a = i / 10 * math.tau + game.t * 2
                pygame.draw.circle(overlay, col, (sx + math.cos(a) * r * 0.7, sy + math.sin(a) * r * 0.7), r * 0.45)
            pygame.draw.circle(overlay, col, (sx, sy), r * 0.8)
            for ex in (-0.3, 0.3):
                pygame.draw.circle(overlay, (255, 255, 255, 255), (sx + ex * r, sy - 0.15 * r), r * 0.22)
                pygame.draw.circle(overlay, (20, 20, 30, 255), (sx + ex * r, sy - 0.12 * r), r * 0.11)
    screen.blit(overlay, rect.topleft)

    if calibrating:
        font = fonts[3]
        lines = [
            "CALIBRATION – line the blue dots up with the bottom of the walls",
            f"Right stick left/right: field of view {calib['hfov']:.0f}°   up/down: tilt {calib['tilt']:.1f}°",
            f"L1/R1: delay {calib['delay']:.2f} s   Create: save and return",
        ]
        box = pygame.Surface((rect.width, 70), pygame.SRCALPHA)
        box.fill((0, 0, 0, 170))
        screen.blit(box, rect.topleft)
        for i, s in enumerate(lines):
            screen.blit(font.render(s, True, (235, 238, 245)), (rect.x + 12, rect.y + 6 + i * 21))
    screen.set_clip(clip)


def wall_samples(world, step=2):
    """Sparse points along the walls for the calibration overlay."""
    pts = []
    w = world.w
    for y in range(0, world.h, step):
        for x in range(0, w, step):
            if world.kind[y * w + x] == 2:
                pts.append((x, y))
    return pts
