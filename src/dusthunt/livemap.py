#!/usr/bin/env python3
"""Live 3D map: shows where the vacuum is right now, which way it faces, its path and battery.

Run:    dusthunt-livemap      (opens http://localhost:8765 – only reachable from your own computer)
Stop:   Ctrl-C
"""

import asyncio
import json
import logging
import subprocess
import sys
import time

from aiohttp import web

from . import map3d  # builds the 3D page (and captures the raw map)
from roborock.cli import RoborockContext

PORT = 8765
FAST = 1.0   # seconds between updates while the robot moves
SLOW = 5.0   # seconds between updates while it stands still
MAX_PATH_POINTS = 4000

STATES = {
    1: "Starting", 2: "Charger disconnected", 3: "Idle", 4: "Remote control", 5: "Cleaning", 6: "Returning home",
    7: "Manual mode", 8: "Charging", 9: "Charging problem", 10: "Paused", 11: "Spot cleaning", 12: "Error",
    13: "Shutting down", 14: "Updating", 15: "Docking", 16: "Going to target", 17: "Zone cleaning",
    18: "Room cleaning", 22: "Emptying the bin", 28: "In call", 29: "Mapping", 100: "Fully charged",
}
ACTIVE = {4, 5, 6, 7, 11, 15, 16, 17, 18, 29}


async def main() -> None:
    logging.basicConfig(level=logging.WARNING)
    print("Connecting to the vacuum and building the 3D map...", flush=True)
    context = RoborockContext()
    manager = await context.get_device_manager()
    await manager.ensure_device_manager()
    from . import robots

    device = robots.pick_device(list(manager._devices.values()), robots.wanted_robot())
    props = device.v1_properties
    await props.start()
    trait = props.map_content
    await trait.refresh()
    names = await asyncio.to_thread(map3d.room_names, device.duid)
    data = map3d.build(trait.map_data, names)
    data["live"] = True
    html = map3d.TEMPLATE.read_text(encoding="utf-8").replace(
        "__DATA__", json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
    )

    # positions use the same origin as the 3D model
    dims = trait.map_data.image.dimensions
    left0, top0 = dims.left, dims.top

    def px(p):
        return [round(p.x / 50 - left0, 2), round(p.y / 50 - top0, 2)]

    live: dict = {"ok": False, "error": "startar"}

    async def poll() -> None:
        while True:
            delay = SLOW
            try:
                await props.status.refresh()
                code = props.status.state
                code = int(code) if code is not None else None
                await trait.refresh()
                md = trait.map_data
                path = [[px(p) for p in seg] for seg in (md.path.path if md and md.path else []) if len(seg) > 1]
                total = sum(len(s) for s in path)
                if total > MAX_PATH_POINTS:  # thin out long paths
                    step = total // MAX_PATH_POINTS + 1
                    path = [s[::step] + [s[-1]] for s in path]
                robot = md.vacuum_position if md else None
                live.clear()
                live.update(
                    ok=True,
                    t=time.time(),
                    code=code,
                    state=STATES.get(code, f"State {code}"),
                    battery=props.status.battery,
                    robot={"p": px(robot), "a": robot.a} if robot else None,
                    path=path,
                )
                delay = FAST if code in ACTIVE else SLOW
            except Exception as e:
                live.update(ok=False, error=str(e))
            await asyncio.sleep(delay)

    async def index(_request):
        return web.Response(text=html, content_type="text/html", headers={"Cache-Control": "no-store"})

    async def live_json(_request):
        return web.json_response(live, headers={"Cache-Control": "no-store"})

    app = web.Application()
    app.router.add_get("/", index)
    app.router.add_get("/live.json", live_json)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", PORT).start()
    task = asyncio.create_task(poll())

    url = f"http://localhost:{PORT}"
    print(f"Live map running on {url}  (stop with Ctrl-C)", flush=True)
    if "--no-open" not in sys.argv:
        subprocess.run(["open", url])
    try:
        if "--test-seconds" in sys.argv:
            await asyncio.sleep(float(sys.argv[sys.argv.index("--test-seconds") + 1]))
            print("Test:", json.dumps({k: v for k, v in live.items() if k != "path"}, ensure_ascii=False),
                  "| path points:", sum(len(s) for s in live.get("path", [])))
        else:
            await asyncio.Event().wait()
    finally:
        task.cancel()
        await runner.cleanup()
        await manager.close()


def run() -> None:
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nLive map stopped.")


if __name__ == "__main__":
    run()
