#!/usr/bin/env python3
"""Builds a 3D model of your home from the vacuum's laser map and opens it in the browser.

Run:     dusthunt-map3d            (add --no-open to only build the file)
Result:  ~/.dusthunt/map3d.html    (a self-contained page; nothing is uploaded anywhere)
"""

import asyncio
import base64
import io
import json
import logging
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from PIL import Image
from vacuum_map_parser_roborock.image_parser import RoborockImageParser

from roborock.cli import RoborockContext

from . import paths

HERE = paths.DATA
OUT = paths.DATA / "map3d.html"
TEMPLATE = paths.ASSETS / "map3d_template.html"
PX = 0.05  # metres per map pixel (Roborock maps use 5 cm per pixel)

ROOM_COLORS = [
    (122, 162, 247), (247, 168, 110), (158, 206, 106), (224, 132, 196), (125, 207, 255),
    (255, 199, 119), (187, 154, 247), (115, 218, 202), (240, 120, 120), (200, 200, 120),
]
FLOOR = (176, 182, 196)
SCAN = (150, 156, 170)

# Capture the raw pixel map when the library parses it.
_captured: dict = {}
_orig_parse = RoborockImageParser.parse


def _capture(self, raw_data, width, height, *args, **kwargs):
    _captured.update(raw=bytes(raw_data), w=width, h=height)
    return _orig_parse(self, raw_data, width, height, *args, **kwargs)


RoborockImageParser.parse = _capture


async def fetch_map():
    context = RoborockContext()
    manager = await context.get_device_manager()
    await manager.ensure_device_manager()
    from . import robots

    device = robots.pick_device(list(manager._devices.values()), robots.wanted_robot())
    await device.v1_properties.start()
    trait = device.v1_properties.map_content
    await trait.refresh()
    map_data = trait.map_data
    await manager.close()
    return device, map_data


def room_names(device_id: str) -> dict[int, str]:
    cli = Path(sys.executable).with_name("roborock")  # installed with python-roborock[cli]
    try:
        out = subprocess.run(
            [str(cli), "rooms", "--device_id", device_id], capture_output=True, text=True, timeout=90
        ).stdout
        rooms = json.loads(out[out.index("{"):])["rooms"]
        return {int(r["segmentId"]): r.get("rawName") or f"Rum {r['segmentId']}" for r in rooms}
    except Exception as e:  # room names are nice to have, not required
        print("Could not fetch room names:", e)
        return {}


