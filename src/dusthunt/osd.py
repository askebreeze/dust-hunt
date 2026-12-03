"""FPV drone OSD (Betaflight style) on top of the robot camera image.

Shows real values from the vacuum: name, ARMED/DISARMED, flight time, battery, link quality
(Wi-Fi RSSI), compass, speed, throttle, mode, suction and a home arrow with the distance to
the dock.
"""

import asyncio
import math
import time

import pygame

FONT_FILE = "/System/Library/Fonts/Menlo.ttc"  # falls back to pygame's default font elsewhere
WHITE = (240, 244, 250)
BLACK = (0, 0, 0)
WARN = (255, 70, 60)
DIRS = {0: "N", 45: "NE", 90: "E", 135: "SE", 180: "S", 225: "SW", 270: "W", 315: "NW"}

_fonts: dict = {}


def font(size):
    f = _fonts.get(size)
    if f is None:
        try:
            f = pygame.font.Font(FONT_FILE, size)
            f.set_bold(True)
        except Exception:
            f = pygame.font.Font(None, int(size * 1.4))
        _fonts[size] = f
    return f


def otext(surf, s, pos, size=18, color=WHITE, anchor="topleft"):
    """Text with a black outline, like on an analog OSD."""
    f = font(size)
    fg = f.render(s, True, color)
    bg = f.render(s, True, BLACK)
    r = fg.get_rect(**{anchor: pos})
    for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2), (-1, -1), (1, 1), (-1, 1), (1, -1)):
        surf.blit(bg, r.move(dx, dy))
    surf.blit(fg, r)
    return r


def oline(surf, a, b, width=2, color=WHITE):
    pygame.draw.line(surf, BLACK, a, b, width + 3)
    pygame.draw.line(surf, color, a, b, width)


def opoly(surf, pts, color=WHITE):
    pygame.draw.polygon(surf, BLACK, pts, 0)
    shrunk = [(cx + (x - cx) * 0.78, cy + (y - cy) * 0.78) for (x, y) in pts
              for cx, cy in [(sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))]]
    pygame.draw.polygon(surf, color, shrunk, 0)


class Telemetry:
    """Battery and signal are polled in the background; position and dock are set by the program."""

    def __init__(self, name="ROBOT"):
        self.name = name
        self.battery = None
        self.rssi = None
        self.updated = 0.0
        self.pose_time = 0.0
        self.pose = None        # (x, y, angle in radians), any unit as long as the dock uses the same
        self.home = None        # (x, y)
        self.units_per_m = 1.0  # position units per metre
        self.armed_since = None

    def set_pose(self, x, y, th):
        self.pose = (x, y, th)
        self.pose_time = time.monotonic()

    async def poll(self, props, every=12.0):
        while True:
            try:
                await props.status.refresh()
                self.battery = props.status.battery
                info = await props.command.send("get_network_info")
                if isinstance(info, list) and info:
                    info = info[0]
                if isinstance(info, dict) and "rssi" in info:
                    self.rssi = int(info["rssi"])
                self.updated = time.monotonic()
            except Exception:
                pass
            await asyncio.sleep(every)


def link_quality(rssi):
    if rssi is None:
        return None
    return max(0, min(100, int((rssi + 90) / 55 * 100)))


