#!/usr/bin/env python3
"""Dust Hunt – drive your robot vacuum as a game on your real floor plan.

Collect the dust, grab the Super Suction orbs and watch out for the dust bunnies!

Run:      dusthunt
          dusthunt-vertical      (9:16 portrait)
Options:  --sim             play with a simulated robot (the vacuum does not move)
          --room "Living room"   play in one room only
          --time 180        game time in seconds
          --no-camera       no live video
          --demo            the computer drives (simulation only, for watching/testing)
          --map / --ar / --freestyle   skip the menu and start that mode
          --vertical        9:16 portrait layout (for phones, Reels and TikTok)
          In AR mode: Create/Share = calibrate the camera (right stick, L1/R1)

Controller (PlayStation names, Xbox in brackets):
  R2 / L2 (RT/LT)   throttle / reverse   Left stick     steer
  Cross (A)         start / play again   Circle (B)     stop
  Square (X)        turbo                R1 (RB)        save camera photo
  Triangle (Y)      return to dock and quit
  D-pad up/down     suction (Off, Quiet, Balanced, Turbo, Max) – works while driving
  Touchpad / L3     start/stop screen recording to recordings/*.mp4 (also the R key)
                    The REC indicator is shown on screen but never ends up in the video.
  Options (Start)   back to menu / quit
"""

import asyncio
import base64
import json
import logging
import math
import os
import random
import sys
import time
from array import array
from collections import deque
from datetime import datetime
from pathlib import Path

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ["SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS"] = "1"

import pygame  # noqa: E402
from pygame._sdl2 import controller  # noqa: E402

from . import fpv  # noqa: E402  (shared robot control and stick reading)

from . import paths  # noqa: E402

HERE = paths.DATA
GRID_CACHE = HERE / "floorplan_cache.json"
HIGHSCORE_FILE = HERE / "highscores.json"
from . import settings as cfg  # noqa: E402  (shared settings, menu → Settings)

SETTINGS = cfg.S
DIFFICULTY = {"easy": (2, 0.8), "normal": (3, 1.0), "hard": (4, 1.25)}  # bunnies, speed factor
save_settings = cfg.save