def build(map_data, names: dict[int, str]) -> dict:
    raw, w, h = _captured["raw"], _captured["w"], _captured["h"]
    dims = map_data.image.dimensions
    left, top = dims.left, dims.top

    def at(x, y):
        return raw[y * w + x] if 0 <= x < w and 0 <= y < h else 0

    def room_of(t):
        """Room id of a floor pixel, or None. Only rooms named in the app count."""
        if t in (0, 0xFF, 7) or t & 7 != 7:
            return None
        rid = t >> 3
        return rid if (not names or rid in names) else None

    def is_wall(t):
        return t == 1 or (t not in (0, 0xFF, 7) and t & 7 == 1)

    def structural(x, y):
        """Real wall: borders the outside or lies between two different rooms."""
        seen = set()
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                t = at(x + dx, y + dy)
                if t == 0:
                    return True
                rid = room_of(t)
                if rid is not None:
                    seen.add(rid)
        return len(seen) >= 2

    floor_img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    pix = floor_img.load()
    rooms: dict[int, list[float]] = {}
    xs, ys = [], []
    # category per pixel: 0 = nothing, 1 = wall, 2 = furniture edge, 3 = low furniture/obstacle
    cat = bytearray(w * h)

    for y in range(h):
        for x in range(w):
            t = raw[y * w + x]
            if t == 0:
                continue
            xs.append(x)
            ys.append(y)
            img_y = h - 1 - y
            if is_wall(t):
                cat[y * w + x] = 1 if structural(x, y) else 2
            elif t & 7 == 0:
                cat[y * w + x] = 3
            rid = room_of(t)
            if rid is not None:
                r = rooms.setdefault(rid, [0.0, 0.0, 0])
                r[0] += x
                r[1] += y
                r[2] += 1
            elif t == 7:
                pix[x, img_y] = (*SCAN, 255)
            elif not is_wall(t):
                pix[x, img_y] = (*FLOOR, 255)

    # Colour the rooms now that all rooms are known
    order = sorted(rooms)
    for y in range(h):
        for x in range(w):
            rid = room_of(raw[y * w + x])
            if rid is not None:
                pix[x, h - 1 - y] = (*ROOM_COLORS[order.index(rid) % len(ROOM_COLORS)], 255)

    # Merge pixels of the same category into long blocks per row
    runs: dict[int, list] = {1: [], 2: [], 3: []}
    for y in range(h):
        start, kind = None, 0
        for x in range(w + 1):
            k = cat[y * w + x] if x < w else 0
            if k != kind:
                if kind:
                    runs[kind].append([start, y, x - start])
                start, kind = x, k
    walls, inner, furniture = runs[1], runs[2], runs[3]

    buf = io.BytesIO()
    floor_img.save(buf, "PNG")

    def to_px(p):
        return [round(p.x / 50 - left, 2), round(p.y / 50 - top, 2)]

    room_list = []
    for rid in order:
        sx, sy, n = rooms[rid]
        room_list.append({
            "name": names.get(rid, f"Rum {rid}"),
            "x": round(sx / n, 1),
            "y": round(sy / n, 1),
            "area": round(n * PX * PX, 1),
            "color": "#%02x%02x%02x" % ROOM_COLORS[order.index(rid) % len(ROOM_COLORS)],
        })

    path = []
    if map_data.path and map_data.path.path:
        for segment in map_data.path.path:
            pts = [to_px(p) for p in segment]
            if len(pts) > 1:
                path.append(pts)

    obstacles = []
    for o in (getattr(map_data, "obstacles", None) or []):
        details = getattr(o, "details", None)
        label = None
        if details is not None:
            label = getattr(details, "description", None) or getattr(details, "type", None)
        obstacles.append({"p": to_px(o), "label": str(label) if label is not None else "Hinder"})

    charger = map_data.charger
    robot = map_data.vacuum_position
    return {
        "px": PX,
        "w": w,
        "h": h,
        "bounds": [min(xs), min(ys), max(xs), max(ys)] if xs else [0, 0, w, h],
        "floor": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode(),
        "walls": walls,
        "inner": inner,
        "furniture": furniture,
        "rooms": room_list,
        "charger": {"p": to_px(charger), "a": charger.a} if charger else None,
        "robot": {"p": to_px(robot), "a": robot.a} if robot else None,
        "path": path,
        "obstacles": obstacles,
        "made": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }


async def main() -> None:
    logging.basicConfig(level=logging.WARNING)
    print("Fetching the map from the vacuum...", flush=True)
    device, map_data = await fetch_map()
    if not _captured or map_data is None:
        raise SystemExit("Got no map from the vacuum.")
    names = room_names(device.duid)
    data = build(map_data, names)
    html = TEMPLATE.read_text(encoding="utf-8").replace(
        "__DATA__", json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
    )
    OUT.write_text(html, encoding="utf-8")
    print(
        f"Done: {OUT}\n"
        f"  {len(data['rooms'])} rooms, {len(data['walls'])} wall blocks, "
        f"{len(data['inner']) + len(data['furniture'])} furniture blocks, "
        f"{sum(len(s) for s in data['path'])} path points, {len(data['obstacles'])} obstacles"
    )
    if "--no-open" not in sys.argv:
        subprocess.run(["open", str(OUT)])


def run() -> None:
    asyncio.run(main())


if __name__ == "__main__":
    run()