def draw(surf, rect: pygame.Rect, tel: Telemetry, armed: bool, v: float, throttle: float, turbo: bool,
         suction: str | None = None, extra_warning: str | None = None, opts: dict | None = None):
    """opts: level full/simple/off, units kmh/ms, compass True/False (from settings.osd_options())."""
    opts = opts or {}
    level = opts.get("level", "full")
    if level == "off":
        return
    simple = level == "simple"
    now = time.monotonic()
    blink = int(now * 2.5) % 2 == 0
    clip = surf.get_clip()
    surf.set_clip(rect)
    L, T, R, B = rect.left + 18, rect.top + 14, rect.right - 18, rect.bottom - 14
    cx, cy = rect.centerx, rect.centery
    s = max(14, int(min(rect.height / 32, rect.width / 30)))  # text size follows the view size

    # --- top left: name, battery, link -------------------------------------
    otext(surf, tel.name.upper(), (L, T), s)
    y = T + int(s * 1.5)
    if tel.battery is not None:
        bw, bh = int(s * 2.2), int(s * 0.95)
        box = pygame.Rect(L, y + 3, bw, bh)
        pygame.draw.rect(surf, BLACK, box.inflate(4, 4))
        pygame.draw.rect(surf, WHITE, box, 2)
        pygame.draw.rect(surf, WHITE, (box.right, box.centery - bh // 4, 4, bh // 2))
        col = WARN if tel.battery < 20 else WHITE
        pygame.draw.rect(surf, col, (box.x + 3, box.y + 3, int((bw - 6) * tel.battery / 100), bh - 6))
        otext(surf, f"{tel.battery}%", (box.right + 12, y), s, col)
    y += int(s * 1.5)
    lq = link_quality(tel.rssi)
    if lq is not None and not simple:
        otext(surf, f"LQ {lq:3d}%  {tel.rssi}dBm", (L, y), s, WARN if lq < 30 else WHITE)

    # --- top right: time and ARMED ----------------------------------------
    if armed:
        if tel.armed_since is None:
            tel.armed_since = now
        t = int(now - tel.armed_since)
        otext(surf, f"▸ {t // 60:02d}:{t % 60:02d}", (R, T), s, anchor="topright")
    else:
        tel.armed_since = None
        otext(surf, "--:--", (R, T), s, anchor="topright")
    otext(surf, "ARMED" if armed else "DISARMED", (R, T + int(s * 1.5)), s,
          WHITE if armed else WARN, anchor="topright")

    # --- compass tape, top centre -------------------------------------------
    heading = None
    if tel.pose is not None and opts.get("compass", True) and not simple:
        heading = (90 - math.degrees(tel.pose[2])) % 360  # north = up on the map
        half = rect.width * (0.16 if rect.width > 700 else 0.11)
        ty = T + int(s * 0.6)
        for deg in range(int(heading) - 60, int(heading) + 61):
            if deg % 15:
                continue
            x = cx + (deg - heading) / 60 * half
            d = deg % 360
            if d in DIRS:
                otext(surf, DIRS[d], (x, ty), s, anchor="midtop")
            else:
                oline(surf, (x, ty + 4), (x, ty + s * 0.7), 2)
        opoly(surf, [(cx, ty + s * 1.6), (cx - 7, ty + s * 2.2), (cx + 7, ty + s * 2.2)])
        otext(surf, f"{int(round(heading)) % 360:03d}", (cx, ty + int(s * 2.3)), int(s * 0.85), anchor="midtop")

    # --- crosshair and horizon ----------------------------------------------
    g, a = int(s * 0.5), int(s * 1.3)
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        oline(surf, (cx + dx * g, cy + dy * g), (cx + dx * a, cy + dy * a), 2)
    hw = rect.width * (0.16 if rect.width > 700 else 0.12)
    for side in ((-1, 1) if not simple else ()):
        oline(surf, (cx + side * rect.width * 0.07, cy), (cx + side * (rect.width * 0.07 + hw), cy), 2)
        oline(surf, (cx + side * (rect.width * 0.07 + hw), cy), (cx + side * (rect.width * 0.07 + hw), cy + 8), 2)
    # speed (left) and throttle (right)
    if opts.get("units", "kmh") == "ms":
        main, unit, second = f"{abs(v):.2f}", "M/S", f"{abs(v) * 3.6:.1f} KM/H"
    else:
        main, unit, second = f"{abs(v) * 3.6:.1f}", "KM/H", f"{v:+.2f} M/S"
    sr = otext(surf, main, (L, cy), int(s * 1.3), anchor="midleft")
    otext(surf, unit, (sr.right + 6, cy), int(s * 0.7), anchor="midleft")
    if not simple:
        otext(surf, second, (L, cy + int(s * 1.4)), int(s * 0.75), anchor="midleft")
        otext(surf, f"THR {int(abs(throttle) * 100):3d}%", (rect.right - rect.width * 0.04, cy), s,
              anchor="midright")
    otext(surf, "R" if v < -0.005 else "", (rect.right - rect.width * 0.04, cy + int(s * 1.4)), s,
          anchor="midright")

    # --- bottom: mode, home arrow, suction ----------------------------------
    otext(surf, "ACRO" if turbo else "ANGLE", (L, B), s, anchor="bottomleft")
    if suction:
        otext(surf, f"SUCTION {suction.upper()}", (R, B), s, anchor="bottomright")
    if tel.pose is not None and tel.home is not None:
        x, y0, th = tel.pose
        hx, hy = tel.home
        dist = math.hypot(hx - x, hy - y0) / tel.units_per_m
        rel = math.atan2(hy - y0, hx - x) - th          # counter-clockwise = to the left
        ax, ay = cx - int(s * 2.2), B - int(s * 0.9)
        r = s * 0.9
        # up on screen = straight ahead; rotate counter-clockwise by rel
        def rot(px, py):  # rotate a point counter-clockwise (on screen) by rel
            c, sn = math.cos(rel), math.sin(rel)
            return ax + px * c + py * sn, ay - px * sn + py * c
        pts = [rot(0, -r), rot(-r * 0.6, r * 0.7), rot(0, r * 0.3), rot(r * 0.6, r * 0.7)]
        opoly(surf, pts)
        otext(surf, f"H {dist:4.1f}M", (ax + int(s * 1.4), B), s, anchor="bottomleft")

    # --- varningar -------------------------------------------------------------
    warns = []
    if tel.battery is not None and tel.battery < 20:
        warns.append("LOW BATTERY")
    if tel.pose_time and now - tel.pose_time > 6:
        warns.append("NO POSITION")
    if tel.updated and now - tel.updated > 40:
        warns.append("LINK LOST")
    if extra_warning:
        warns.append(extra_warning)
    if blink:
        for i, wtxt in enumerate(warns[:2]):
            otext(surf, wtxt, (cx, cy + int(s * 3) + i * int(s * 1.5)), int(s * 1.1), WARN, anchor="midtop")
    surf.set_clip(clip)