def arg(name, default=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


PROV = "--sim" in sys.argv
DEMO = PROV and "--demo" in sys.argv
ROOM = arg("--room")
GAME_TIME = float(arg("--time", 180))
USE_CAMERA = not PROV and "--no-camera" not in sys.argv
VERTICAL = "--vertical" in sys.argv
AR_MODE = "--ar" in sys.argv
TEST_SECONDS = float(arg("--test-seconds")) if "--test-seconds" in sys.argv else None

PX = 0.05                 # metres per map pixel
SPEED = 0.20              # m/s normalt
SPEED_SUPER = 0.30        # m/s med supersug
MAX_TURN = 2.0            # rad/s
DOT_SPACING = 14          # default pixels between dust (0.7 m) – see Settings
ROBOT_R = 3.5             # robot radius in pixels
CLEAR_R = 3.0             # minimum distance to a wall for the robot centre
EAT_R = 4.5               # how close you must get to collect dust
CATCH_R = 6.0             # how close a dust bunny may get
BUNNY_SPEED = 0.13 / PX   # pixels/s
BUNNY_SCARED_SPEED = 0.08 / PX
SUPER_TIME = 10.0
BUNNY_WAKE = 12.0
NAV = 2                   # navigation grid: every other pixel (10 cm)

if VERTICAL:  # 9:16 portrait
    WIN_W, WIN_H = 540, 960
    VIEW = pygame.Rect(0, 0, WIN_W, WIN_H)                    # camera modes: full screen
    CAMV = pygame.Rect(0, 0, WIN_W, 405)                       # map mode: camera on top (4:3)
    BOARD = pygame.Rect(8, 413, WIN_W - 16, 330)               # map mode: floor plan
    STATS = pygame.Rect(8, BOARD.bottom + 8, WIN_W - 16, WIN_H - BOARD.bottom - 16)
    MINI_V = pygame.Rect(WIN_W - 212, WIN_H - 210, 200, 126)   # camera modes: minimap
    PANEL = STATS
    OVERLAY = VIEW
else:  # 16:9 landscape
    WIN_W, WIN_H = 1280, 720
    BOARD = pygame.Rect(16, 16, 860, WIN_H - 32)
    PANEL = pygame.Rect(BOARD.right + 16, 16, WIN_W - BOARD.right - 32, WIN_H - 32)
    VIEW = BOARD
    OVERLAY = BOARD

C_BG = (10, 12, 24)
C_FLOOR = (24, 30, 52)
C_ROOMFLOOR = (30, 38, 66)
C_WALL = (70, 150, 255)
C_FURN = (64, 62, 110)
C_CLEAN = (44, 70, 110)
C_DOT = (255, 214, 90)
C_SUPER = (255, 120, 200)
C_BUNNY = (190, 190, 200)
C_SCARED = (120, 170, 255)
C_TEXT = (235, 238, 245)
C_DIM = (140, 146, 170)
C_GOOD = (110, 230, 140)
C_BAD = (255, 90, 90)


# ---------------------------------------------------------------------------
# Map and grid
# ---------------------------------------------------------------------------

async def fetch_grid(device) -> dict:
    from . import map3d  # captures the raw map when it is parsed

    props = device.v1_properties
    await props.start()
    trait = props.map_content
    await trait.refresh()
    md = trait.map_data
    names = await asyncio.to_thread(map3d.room_names, device.duid)
    dims = md.image.dimensions
    left, top = dims.left, dims.top
    grid = {
        "raw": base64.b64encode(map3d._captured["raw"]).decode(),
        "w": map3d._captured["w"], "h": map3d._captured["h"],
        "left": left, "top": top,
        "names": {str(k): v for k, v in names.items()},
        "charger": [md.charger.x / 50 - left, md.charger.y / 50 - top] if md.charger else None,
        "robot": [md.vacuum_position.x / 50 - left, md.vacuum_position.y / 50 - top, md.vacuum_position.a]
        if md.vacuum_position else None,
    }
    GRID_CACHE.write_text(json.dumps(grid))
    return grid


class World:
    """The floor plan: free space, distance to walls, dust and navigation."""

    def __init__(self, grid: dict, start: tuple[float, float]):
        self.w, self.h = grid["w"], grid["h"]
        self.left, self.top = grid["left"], grid["top"]
        raw = base64.b64decode(grid["raw"])
        names = {int(k): v for k, v in grid["names"].items()}
        w, h = self.w, self.h
        self.kind = bytearray(w * h)   # 0 outside, 1 floor, 2 wall, 3 furniture
        self.room = bytearray(w * h)   # room id of floor pixels
        for i, t in enumerate(raw):
            if t == 0:
                continue
            if t == 1 or (t not in (0xFF, 7) and t & 7 == 1):
                self.kind[i] = 2
            elif t & 7 == 0:
                self.kind[i] = 3
            else:
                self.kind[i] = 1
                if t not in (0xFF, 7) and (t >> 3) in names:
                    self.room[i] = t >> 3
        self.room_names = names
        self.room_id = None
        if ROOM:
            match = [k for k, v in names.items() if v.lower() == ROOM.lower()]
            if not match:
                raise SystemExit(f"No room called {ROOM}. Rooms: {', '.join(names.values())}")
            self.room_id = match[0]

        # distance (in pixels) to the nearest obstacle, breadth-first from all obstacles
        INF = 255
        dist = bytearray([INF]) * (w * h)
        q = deque()
        for i in range(w * h):
            if self.kind[i] != 1:
                dist[i] = 0
                q.append(i)
        while q:
            i = q.popleft()
            d = dist[i] + 1
            x, y = i % w, i // w
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx, ny = x + dx, y + dy
                if 0 <= nx < w and 0 <= ny < h:
                    j = ny * w + nx
                    if dist[j] > d:
                        dist[j] = d
                        q.append(j)
        self.dist = dist

        # navigation grid and the part of the home reachable from the start
        self.nw, self.nh = w // NAV, h // NAV
        self.nav_free = bytearray(self.nw * self.nh)
        for cy in range(self.nh):
            for cx in range(self.nw):
                if self.clear(cx * NAV, cy * NAV):
                    self.nav_free[cy * self.nw + cx] = 1
        sc = self.nearest_free_cell(start)
        self.reach = bytearray(self.nw * self.nh)
        q = deque([sc])
        self.reach[sc] = 1
        while q:
            c = q.popleft()
            for n in self.neighbours(c):
                if not self.reach[n]:
                    self.reach[n] = 1
                    q.append(n)
        self.play_cells = [c for c in range(self.nw * self.nh) if self.reach[c] and self.in_play_room(c)]
        if not self.play_cells:
            raise SystemExit("Found no floor area to play on.")

        xs = [i % w for i in range(w * h) if self.kind[i]]
        ys = [i // w for i in range(w * h) if self.kind[i]]
        self.bounds = (min(xs) - 2, min(ys) - 2, max(xs) + 2, max(ys) + 2)

    def clear(self, x: float, y: float, r: float = CLEAR_R) -> bool:
        xi, yi = int(round(x)), int(round(y))
        if not (0 <= xi < self.w and 0 <= yi < self.h):
            return False
        return self.dist[yi * self.w + xi] >= r

    def cell_of(self, x: float, y: float) -> int:
        cx = min(self.nw - 1, max(0, int(round(x / NAV))))
        cy = min(self.nh - 1, max(0, int(round(y / NAV))))
        return cy * self.nw + cx

    def cell_center(self, c: int) -> tuple[float, float]:
        return (c % self.nw) * NAV, (c // self.nw) * NAV

    def neighbours(self, c: int):
        cx, cy = c % self.nw, c // self.nw
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            nx, ny = cx + dx, cy + dy
            if 0 <= nx < self.nw and 0 <= ny < self.nh:
                n = ny * self.nw + nx
                if self.nav_free[n]:
                    yield n

    def nearest_free_cell(self, p) -> int:
        best, bd = None, 1e9
        for c in range(self.nw * self.nh):
            if self.nav_free[c]:
                x, y = self.cell_center(c)
                d = (x - p[0]) ** 2 + (y - p[1]) ** 2
                if d < bd:
                    best, bd = c, d
        return best

    def in_play_room(self, c: int) -> bool:
        if self.room_id is None:
            return True
        x, y = self.cell_center(c)
        return self.room[int(y) * self.w + int(x)] == self.room_id

    def field(self, source: int) -> dict[int, int]:
        """Steps from one cell to every reachable cell (used by the dust bunnies to chase)."""
        d = {source: 0}
        q = deque([source])
        while q:
            c = q.popleft()
            for n in self.neighbours(c):
                if n not in d:
                    d[n] = d[c] + 1
                    q.append(n)
        return d


# ---------------------------------------------------------------------------
# Ljud (enkla syntljud utan extra bibliotek)
# ---------------------------------------------------------------------------

class Sounds:
    """Synth sounds. The raw samples (22050 Hz, mono, 16-bit) are kept so the recorder can put
    exactly the same sounds into the video's audio track."""

    RATE = 22050

    def __init__(self):
        self.ok = False
        self.recorder = None
        self.raw = {
            "dot": self.tone([(1320, 0.035)], 0.25),
            "super": self.tone([(400 + i * 60, 0.02) for i in range(20)], 0.3),
            "eat": self.tone([(600, 0.05), (900, 0.05), (1200, 0.08)], 0.35),
            "hurt": self.tone([(500 - i * 20, 0.025) for i in range(18)], 0.4, square=True),
            "start": self.tone([(523, 0.12), (659, 0.12), (784, 0.12), (1046, 0.25)], 0.3),
            "end": self.tone([(784, 0.15), (659, 0.15), (523, 0.15), (392, 0.4)], 0.3),
            "tick": self.tone([(880, 0.06)], 0.25),
            "arm": self.tone([(660, 0.09), (0, 0.04), (990, 0.14)], 0.35),
            "disarm": self.tone([(990, 0.09), (0, 0.04), (520, 0.16)], 0.35),
        }
        self.snd = {}
        try:
            pygame.mixer.init(self.RATE, -16, 1)
            self.snd = {n: pygame.mixer.Sound(buffer=b) for n, b in self.raw.items()}
            self.ok = True
        except Exception:
            pass

    @staticmethod
    def tone(notes, vol, square=False) -> bytes:
        rate = 22050
        buf = array("h")
        for freq, dur in notes:
            n = int(rate * dur)
            for i in range(n):
                s = math.sin(2 * math.pi * freq * i / rate)
                if square:
                    s = 1.0 if s >= 0 else -1.0
                env = min(1.0, i / 200, (n - i) / 400)
                buf.append(int(32767 * vol * s * env))
        return buf.tobytes()

    def play(self, name):
        vol = int(SETTINGS["volume"]) / 100
        if self.ok and SETTINGS["game_sound"]:
            self.snd[name].set_volume(vol)
            self.snd[name].play()
        if self.recorder is not None:
            self.recorder.add_audio(self.raw[name], vol)


# ---------------------------------------------------------------------------
# Spelet
# ---------------------------------------------------------------------------

class Bunny:
    def __init__(self, home, wander: float):
        self.home = home
        self.x, self.y = home
        self.wander = wander
        self.respawn_at = 0.0
        self.next_cell = None


class Game:
    def __init__(self, world: World, start_pose):
        self.world = world
        self.start_pose = start_pose
        self.reset()

    def reset(self):
        wd = self.world
        self.x, self.y, self.th = self.start_pose
        self.score = 0
        self.lives = 3
        self.time_left = GAME_TIME if "--time" in sys.argv else float(SETTINGS["game_time"])
        self.super_until = 0.0
        self.invuln_until = 0.0
        self.eat_streak = 0
        self.messages: list[tuple[str, float, tuple]] = []
        self.state = "start"
        self.t = 0.0
        self.visited = set()

        # dust in a sparse grid on free, reachable floor
        dots = []
        bx0, by0, bx1, by1 = wd.bounds
        spacing = max(8, int(round(float(SETTINGS["dust_spacing"]) / PX)))
        for y in range(by0 + spacing // 2, by1, spacing):
            for x in range(bx0 + spacing // 2, bx1, spacing):
                c = wd.cell_of(x, y)
                if wd.clear(x, y, CLEAR_R + 1) and wd.reach[c] and wd.in_play_room(c):
                    if (x - self.x) ** 2 + (y - self.y) ** 2 > 8 ** 2:
                        dots.append([x, y])
        if not dots:
            dots = [list(wd.cell_center(c)) for c in random.sample(wd.play_cells, min(20, len(wd.play_cells)))]
        # super suction: the four dust grains furthest from each other (and from the start)
        picked = [(self.x, self.y)]
        supers = []
        for _ in range(min(4, len(dots) // 6 + 1)):
            far = max(dots, key=lambda d: min((d[0] - p[0]) ** 2 + (d[1] - p[1]) ** 2 for p in picked))
            supers.append(far)
            picked.append(tuple(far))
        self.supers = [d for d in supers]
        self.dots = [d for d in dots if d not in supers]
        self.total_dots = len(self.dots)
        # dust bunnies live where it is furthest from the robot
        homes = sorted(dots, key=lambda d: -((d[0] - self.x) ** 2 + (d[1] - self.y) ** 2))
        spaced = []
        for d in homes:
            if all((d[0] - s[0]) ** 2 + (d[1] - s[1]) ** 2 > 30 ** 2 for s in spaced):
                spaced.append(d)
            if len(spaced) == DIFFICULTY[SETTINGS["difficulty"]][0]:
                break
        self.bunnies = [Bunny(tuple(h), w) for h, w in zip(spaced, (0.0, 0.25, 0.5, 0.1))]
        self.field = {}
        self.field_t = -1.0
        self.total_cells = max(1, len(wd.play_cells))

    def say(self, text, color=C_TEXT, secs=1.8):
        self.messages.append((text, self.t + secs, color))

    @property
    def super_on(self):
        return self.t < self.super_until

    def coverage(self) -> float:
        return len(self.visited) / self.total_cells

    def mark_visited(self):
        """Cells under the robot count as covered."""
        wd = self.world
        c0 = wd.cell_of(self.x, self.y)
        cx0, cy0 = c0 % wd.nw, c0 // wd.nw
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                c = (cy0 + dy) * wd.nw + (cx0 + dx)
                if 0 <= c < len(wd.reach) and wd.reach[c] and wd.in_play_room(c):
                    self.visited.add(c)

    def update(self, dt, sounds, rumble):
        self.t += dt
        if self.state != "play":
            return
        wd = self.world
        self.time_left -= dt

        self.mark_visited()
        if False:
            c0 = 0
        c0 = wd.cell_of(self.x, self.y)
        cx0, cy0 = c0 % wd.nw, c0 // wd.nw
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                c = (cy0 + dy) * wd.nw + (cx0 + dx)
                if 0 <= c < len(wd.reach) and wd.reach[c] and wd.in_play_room(c):
                    self.visited.add(c)

        # dust and super suction
        for d in self.dots[:]:
            if (d[0] - self.x) ** 2 + (d[1] - self.y) ** 2 < EAT_R ** 2:
                self.dots.remove(d)
                self.score += 10
                sounds.play("dot")
        for d in self.supers[:]:
            if (d[0] - self.x) ** 2 + (d[1] - self.y) ** 2 < (EAT_R + 1) ** 2:
                self.supers.remove(d)
                self.score += 50
                self.super_until = self.t + float(SETTINGS["super_time"])
                self.eat_streak = 0
                self.say("SUPER SUCTION!", C_SUPER)
                sounds.play("super")
                rumble(0.3, 0.9, 300)

        # dust bunnies
        if self.t > BUNNY_WAKE and self.t - dt <= BUNNY_WAKE:
            self.say("The dust bunnies are awake!", C_BAD)
            sounds.play("hurt")
        if self.t > BUNNY_WAKE:
            if self.t - self.field_t > 0.4:
                self.field = wd.field(wd.cell_of(self.x, self.y))
                self.field_t = self.t
            for b in self.bunnies:
                if self.t < b.respawn_at:
                    continue
                self.move_bunny(b, dt)
                if (b.x - self.x) ** 2 + (b.y - self.y) ** 2 < CATCH_R ** 2:
                    if self.super_on:
                        self.eat_streak += 1
                        pts = 200 * 2 ** (self.eat_streak - 1)
                        self.score += pts
                        self.say(f"Dust bunny sucked up! +{pts}", C_GOOD)
                        sounds.play("eat")
                        rumble(0.8, 0.4, 200)
                        b.x, b.y = b.home
                        b.respawn_at = self.t + 5
                    elif self.t > self.invuln_until:
                        self.lives -= 1
                        self.invuln_until = self.t + 3
                        self.say("Ouch! A dust bunny got you", C_BAD)
                        sounds.play("hurt")
                        rumble(1.0, 1.0, 500)
                        b.x, b.y = b.home
                        b.respawn_at = self.t + 3

        if not self.dots and not self.supers:
            bonus = 500 + int(self.time_left) * 5
            self.score += bonus
            self.end(f"All dust collected! Bonus +{bonus}")
        elif self.lives <= 0:
            self.end("The dust bunnies won this time")
        elif self.time_left <= 0:
            self.time_left = 0
            self.end("Time's up!")

    def move_bunny(self, b: Bunny, dt):
        wd = self.world
        speed = (BUNNY_SCARED_SPEED if self.super_on else BUNNY_SPEED) * DIFFICULTY[SETTINGS["difficulty"]][1]
        if b.next_cell is None or (wd.cell_center(b.next_cell)[0] - b.x) ** 2 + (wd.cell_center(b.next_cell)[1] - b.y) ** 2 < 0.5:
            here = wd.cell_of(b.x, b.y)
            options = list(wd.neighbours(here)) or [here]
            if SETTINGS["bunny_rooms"] == "room":
                home_room = wd.room[int(b.home[1]) * wd.w + int(b.home[0])]
                if home_room:
                    inside = [n for n in options if wd.room[int(wd.cell_center(n)[1]) * wd.w
                                                             + int(wd.cell_center(n)[0])] == home_room]
                    options = inside or [wd.cell_of(*b.home)]
            if random.random() < b.wander:
                b.next_cell = random.choice(options)
            else:
                far = 10 ** 6
                score = (lambda n: -self.field.get(n, -far)) if self.super_on else (lambda n: self.field.get(n, far))
                b.next_cell = min(options, key=score)
        tx, ty = wd.cell_center(b.next_cell)
        dx, dy = tx - b.x, ty - b.y
        d = math.hypot(dx, dy)
        if d > 0.01:
            b.heading = math.atan2(dy, dx)
        step = speed * dt
        if d <= step:
            b.x, b.y = tx, ty
        else:
            b.x += dx / d * step
            b.y += dy / d * step

    def end(self, why):
        self.state = "over"
        cov = self.coverage()
        self.cov_bonus = int(cov * 500)
        self.score += self.cov_bonus
        self.end_reason = why
        self.rank = save_highscore(self.score, cov)


def load_highscores():
    try:
        return json.loads(HIGHSCORE_FILE.read_text())
    except Exception:
        pass
    return []


def save_highscore(score, cov):
    if PROV:
        return None
    hs = load_highscores()
    entry = {"score": score, "coverage": round(cov * 100), "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
             "room": ROOM or "Whole home", "player": cfg.player_name()}
    hs.append(entry)
    hs.sort(key=lambda e: -e["score"])
    HIGHSCORE_FILE.write_text(json.dumps(hs[:20], ensure_ascii=False, indent=1))
    return hs.index(entry) + 1


# ---------------------------------------------------------------------------
# Ritning
# ---------------------------------------------------------------------------

def ar_bunny(game, b):
    from . import ar
    return ar.bunny_sprite(game, b, view_yaw=math.pi / 2)  # on the map: seen from the front


class EmptyGame:
    """The game without objects – for Freestyle (just the robot and covered floor)."""

    def __init__(self, game):
        self._g = game
        self.dots, self.supers, self.bunnies = [], [], []
        self.state = "free"

    def __getattr__(self, name):
        return getattr(self._g, name)


def inset_rect():
    return pygame.Rect(PANEL.x + 8, PANEL.y + 8, PANEL.width - 16, int((PANEL.width - 16) * 0.75))


class Board:
    def __init__(self, world: World, rect: pygame.Rect):
        self.world = world
        bx0, by0, bx1, by1 = world.bounds
        self.bx0, self.by1 = bx0, by1
        cw, ch = bx1 - bx0 + 1, by1 - by0 + 1
        self.k = min(rect.width / cw, rect.height / ch)
        self.ox = rect.x + (rect.width - cw * self.k) / 2
        self.oy = rect.y + (rect.height - ch * self.k) / 2
        small = pygame.Surface((cw, ch))
        small.fill(C_BG)
        w = world.w
        for y in range(by0, by1 + 1):
            for x in range(bx0, bx1 + 1):
                if not (0 <= x < world.w and 0 <= y < world.h):
                    continue
                i = y * w + x
                k = world.kind[i]
                if k == 0:
                    continue
                if k == 2:
                    col = C_WALL
                elif k == 3:
                    col = C_FURN
                elif world.room_id is not None and world.room[i] != world.room_id:
                    col = C_FLOOR
                else:
                    col = C_ROOMFLOOR if world.room[i] else C_FLOOR
                small.set_at((x - bx0, by1 - y), col)
        self.base = pygame.transform.scale(small, (int(cw * self.k), int(ch * self.k)))
        self.clean = pygame.Surface(self.base.get_size(), pygame.SRCALPHA)
        self.drawn_cells = set()
        from . import ar
        self.sprites = ar.Sprites()

    def to_screen(self, x, y):
        return self.ox + (x - self.bx0 + 0.5) * self.k, self.oy + (self.by1 - y + 0.5) * self.k

    def draw(self, screen, game: Game, fonts):
        wd = self.world
        for c in game.visited - self.drawn_cells:
            x, y = wd.cell_center(c)
            sx, sy = self.to_screen(x, y)
            pygame.draw.circle(self.clean, (*C_CLEAN, 255), (sx - self.ox, sy - self.oy), NAV * self.k * 0.75)
        self.drawn_cells |= game.visited
        screen.blit(self.base, (self.ox, self.oy))
        screen.blit(self.clean, (self.ox, self.oy))
        # draw walls on top of the covered floor
        r = max(3, self.k * 1.2)
        sp = self.sprites if self.sprites.ok else None
        if sp:
            f = int(game.t * 8) % 8
            for d in game.dots:
                sp.blit(screen, f"dot_{f}", r * 3.4, self.to_screen(*d))
            for d in game.supers:
                sp.blit(screen, f"super_{f}", r * 6.5 * (0.85 + 0.15 * math.sin(game.t * 6)), self.to_screen(*d))
            for b in game.bunnies:
                if game.state == "play" and game.t >= BUNNY_WAKE and game.t >= b.respawn_at:
                    sp.blit(screen, ar_bunny(game, b), 9 * self.k, self.to_screen(b.x, b.y))
            sx, sy = self.to_screen(game.x, game.y)
            if game.super_on:
                pygame.draw.circle(screen, C_SUPER, (sx, sy), ROBOT_R * self.k * 1.4, 3)
            if not (game.t < game.invuln_until and int(game.t * 8) % 2):
                sp.blit(screen, "robot_top", max(14, ROBOT_R * self.k * 2.8), (sx, sy), math.degrees(game.th) + 90)
            return
        for d in game.dots:
            pygame.draw.circle(screen, C_DOT, self.to_screen(*d), r)
        pulse = 0.75 + 0.25 * math.sin(game.t * 6)
        for d in game.supers:
            pygame.draw.circle(screen, C_SUPER, self.to_screen(*d), r * 2.4 * pulse)
        for b in game.bunnies:
            if game.state != "play" or game.t < BUNNY_WAKE or game.t < b.respawn_at:
                continue
            self.draw_bunny(screen, b, game)
        self.draw_robot(screen, game)

    def draw_bunny(self, screen, b, game):
        sx, sy = self.to_screen(b.x, b.y)
        R = 3.2 * self.k
        scared = game.super_on
        col = C_SCARED if scared else C_BUNNY
        if scared and game.super_until - game.t < 3 and int(game.t * 6) % 2:
            col = (240, 240, 255)
        for i in range(9):  # luddig kant
            a = i / 9 * math.tau + game.t * 2
            pygame.draw.circle(screen, col, (sx + math.cos(a) * R * 0.7, sy + math.sin(a) * R * 0.7), R * 0.45)
        pygame.draw.circle(screen, col, (sx, sy), R * 0.8)
        eye = (30, 30, 40) if not scared else (255, 255, 255)
        for ex in (-0.3, 0.3):
            pygame.draw.circle(screen, (255, 255, 255), (sx + ex * R, sy - 0.15 * R), R * 0.22)
            pygame.draw.circle(screen, eye, (sx + ex * R + 1, sy - 0.12 * R), R * 0.11)

    def draw_robot(self, screen, game):
        sx, sy = self.to_screen(game.x, game.y)
        R = ROBOT_R * self.k
        blink = game.t < game.invuln_until and int(game.t * 8) % 2
        if game.super_on:
            pygame.draw.circle(screen, C_SUPER, (sx, sy), R * 1.35, 3)
        body = (255, 255, 255) if not blink else (120, 120, 130)
        pygame.draw.circle(screen, body, (sx, sy), R)
        # front: bumper in the direction the robot faces (y up on the map = up on screen)
        fx, fy = math.cos(game.th), -math.sin(game.th)
        pygame.draw.arc(screen, (40, 44, 56), pygame.Rect(sx - R, sy - R, 2 * R, 2 * R),
                        game.th - 0.9, game.th + 0.9, max(3, int(R * 0.3)))
        pygame.draw.circle(screen, (150, 155, 170), (sx - fx * R * 0.1, sy - fy * R * 0.1), R * 0.3)


def text(screen, font, s, pos, color=C_TEXT, center=False):
    surf = font.render(s, True, color)
    r = surf.get_rect(center=pos) if center else surf.get_rect(topleft=pos)
    screen.blit(surf, r)
    return r


def draw_panel(screen, fonts, game: Game, inset, hs, suction=None, mode="map"):
    huge, big, font, small = fonts
    pygame.draw.rect(screen, (18, 21, 36), PANEL, border_radius=12)
    x = PANEL.x + 16
    cam = inset_rect()
    pygame.draw.rect(screen, (6, 7, 12), cam, border_radius=8)
    clip = screen.get_clip()
    screen.set_clip(cam)
    inset(screen, cam)
    screen.set_clip(clip)
    y = cam.bottom + 14
    if mode in ("map", "ar"):
        text(screen, small, "SCORE", (x, y), C_DIM)
        text(screen, small, "TIME", (x + 220, y), C_DIM)
        text(screen, huge, f"{game.score}", (x, y + 16))
        m, s = divmod(int(math.ceil(game.time_left)), 60)
        text(screen, huge, f"{m}:{s:02d}", (x + 220, y + 16), C_BAD if game.time_left < 20 else C_TEXT)
        y += 76
        text(screen, small, "LIVES", (x, y), C_DIM)
        for i in range(3):
            col = (255, 255, 255) if i < game.lives else (50, 54, 70)
            pygame.draw.circle(screen, col, (x + 12 + i * 30, y + 30), 11)
        text(screen, small, "DUST LEFT", (x + 120, y), C_DIM)
        text(screen, big, f"{len(game.dots)} / {game.total_dots}", (x + 120, y + 18))
        y += 62
    elif mode == "free":
        text(screen, big, "FREESTYLE", (x, y + 4), C_GOOD)
        text(screen, small, "Drive freely – the map shows your path", (x, y + 40), C_DIM)
        y += 76
    if mode != "menu":
        text(screen, small, "FLOOR COVERED", (x, y), C_DIM)
        bar = pygame.Rect(x, y + 20, PANEL.width - 32, 14)
        pygame.draw.rect(screen, (40, 44, 64), bar, border_radius=7)
        fill = bar.copy()
        fill.width = int(bar.width * game.coverage())
        pygame.draw.rect(screen, C_GOOD, fill, border_radius=7)
        text(screen, small, f"{game.coverage() * 100:.0f} %", (bar.right - 40, y), C_TEXT)
        y += 44
    if game.super_on and mode in ("map", "ar"):
        text(screen, font, "SUPER SUCTION", (x, y), C_SUPER)
        sb = pygame.Rect(x + 190, y + 6, PANEL.width - 222, 12)
        pygame.draw.rect(screen, (60, 30, 60), sb, border_radius=6)
        sb.width = int(sb.width * (game.super_until - game.t) / float(SETTINGS["super_time"]))
        pygame.draw.rect(screen, C_SUPER, sb, border_radius=6)
    y += 32
    if mode != "free":
        text(screen, small, "HIGH SCORES", (x, y), C_DIM)
        for i, e in enumerate(hs[:4]):
            text(screen, small, f"{i + 1}. " + (e["player"][:12] + "  " if e.get("player") else "")
             + f"{e['score']} pts ({e['coverage']} %)", (x, y + 18 + i * 18))
    if suction:
        text(screen, small, f"Suction: {suction}  (d-pad up/down)", (x, PANEL.bottom - 64), C_DIM)
    text(screen, small, "Square turbo · Circle stop · R1 photo", (x, PANEL.bottom - 44), C_DIM)
    text(screen, small, "Options = menu" if mode != "menu" else "Options = quit", (x, PANEL.bottom - 24), C_DIM)


def draw_stats_vertical(screen, fonts, game: Game, hs, suction, mode):
    """Bottom panel in the 9:16 map mode."""
    huge, big, font, small = fonts
    pygame.draw.rect(screen, (18, 21, 36), STATS, border_radius=12)
    x, y = STATS.x + 14, STATS.y + 10
    cols = [("SCORE", f"{game.score}", C_TEXT), ("TIME", "{}:{:02d}".format(*divmod(int(math.ceil(game.time_left)), 60)),
             C_BAD if game.time_left < 20 else C_TEXT), ("LIVES", "", C_TEXT), ("DUST", f"{len(game.dots)}/{game.total_dots}", C_TEXT)]
    cw = (STATS.width - 28) // 4
    for i, (label, value, col) in enumerate(cols):
        text(screen, small, label, (x + i * cw, y), C_DIM)
        if label == "LIVES":
            for k in range(3):
                pygame.draw.circle(screen, (255, 255, 255) if k < game.lives else (50, 54, 70),
                                   (x + i * cw + 10 + k * 24, y + 32), 9)
        else:
            text(screen, big, value, (x + i * cw, y + 16), col)
    y += 56
    text(screen, small, "FLOOR COVERED", (x, y), C_DIM)
    bar = pygame.Rect(x + 130, y + 2, STATS.width - 200, 12)
    pygame.draw.rect(screen, (40, 44, 64), bar, border_radius=6)
    fill = bar.copy()
    fill.width = int(bar.width * game.coverage())
    pygame.draw.rect(screen, C_GOOD, fill, border_radius=6)
    text(screen, small, f"{game.coverage() * 100:.0f} %", (bar.right + 8, y), C_TEXT)
    y += 22
    if game.super_on:
        text(screen, small, "SUPER SUCTION", (x, y), C_SUPER)
        sb = pygame.Rect(x + 130, y + 2, STATS.width - 200, 12)
        sb.width = int(sb.width * (game.super_until - game.t) / float(SETTINGS["super_time"]))
        pygame.draw.rect(screen, C_SUPER, sb, border_radius=6)
    y += 24
    text(screen, small, "HIGH SCORES", (x, y), C_DIM)
    for i, e in enumerate(hs[:3]):
        text(screen, small, f"{i + 1}. " + (e["player"][:8] + " " if e.get("player") else "") + str(e["score"]),
             (x + 110 + i * 125, y))
    if suction:
        text(screen, small, f"Suction: {suction}", (x, STATS.bottom - 44), C_DIM)
    text(screen, small, "Square turbo · Circle stop · R1 photo · Options menu", (x, STATS.bottom - 24), C_DIM)


def draw_stats_overlay(screen, game: Game):
    """Score as OSD text in the 9:16 camera modes."""
    from . import osd
    y = 100
    for line, col in ((f"SCORE {game.score}", osd.WHITE),
                      ("TIME {}:{:02d}".format(*divmod(int(math.ceil(game.time_left)), 60)),
                       osd.WARN if game.time_left < 20 else osd.WHITE),
                      (f"LIVES {game.lives}", osd.WHITE),
                      (f"DUST {len(game.dots)}/{game.total_dots}", osd.WHITE)):
        osd.otext(screen, line, (18, y), 17, col)
        y += 24
    if game.super_on:
        osd.otext(screen, f"SUPER {game.super_until - game.t:3.0f}s", (18, y), 17, C_SUPER)


def draw_overlay(screen, fonts, game: Game, messages_only=False):
    huge, big, font, small = fonts
    cx, cy = OVERLAY.center
    if messages_only:
        pass
    elif game.state == "start":
        box = pygame.Surface((min(560, WIN_W - 24), 230), pygame.SRCALPHA)
        box.fill((0, 0, 0, 190))
        screen.blit(box, box.get_rect(center=(cx, cy)))
        text(screen, huge, "DUST HUNT", (cx, cy - 70), C_DOT, center=True)
        text(screen, font, "Collect the dust, grab the Super Suction orbs", (cx, cy - 18), center=True)
        text(screen, font, "and watch out for the dust bunnies!", (cx, cy + 10), center=True)
        text(screen, big, "Press Cross to start", (cx, cy + 62), C_GOOD, center=True)
    elif game.state == "countdown":
        n = max(1, math.ceil(game.countdown))
        text(screen, huge, str(n), (cx, cy), C_DOT, center=True)
    elif game.state == "over":
        box = pygame.Surface((min(600, WIN_W - 24), 270), pygame.SRCALPHA)
        box.fill((0, 0, 0, 200))
        screen.blit(box, box.get_rect(center=(cx, cy)))
        text(screen, big, game.end_reason, (cx, cy - 90), C_DOT, center=True)
        text(screen, huge, f"{game.score} points", (cx, cy - 35), center=True)
        text(screen, font, f"You covered {game.coverage() * 100:.0f} % of the floor (+{game.cov_bonus})", (cx, cy + 15),
             center=True)
        if game.rank:
            text(screen, font, f"#{game.rank} on the high score list!", (cx, cy + 48), C_GOOD, center=True)
        text(screen, font, "Cross = play again · Options = menu", (cx, cy + 90), C_DIM, center=True)
    # korta meddelanden
    live = [(m, until, col) for m, until, col in game.messages if until > game.t]
    game.messages = live
    for i, (m, until, col) in enumerate(live[-3:]):
        text(screen, big, m, (cx, OVERLAY.y + (170 if VERTICAL else 40) + i * 40), col, center=True)


# ---------------------------------------------------------------------------
# Huvudloop
# ---------------------------------------------------------------------------

async def map_pose_task(device, world: World, holder: dict):
    """Reads the robot position from the map as often as possible."""
    trait = device.v1_properties.map_content
    while True:
        try:
            await trait.refresh()
            vp = trait.map_data.vacuum_position
            if vp is not None:
                holder["pose"] = (vp.x / 50 - world.left, vp.y / 50 - world.top, math.radians(vp.a))
                holder["n"] += 1
        except Exception:
            await asyncio.sleep(1)
        await asyncio.sleep(0.3)


def autopilot(game: Game, world: World, memo: dict):
    """Simple computer driver for --demo: head for the nearest dust along walkable cells."""
    targets = game.supers + game.dots
    if not targets:
        return 0.0, 0.0
    if memo.get("t", -9) < game.t - 0.5 or memo.get("target") not in targets:
        here = world.cell_of(game.x, game.y)
        f = world.field(here)
        best = min(targets, key=lambda d: f.get(world.cell_of(*d), 10 ** 6))
        memo.update(t=game.t, target=best, field=world.field(world.cell_of(*best)))
    f = memo["field"]
    here = world.cell_of(game.x, game.y)
    nxt = min(list(world.neighbours(here)) or [here], key=lambda n: f.get(n, 10 ** 6))
    tx, ty = world.cell_center(nxt) if f.get(here, 0) > 1 else memo["target"]
    want = math.atan2(ty - game.y, tx - game.x)
    diff = (want - game.th + math.pi) % math.tau - math.pi
    omega = max(-MAX_TURN, min(MAX_TURN, diff * 3))
    v = SPEED if abs(diff) < 0.6 else 0.03
    return v, omega


MODES = [
    ("map", "Dust Hunt – Map", "Maze chase on your floor plan. Camera in the corner."),
    ("ar", "Dust Hunt – AR", "Dust and dust bunnies in the camera view. Map in the corner."),
    ("free", "Freestyle", "Drive freely with the camera. No timer, no score."),
    ("settings", "Settings", "Sound, recording sound, game time and difficulty."),
]


def draw_hud(screen, fonts, rect, v, w, turbo, suction):
    """Box with speed, turn and TURBO/CALM (same as in the FPV program)."""
    huge, big, font, small = fonts
    box = pygame.Surface((270, 62), pygame.SRCALPHA)
    box.fill((0, 0, 0, 150))
    x, y = rect.x + 12, rect.bottom - 74
    screen.blit(box, (x, y))
    text(screen, font, f"{v:+.2f} m/s", (x + 10, y + 7))
    text(screen, small, f"turn {w:+.1f} rad/s", (x + 10, y + 36))
    if suction:
        text(screen, small, f"suction: {suction}", (x + 140, y + 36), C_DIM)
    mode = "TURBO" if turbo else "CALM"
    surf = font.render(mode, True, (255, 140, 60) if turbo else (90, 170, 255))
    screen.blit(surf, (x + 260 - surf.get_width(), y + 7))


def draw_menu(screen, fonts, choice):
    huge, big, font, small = fonts
    cx = OVERLAY.centerx
    box = pygame.Surface((min(640, WIN_W - 24), 130 + len(MODES) * 76 + 10), pygame.SRCALPHA)
    box.fill((0, 0, 0, 200))
    r = box.get_rect(center=OVERLAY.center)
    screen.blit(box, r)
    text(screen, huge, "DUST HUNT", (cx, r.y + 46), C_DOT, center=True)
    text(screen, small, "Choose with the d-pad, start with Cross · Options quits", (cx, r.y + 84), C_DIM,
         center=True)
    for i, (_, name, desc) in enumerate(MODES):
        y = r.y + 124 + i * 76
        sel = i == choice
        row = pygame.Rect(r.x + 30, y - 8, r.width - 60, 66)
        pygame.draw.rect(screen, (60, 90, 160) if sel else (30, 34, 52), row, border_radius=10)
        if sel:
            pygame.draw.rect(screen, (120, 170, 255), row, 2, border_radius=10)
        text(screen, big, name, (row.x + 20, y + 2), C_TEXT if sel else C_DIM)
        text(screen, small, desc, (row.x + 20, y + 36), C_TEXT if sel else C_DIM)


def draw_settings(screen, fonts, row):
    """Settings in sections; scrolls so the selected row is always visible."""
    huge, big, font, small = fonts
    cx = OVERLAY.centerx
    h = min(WIN_H - 40, 660)
    box = pygame.Surface((min(640, WIN_W - 24), h), pygame.SRCALPHA)
    box.fill((0, 0, 0, 215))
    r = box.get_rect(center=OVERLAY.center)
    screen.blit(box, r)
    text(screen, huge, "SETTINGS", (cx, r.y + 40), C_DOT, center=True)
    text(screen, small, "Up/down choose · left/right change · Cross/Options = back", (cx, r.y + 74), C_DIM,
         center=True)
    # build the list with section headers
    lines, last = [], None
    for i, (key, section, label, values, names) in enumerate(cfg.SPEC):
        if section != last:
            lines.append(("section", section))
            last = section
        lines.append(("row", i))
    row_h, sec_h = 46, 30
    top, bottom = r.y + 96, r.bottom - 14
    sel_y = sum(sec_h if k == "section" else row_h for k, v in lines[:[l for l in lines].index(("row", row))])
    scroll = max(0, sel_y - (bottom - top) // 2)
    clip = screen.get_clip()
    screen.set_clip(pygame.Rect(r.x, top, r.width, bottom - top))
    y = top - scroll
    for kind, v in lines:
        if kind == "section":
            text(screen, small, v.upper(), (r.x + 34, y + 8), C_DOT)
            y += sec_h
            continue
        key, _, label, _, _ = cfg.SPEC[v]
        sel = v == row
        rr = pygame.Rect(r.x + 26, y, r.width - 52, row_h - 6)
        pygame.draw.rect(screen, (60, 90, 160) if sel else (30, 34, 52), rr, border_radius=8)
        text(screen, font if sel else small, label, (rr.x + 14, rr.y + 10), C_TEXT if sel else C_DIM)
        val = cfg.display(key)
        surf = (font if sel else small).render(("<  " if sel else "") + val + ("  >" if sel else ""), True,
                                               C_TEXT if sel else C_DIM)
        screen.blit(surf, (rr.right - 14 - surf.get_width(), rr.y + 10))
        y += row_h
    screen.set_clip(clip)


def change_setting(row, step):
    cfg.change(row, step)


async def main() -> None:
    logging.basicConfig(level=logging.WARNING)
    pygame.init()
    controller.init()
    pads = [i for i in range(controller.get_count()) if controller.is_controller(i)]
    ctrl = controller.Controller(pads[0]) if pads else None
    from . import rc as rcmod
    tx = rcmod.find_transmitter()
    rcin = rcmod.RCInput(tx) if tx else None   # RC transmitter (drone Mode 2) takes priority
    rc_menu_hold = 0.0
    if ctrl is None and rcin is None and not PROV:
        raise SystemExit("No controller found. Connect it via Bluetooth or USB and try again.")

    screen = pygame.display.set_mode((WIN_W, WIN_H))
    pygame.display.set_caption("Dust Hunt")
    fonts = (pygame.font.Font(None, 56), pygame.font.Font(None, 36), pygame.font.Font(None, 28),
             pygame.font.Font(None, 21))
    screen.fill(C_BG)
    text(screen, fonts[2], "Loading the floor plan...", (WIN_W // 2, WIN_H // 2), C_DIM, center=True)
    pygame.display.flip()
    pygame.event.pump()

    manager = device = robot = camera = None
    no_cam = None  # reason when the robot model has no live camera
    pose_holder = {"pose": None, "n": 0}
    if PROV and GRID_CACHE.exists():
        grid = json.loads(GRID_CACHE.read_text())
    else:
        manager, device = await fpv.connect_robot()
        grid = await fetch_grid(device)
        if PROV:
            await manager.close()
            manager = device = None

    start = grid["robot"] or grid["charger"]
    start_pose = (start[0], start[1], math.radians(start[2]) if len(start) > 2 else 0.0)
    world = World(grid, start_pose[:2])
    if not world.clear(start_pose[0], start_pose[1], 1):
        sx, sy = world.cell_center(world.nearest_free_cell(start_pose[:2]))
        start_pose = (sx, sy, start_pose[2])
    board = Board(world, BOARD)
    mini = Board(world, MINI_V if VERTICAL else inset_rect())
    from . import ar
    calib = ar.Calib()
    poses = ar.PoseHistory()
    walls_pts = ar.wall_samples(world)
    calibrating = "--test-calib" in sys.argv
    game = Game(world, start_pose)
    sounds = Sounds()
    from .recorder import Recorder, draw_indicator
    rec = Recorder(audio_rate=Sounds.RATE)
    set_row = 0
    sounds.recorder = rec
    REC_BUTTONS = (20, pygame.CONTROLLER_BUTTON_LEFTSTICK)  # 20 = PS touchpad in SDL
    from . import osd
    tel = osd.Telemetry("Simulation")
    tel.units_per_m = 1 / PX
    if grid.get("charger"):
        tel.home = tuple(grid["charger"][:2])

    if device is not None:
        from . import robots

        caps = await robots.probe(device)
        print(f"{device.name}: {caps.describe()}")
        if not caps.remote:
            raise SystemExit(f"{caps.model_name} does not support remote control (manual driving), which Dust Hunt "
                             "needs. The map tools (dusthunt-map3d, dusthunt-livemap) still work.")
        robot = fpv.Robot(device.v1_properties.command)
        robot.apply_caps(caps)
        await robot.read_suction(device.v1_properties)
        calib = ar.Calib(robots.model_slug(caps))  # AR calibration per camera model
        if not caps.camera:
            no_cam = f"{caps.model_name} has no live camera"
        tel.name = device.name
        asyncio.create_task(tel.poll(device.v1_properties))
        asyncio.create_task(map_pose_task(device, world, pose_holder))
        if USE_CAMERA and caps.camera:
            from .camera import RobotCamera

            camera = RobotCamera(device)
            asyncio.create_task(fpv.start_camera(camera))

    def rumble(lo, hi, ms):
        if ctrl is not None:
            ctrl.rumble(lo, hi, ms)

    loop = asyncio.get_running_loop()
    last = started = loop.time()
    last_send = 0.0
    moving = False
    rc_on = False
    seen_pose = 0
    video = None
    shown_frames = 0
    memo: dict = {}
    hs = load_highscores()
    go_home = False
    running = True
    turbo = False
    choice = 0
    mode = "menu"
    preset = "ar" if AR_MODE else ("free" if "--freestyle" in sys.argv else ("map" if "--map" in sys.argv else None))
    if DEMO:
        preset = preset or "map"
    v = w = 0.0

    auto_rec = {"on": False}

    async def rc(on: bool):
        nonlocal rc_on
        if on and SETTINGS["auto_record"] and not rec.active:  # DVR-style: record from start/ARM
            toggle_recording()
            auto_rec["on"] = True
        if not on and auto_rec["on"] and rec.active:
            toggle_recording()
            auto_rec["on"] = False
        if SETTINGS["arm_beep"] and on != rc_on:
            sounds.play("arm" if on else "disarm")
        if robot is None or on == rc_on:
            rc_on = on if robot is None else rc_on
            return
        if on:
            await robot.rc_start()
        else:
            await robot.rc_end()
        rc_on = on

    async def stop_robot():
        nonlocal moving
        if robot is not None:
            await robot.wait()
            robot.move(0.0, 0.0)
            await robot.wait()
            moving = False

    def new_round():
        game.reset()
        for bd in (board, mini):
            bd.clean.fill((0, 0, 0, 0))
            bd.drawn_cells.clear()
        if pose_holder["pose"]:
            game.x, game.y, game.th = pose_holder["pose"]

    async def choose(m):
        nonlocal mode
        if m == "settings":
            mode = "settings"
            return
        if m == "ar" and no_cam and not arg("--fake-camera"):
            game.say("AR needs a live camera – " + no_cam, C_BAD, 3.0)
            return
        mode = m
        new_round()
        if m != "free" and game.total_dots < 15:
            game.say(f"Only {game.total_dots} dust – the robot seems shut in (closed door?)", C_BAD, 4.0)
        await rc(True)
        if m == "free":
            game.state = "free"
        elif DEMO:
            game.state = "play"
        else:
            game.state = "countdown"
            game.countdown = 3.0

    def toggle_recording():
        if rec.active:
            path = rec.stop()
            rumble(0.3, 0.3, 120)
            if path:
                game.say(f"Saved recordings/{path.name}", C_DIM, 3.0)
                print("Recording saved:", path)
        else:
            try:
                rec.audio_enabled = bool(SETTINGS["rec_sound"])
                rec.start(screen.get_size(), quality=SETTINGS["rec_quality"], fps=int(SETTINGS["rec_fps"]))
                rumble(0.6, 0.0, 250)
            except Exception as e:
                game.say(f"Recording failed: {e}", C_BAD, 3.0)

    if arg("--fake-camera"):  # demo/screenshots: a still image as camera feed
        video = pygame.image.load(arg("--fake-camera")).convert()
        tel.name, tel.battery, tel.rssi, tel.updated = arg("--fake-name", "Roborock"), 98, -47, time.monotonic()

    if preset:
        await choose(preset)
    if "--test-record" in sys.argv:
        toggle_recording()

    try:
        while running:
            now = loop.time()
            dt = min(0.1, now - last)
            last = now
            for ev in pygame.event.get():
                if ev.type == pygame.QUIT or (ev.type == pygame.KEYDOWN and ev.key == pygame.K_ESCAPE):
                    running = False
                elif mode == "settings" and cfg.SPEC[set_row][0] == "player" and ev.type in (pygame.TEXTINPUT,
                                                                                         pygame.KEYDOWN):
                    names = SETTINGS["players"]
                    p_i = SETTINGS["player"]
                    if ev.type == pygame.TEXTINPUT:
                        names[p_i] = (names[p_i] + ev.text)[:14]
                    elif ev.key == pygame.K_BACKSPACE:
                        names[p_i] = names[p_i][:-1]
                    elif ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                        save_settings()
                elif ev.type == pygame.KEYDOWN and ev.key == pygame.K_r:
                    toggle_recording()
                elif ev.type == pygame.CONTROLLERDEVICEREMOVED and ctrl is not None and not ctrl.attached():
                    ctrl = None
                elif ev.type == pygame.CONTROLLERDEVICEADDED and ctrl is None and controller.is_controller(ev.device_index):
                    ctrl = controller.Controller(ev.device_index)
                elif ev.type == pygame.CONTROLLERBUTTONDOWN:
                    b = ev.button
                    if b in REC_BUTTONS:
                        toggle_recording()
                        continue
                    if mode == "settings":
                        if b in (pygame.CONTROLLER_BUTTON_DPAD_UP, pygame.CONTROLLER_BUTTON_DPAD_DOWN):
                            set_row = (set_row + (1 if b == pygame.CONTROLLER_BUTTON_DPAD_DOWN else -1)) % len(cfg.SPEC)
                            sounds.play("tick")
                        elif b in (pygame.CONTROLLER_BUTTON_DPAD_LEFT, pygame.CONTROLLER_BUTTON_DPAD_RIGHT):
                            change_setting(set_row, 1 if b == pygame.CONTROLLER_BUTTON_DPAD_RIGHT else -1)
                            sounds.play("tick")
                        elif b in (pygame.CONTROLLER_BUTTON_A, pygame.CONTROLLER_BUTTON_B, pygame.CONTROLLER_BUTTON_START):
                            save_settings()
                            game.reset()
                            mode = "menu"
                        continue
                    if mode == "menu":
                        if b == pygame.CONTROLLER_BUTTON_START:
                            running = False
                        elif b in (pygame.CONTROLLER_BUTTON_DPAD_UP, pygame.CONTROLLER_BUTTON_DPAD_DOWN):
                            choice = (choice + (1 if b == pygame.CONTROLLER_BUTTON_DPAD_DOWN else -1)) % len(MODES)
                            sounds.play("tick")
                        elif b == pygame.CONTROLLER_BUTTON_A:
                            await choose(MODES[choice][0])
                        elif b == pygame.CONTROLLER_BUTTON_Y:
                            go_home = True
                            running = False
                        continue
                    if b == pygame.CONTROLLER_BUTTON_START:  # tillbaka till menyn
                        await stop_robot()
                        await rc(False)
                        calibrating = False
                        mode = "menu"
                        game.state = "start"
                    elif b == pygame.CONTROLLER_BUTTON_A and game.state == "over":
                        await choose(mode)
                    elif b == pygame.CONTROLLER_BUTTON_X:
                        turbo = not turbo
                        rumble(0.2, 0.8 if turbo else 0.2, 150)
                    elif b == pygame.CONTROLLER_BUTTON_B and robot is not None:
                        robot.move(0.0, 0.0)
                    elif b in (pygame.CONTROLLER_BUTTON_DPAD_UP, pygame.CONTROLLER_BUTTON_DPAD_DOWN) and robot:
                        name = robot.change_suction(1 if b == pygame.CONTROLLER_BUTTON_DPAD_UP else -1)
                        game.say(f"Suction: {name}", C_DIM, 1.2)
                        rumble(0.1 + 0.2 * robot.suction, 0.1, 120)
                    elif b == pygame.CONTROLLER_BUTTON_Y:
                        go_home = True
                        running = False
                    elif b == pygame.CONTROLLER_BUTTON_BACK and mode == "ar":
                        calibrating = not calibrating
                        if not calibrating:
                            calib.save()
                            game.say("Calibration saved", C_DIM, 1.2)
                    elif b in (pygame.CONTROLLER_BUTTON_LEFTSHOULDER, pygame.CONTROLLER_BUTTON_RIGHTSHOULDER) and calibrating:
                        step = 0.05 if b == pygame.CONTROLLER_BUTTON_RIGHTSHOULDER else -0.05
                        calib["delay"] = round(max(0.0, min(1.5, calib["delay"] + step)), 2)
                    elif b == pygame.CONTROLLER_BUTTON_RIGHTSHOULDER and camera is not None and camera.latest:
                        data, size = camera.latest
                        fpv.PHOTO_DIR.mkdir(exist_ok=True)
                        path = fpv.PHOTO_DIR / f"dusthunt_{datetime.now():%Y-%m-%d_%H-%M-%S}.png"
                        pygame.image.save(pygame.image.frombuffer(data, size, "RGB"), str(path))
                        game.say("Photo saved", C_DIM, 1.0)

            # RC transmitter: ARM starts the chosen mode, DISARM returns to the menu
            if rcin is not None:
                for rev in rcin.update():
                    if rev == "arm" and robot is not None:
                        robot.set_switch_suction(rcin.suction_position())
                    if rev in ("arm", "disarm") and mode == "settings":  # flip ARM to leave settings
                        save_settings()
                        game.reset()
                        mode = "menu"
                        continue
                    if rev == "arm" and mode == "menu":
                        await choose(MODES[choice][0])
                    elif rev == "arm" and game.state == "over":
                        await choose(mode)
                    elif rev == "disarm" and mode != "menu":
                        await stop_robot()
                        await rc(False)
                        calibrating = False
                        mode = "menu"
                        game.state = "start"
                    elif rev == "record":
                        toggle_recording()
                    elif rev == "suction" and robot is not None:
                        game.say(f"Suction: {robot.set_switch_suction(rcin.suction_position())}", C_DIM, 1.2)
                turbo = rcin.turbo
                if mode in ("menu", "settings"):  # right stick: up/down = choose, left/right = change
                    p_, r_ = rcin.stick("pitch"), rcin.stick("roll")
                    if max(abs(p_), abs(r_)) > 0.6 and now - rc_menu_hold > 0.35:
                        if abs(p_) >= abs(r_):
                            if mode == "menu":
                                choice = (choice + (-1 if p_ > 0 else 1)) % len(MODES)
                            else:
                                set_row = (set_row + (-1 if p_ > 0 else 1)) % len(cfg.SPEC)
                        elif mode == "settings":
                            change_setting(set_row, 1 if r_ > 0 else -1)
                        sounds.play("tick")
                        rc_menu_hold = now
                    elif max(abs(p_), abs(r_)) < 0.3:
                        rc_menu_hold = 0.0

            if game.state == "countdown":
                before = math.ceil(game.countdown)
                game.countdown -= dt
                if math.ceil(game.countdown) != before and game.countdown > 0:
                    sounds.play("tick")
                if game.countdown <= 0:
                    game.state = "play"
                    game.t = 0.0
                    sounds.play("start")
                    rumble(0.5, 0.5, 200)

            # styrning
            driving = game.state in ("play", "free")
            v = w = 0.0
            max_v = float(SETTINGS["speed_turbo"] if (turbo or game.super_on) else SETTINGS["speed_calm"])
            max_turn = float(SETTINGS["turn_rate"])
            if rcin is not None:
                rcin.expo = SETTINGS["expo"]
            if driving:
                if DEMO:
                    v, w = autopilot(game, world, memo)
                elif rcin is not None:
                    v, w = rcin.drive(max_v, max_turn) if rcin.armed else (0.0, 0.0)
                elif ctrl is not None:
                    gas = fpv.trigger(ctrl, pygame.CONTROLLER_AXIS_TRIGGERRIGHT) - fpv.trigger(
                        ctrl, pygame.CONTROLLER_AXIS_TRIGGERLEFT)
                    ly = cfg.expo(-fpv.stick(ctrl, pygame.CONTROLLER_AXIS_LEFTY))
                    lx = cfg.expo(fpv.stick(ctrl, pygame.CONTROLLER_AXIS_LEFTX))
                    v = (gas if gas != 0 else ly) * max_v + 0.0
                    w = -lx * max_turn + 0.0
                if SETTINGS["invert_turn"]:
                    w = -w
            if robot is not None and driving:
                active = abs(v) > 0.005 or abs(w) > 0.05
                fw = -w if fpv.FLIP_TURN else w
                if active and now - last_send >= fpv.SEND_EVERY and robot.idle():
                    robot.move(v, fw)
                    last_send = now
                    moving = True
                elif not active and moving and robot.idle():
                    robot.move(0.0, 0.0)
                    moving = False

            # position: own estimate between map updates, corrected towards the map
            if driving:
                nth = game.th + w * dt
                nx = game.x + v / PX * dt * math.cos(nth)
                ny = game.y + v / PX * dt * math.sin(nth)
                if robot is None and not world.clear(nx, ny):  # simulation: walls stop you
                    nx, ny = game.x, game.y
                game.x, game.y, game.th = nx, ny, nth
            if pose_holder["n"] != seen_pose and pose_holder["pose"] is not None:
                px_, py_, pth = pose_holder["pose"]
                seen_pose = pose_holder["n"]
                a = 0.6 if driving else 1.0
                game.x += (px_ - game.x) * a
                game.y += (py_ - game.y) * a
                game.th += ((pth - game.th + math.pi) % math.tau - math.pi) * a

            poses.add(now, (game.x, game.y, game.th))
            if robot is None or pose_holder["n"]:
                tel.set_pose(game.x, game.y, game.th)
            if calibrating and ctrl is not None:
                calib["hfov"] = max(40.0, min(150.0, calib["hfov"] + fpv.stick(ctrl, pygame.CONTROLLER_AXIS_RIGHTX) * 25 * dt))
                calib["tilt"] = max(-30.0, min(40.0, calib["tilt"] + fpv.stick(ctrl, pygame.CONTROLLER_AXIS_RIGHTY) * 8 * dt))

            prev_state = game.state
            if game.state == "free":
                game.t += dt
                game.mark_visited()
            else:
                game.update(dt, sounds, rumble)
            if prev_state == "play" and game.state == "over":
                sounds.play("end")
                rumble(0.6, 0.6, 600)
                hs = load_highscores()
                await stop_robot()

            # video
            if camera is not None and camera.latest is not None and camera.frames != shown_frames:
                data, size = camera.latest
                video = pygame.image.frombuffer(data, size, "RGB")
                shown_frames = camera.frames

            cam_status = camera.status if camera else ("No camera in simulation" if PROV else (no_cam or "Camera is off"))
            suction = robot.level_name if robot else None
            screen.fill(C_BG)
            big_view_is_camera = mode in ("ar", "free")
            if VERTICAL:
                if big_view_is_camera:
                    # fill the height and crop the sides; AR projects into the full (wider) video rect
                    vrect = pygame.Rect(0, 0, int(WIN_H * 4 / 3), WIN_H)
                    vrect.center = VIEW.center
                    # --pan -1..1 moves the crop to the left/right part of the camera image
                    vrect.centerx = VIEW.centerx - int(float(arg("--pan", 0)) * (vrect.width - WIN_W) / 2)
                    ar.draw(screen, vrect, video, game if mode == "ar" else EmptyGame(game), world, calib,
                            poses.at(now - calib["delay"]), False, calibrating, fonts, walls_pts, board.sprites)
                    screen.set_clip(None)
                    if video is None:
                        text(screen, fonts[2], cam_status, (VIEW.centerx, VIEW.centery + 110), C_DIM, center=True)
                    shade = pygame.Surface(MINI_V.inflate(8, 8).size, pygame.SRCALPHA)
                    shade.fill((6, 8, 18, 170))
                    screen.blit(shade, MINI_V.inflate(8, 8).topleft)
                    screen.set_clip(MINI_V)
                    mini.draw(screen, game if mode == "ar" else EmptyGame(game), fonts)
                    screen.set_clip(None)
                    if mode == "ar" and game.state in ("play", "over", "countdown"):
                        draw_stats_overlay(screen, game)
                else:
                    pygame.draw.rect(screen, (6, 7, 12), CAMV)
                    if video is not None:
                        screen.blit(pygame.transform.smoothscale(video, CAMV.size), CAMV.topleft)
                    else:
                        text(screen, fonts[3], cam_status, CAMV.center, C_DIM, center=True)
                    board.draw(screen, game, fonts)
                    draw_stats_vertical(screen, fonts, game, hs, suction, mode)
            elif big_view_is_camera:
                ar.draw(screen, BOARD, video, game if mode == "ar" else EmptyGame(game), world, calib,
                        poses.at(now - calib["delay"]), False, calibrating, fonts, walls_pts, board.sprites)
                if video is None:
                    text(screen, fonts[2], cam_status, (BOARD.centerx, BOARD.centery + 110), C_DIM, center=True)

                def inset(scr, rect):
                    mini.draw(scr, game if mode == "ar" else EmptyGame(game), fonts)
            else:
                board.draw(screen, game, fonts)

                def inset(scr, rect):
                    if video is not None:
                        scr.blit(pygame.transform.smoothscale(video, rect.size), rect.topleft)
                    else:
                        text(scr, fonts[3], cam_status, rect.center, C_DIM, center=True)
            if not VERTICAL:
                draw_panel(screen, fonts, game, inset, hs, suction, mode)
            if mode == "menu":
                draw_menu(screen, fonts, choice)
            elif mode == "settings":
                draw_settings(screen, fonts, set_row)
            else:
                if driving and big_view_is_camera:
                    warn = None
                    if mode == "ar" and game.state == "play" and not game.super_on and game.t > BUNNY_WAKE:
                        if any((b.x - game.x) ** 2 + (b.y - game.y) ** 2 < (1 / PX) ** 2 for b in game.bunnies
                               if game.t >= b.respawn_at):
                            warn = "DUST BUNNY CLOSE"
                    osd.draw(screen, VIEW, tel, (rcin.armed if rcin else rc_on or robot is None), v,
                             (rcin.throttle if rcin else v / max_v), turbo or game.super_on,
                             suction, (warn or (rcin.warning if rcin else None))
                             if video is not None or robot is None else (warn or "NO VIDEO"),
                             opts=cfg.osd_options())
                elif driving:
                    draw_hud(screen, fonts, CAMV if VERTICAL else BOARD, v, w, turbo or game.super_on, suction)
                if mode != "free":
                    draw_overlay(screen, fonts, game)
                else:
                    draw_overlay(screen, fonts, game, messages_only=True)
            rec.capture(screen)          # the frame goes into the video here ...
            draw_indicator(screen, rec)  # ... and the REC indicator only on screen
            pygame.display.flip()

            if TEST_SECONDS is not None and now - started >= TEST_SECONDS:
                print(f"Test: mode={mode} state={game.state} score={game.score} left={len(game.dots)}/{game.total_dots} "
                      f"supers left={len(game.supers)} coverage={game.coverage() * 100:.0f}% lives={game.lives}")
                if "--test-image" in sys.argv:
                    pygame.image.save(screen, str(HERE / "dusthunt-test.png"))
                running = False
            await asyncio.sleep(1 / 60)
    finally:
        saved = rec.stop()
        if saved:
            print("Recording saved:", saved)
        if robot is not None:
            await robot.wait()
            await rc(False)
            if go_home:
                await robot.send("app_charge")
        if camera is not None:
            await camera.stop()
        pygame.quit()
        if manager is not None:
            await manager.close()


async def _run_safely() -> None:
    """Run main and exit right after. Shows errors clearly instead of hanging
    when library background tasks refuse to close."""
    code = 0
    try:
        await main()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    except SystemExit as e:
        if e.code not in (None, 0):
            print(e.code if isinstance(e.code, str) else f"Exited ({e.code})")
            code = 1
    except Exception:
        import traceback

        traceback.print_exc()
        code = 1
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)


def run() -> None:
    try:
        asyncio.run(_run_safely())
    except KeyboardInterrupt:
        os._exit(0)


if __name__ == "__main__":
    run()
