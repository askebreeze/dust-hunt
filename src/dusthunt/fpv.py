#!/usr/bin/env python3
"""FPV: drive a Roborock robot vacuum with a game controller or an RC transmitter and watch
its live camera with a drone-style OSD.

Run:          dusthunt-fpv
Options:      --sim           the vacuum does not move, commands are only printed (no camera)
              --no-camera     drive without live video
              --robot "Name"  choose a robot if there are several on the account

Game controller (PlayStation names, Xbox in brackets):
  R2 (RT)          throttle – the harder you press, the faster
  L2 (LT)          reverse
  Left stick       steer left/right, and drive forward/back if you don't use R2/L2
  Square (X)       turbo on/off
  Cross (A)        "I'm here" (the robot speaks)
  Circle (B)       stop
  R1 (RB)          save a camera photo (~/.dusthunt/photos)
  D-pad up/down    suction stronger/weaker (the levels of your model, plus Off)
                   Suction works by starting a cleaning run and taking it over with remote control.
  Triangle (Y)     return to the dock and quit
  Options (Start)  quit

RC transmitter (EdgeTX/OpenTX "USB Joystick", drone Mode 2): see rc.py and run dusthunt-rc-setup.
"""

import asyncio
import math
import io
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ["SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS"] = "1"

import pygame  # noqa: E402
from pygame._sdl2 import controller  # noqa: E402

from . import osd  # noqa: E402  (FPV drone OSD)
from . import settings as cfg  # noqa: E402  (shared settings: speeds, expo, OSD – change them in Dust Hunt → Settings)

MAX_SPEED_CALM = 0.15   # m/s calm (defaults; the real values come from settings)
MAX_SPEED_TURBO = 0.30  # m/s turbo (the robot maximum)
MAX_TURN = 2.0          # rad/s at full stick
SEND_EVERY = 0.2        # seconds between movement commands
MOVE_MS = 600           # how long each movement command lasts (ms)
STICK_DEADZONE = 0.15
TRIGGER_DEADZONE = 0.05
FLIP_TURN = False       # set True if left and right are swapped (or use Settings)

SUCTION = [(None, "Off"), (101, "Quiet"), (102, "Balanced"), (103, "Turbo"), (104, "Max")]

from . import paths  # noqa: E402

HERE = paths.DATA
MAP_FILE = paths.DATA / "map.png"
PHOTO_DIR = paths.PHOTOS
DRY_RUN = "--sim" in sys.argv
USE_CAMERA = not DRY_RUN and "--no-camera" not in sys.argv
TEST_SECONDS = float(sys.argv[sys.argv.index("--test-seconds") + 1]) if "--test-seconds" in sys.argv else None

WIN_W, WIN_H = 1020, 600
VIDEO = pygame.Rect(16, 16, 720, 540)
PANEL_X = VIDEO.right + 20

RC_LEGEND = [
    ("Right stick", "drive / turn"),
    ("Left stick", "speed / turn"),
    ("ARM switch", "arm / disarm"),
    ("TURBO switch", "turbo"),
    ("3-pos switch", "suction"),
    ("Setup", "rc_setup.py"),
]

LEGEND = [
    ("R2 / L2", "throttle / reverse"),
    ("Left stick", "steer"),
    ("Square", "turbo"),
    ("Cross", "\"I'm here\""),
    ("Circle", "stop"),
    ("R1", "photo"),
    ("D-pad", "suction"),
    ("Triangle", "go home"),
    ("Options", "quit"),
]

BG = (24, 26, 32)
PANEL = (34, 37, 46)
FG = (230, 232, 238)
DIM = (140, 146, 160)
ACCENT = (90, 170, 255)
TURBO_COL = (255, 140, 60)
LIVE = (235, 70, 70)


def stick(ctrl, axis) -> float:
    v = max(-1.0, min(1.0, ctrl.get_axis(axis) / 32767))
    if abs(v) < STICK_DEADZONE:
        return 0.0
    return (abs(v) - STICK_DEADZONE) / (1 - STICK_DEADZONE) * (1 if v > 0 else -1)


def trigger(ctrl, axis) -> float:
    v = max(0.0, min(1.0, ctrl.get_axis(axis) / 32767))
    return 0.0 if v < TRIGGER_DEADZONE else v


class Robot:
    """Sends commands to the vacuum, at most one movement command at a time."""

    def __init__(self, cmd):
        self.cmd = cmd
        self.seq = 0
        self.levels = list(SUCTION)    # [(code or None, name)], set per model by apply_caps()
        self.suction = len(self.levels) - 1  # index in self.levels
        self.task: asyncio.Task | None = None
        self.status = "Redo"
        self.rc_active = False
        self.cleaning = False   # a cleaning run is active under remote control (= suction on)

    @property
    def suction_on(self) -> bool:
        return self.levels[self.suction][0] is not None

    async def rc_start(self) -> None:
        """Starts remote control. With suction: start a cleaning run first and take it over,
        then the suction motor keeps running (tested on S6 MaxV)."""
        if self.suction_on:
            await self.send("set_custom_mode", [self.levels[self.suction][0]])
            await self.send("app_start")
            await asyncio.sleep(1.5)
            self.cleaning = True
        await self.send("app_rc_start")
        self.rc_active = True

    async def rc_end(self) -> None:
        """Ends remote control and stops the cleaning run so the robot does not continue on its own."""
        await self.wait()
        await self.send("app_rc_end")
        if self.cleaning:
            await self.send("app_stop")
            self.cleaning = False
        self.rc_active = False

    async def _reswitch(self) -> None:
        await self.rc_end()
        await self.rc_start()

    async def read_suction(self, props) -> None:
        """Reads the current suction level from the vacuum."""
        try:
            await props.status.refresh()
            codes = [c for c, _ in self.levels]
            if props.status.fan_power in codes:
                self.suction = codes.index(props.status.fan_power)
        except Exception:
            pass

    def apply_caps(self, caps) -> None:
        """Use this model's own suction levels."""
        if caps.suction:
            self.levels = list(caps.suction)
            self.suction = len(self.levels) - 1

    @property
    def level_name(self) -> str:
        return self.levels[self.suction][1]

    def set_switch_suction(self, position: int) -> str:
        """3-position switch: 0 = Off, 1 = middle level, 2 = strongest level."""
        n = len(self.levels)
        return self.set_suction((0, max(1, (n - 1) // 2), n - 1)[position])

    def set_suction(self, index: int) -> str:
        """Jump to a suction level (index in self.levels)."""
        return self.change_suction(index - self.suction)

    def change_suction(self, step: int) -> str:
        was_on = self.suction_on
        self.suction = max(0, min(len(self.levels) - 1, self.suction + step))
        code, name = self.levels[self.suction]
        if self.rc_active and was_on != self.suction_on:
            asyncio.create_task(self._reswitch())  # suction on/off needs a remote-control restart
        elif code is not None:
            asyncio.create_task(self.send("set_custom_mode", [code]))
        return name

    def idle(self) -> bool:
        return self.task is None or self.task.done()

    def fire(self, name: str, params=None) -> None:
        self.task = asyncio.create_task(self.send(name, params))

    async def send(self, name: str, params=None):
        if DRY_RUN or self.cmd is None:
            print("prov:", name, params or "", flush=True)
            return None
        try:
            return await self.cmd.send(name, params)
        except Exception as e:  # shown in the window, the program continues
            self.status = f"Error: {e}"
            return None

    def move(self, velocity: float, omega: float) -> None:
        self.seq += 1
        self.fire(
            "app_rc_move",
            [{"omega": round(omega, 1), "velocity": round(velocity, 2), "seqnum": self.seq, "duration": MOVE_MS}],
        )

    async def wait(self) -> None:
        if self.task is not None:
            await asyncio.gather(self.task, return_exceptions=True)


_CROP: dict = {}


def load_map(max_w: int, max_h: int, png: bytes | None = None):
    """Loads the map image (from file or fresh from the vacuum) and crops the empty border."""
    if png is not None:
        img = pygame.image.load(io.BytesIO(png), "map.png")
    elif MAP_FILE.exists():
        img = pygame.image.load(str(MAP_FILE))
    else:
        return None
    w, h = img.get_size()
    bounds = _CROP.get((w, h))
    if bounds is None:  # computed once per map size
        bg = img.get_at((0, 0))
        xs = [x for x in range(0, w, 4) if any(img.get_at((x, y)) != bg for y in range(0, h, 8))]
        ys = [y for y in range(0, h, 4) if any(img.get_at((x, y)) != bg for x in range(0, w, 8))]
        bounds = img.get_rect()
        if xs and ys:
            bounds = pygame.Rect(xs[0], ys[0], xs[-1] - xs[0] + 1, ys[-1] - ys[0] + 1).inflate(16, 16).clip(bounds)
        _CROP[(w, h)] = bounds
    img = img.subsurface(bounds)
    scale = min(max_w / img.get_width(), max_h / img.get_height())
    return pygame.transform.smoothscale(img, (int(img.get_width() * scale), int(img.get_height() * scale)))


def text(screen, font, s, pos, color=FG):
    screen.blit(font.render(s, True, color), pos)


def draw(screen, fonts, state, video_surface, map_img):
    big, font, small = fonts
    screen.fill(BG)

    # --- Video -------------------------------------------------------------
    pygame.draw.rect(screen, (10, 11, 14), VIDEO)
    if video_surface is not None:
        screen.blit(video_surface, VIDEO.topleft)
    else:
        msg = state["camera_status"]
        surf = font.render(msg, True, DIM)
        screen.blit(surf, surf.get_rect(center=(VIDEO.centerx, VIDEO.centery + 110)))

    # FPV OSD on top of the video
    thr = state.get("throttle")
    if "tel" in state:  # not yet on the very first "connecting" frame
        osd.draw(screen, VIDEO, state["tel"], state["armed"], state["v"],
             thr if thr is not None else (state["v"] / state["max_v"] if state["max_v"] else 0),
             state["turbo"], state["suction"],
             state.get("rc_warning") or (None if video_surface is not None else "NO VIDEO"),
             opts=cfg.osd_options())

    # --- Panel -------------------------------------------------------------
    panel = pygame.Rect(PANEL_X - 8, 16, WIN_W - PANEL_X - 8, VIDEO.height)
    pygame.draw.rect(screen, PANEL, panel, border_radius=10)
    x = PANEL_X + 6
    text(screen, big, state["name"], (x, 28))
    text(screen, small, state["ctrl_name"], (x, 62), DIM)

    if map_img is not None:
        screen.blit(map_img, (x, 88))
        y = 88 + map_img.get_height() + 14
    else:
        y = 92

    # spakvisare
    cx, cy, r = x + 44, y + 44, 40
    pygame.draw.circle(screen, (50, 54, 64), (cx, cy), r)
    pygame.draw.circle(screen, DIM, (cx, cy), r, 2)
    dx = int(-state["w"] / MAX_TURN * (r - 6))
    dy = int(-state["v"] / MAX_SPEED_TURBO * (r - 6))
    pygame.draw.circle(screen, TURBO_COL if state["turbo"] else ACCENT, (cx + dx, cy + dy), 7)
    text(screen, small, f"max {state['max_v']:.2f} m/s", (x + 100, y + 30), DIM)
    y += 100

    for key, what in (RC_LEGEND if state.get("rc") else LEGEND):
        text(screen, small, key, (x, y), FG)
        text(screen, small, what, (x + 110, y), DIM)
        y += 21

    text(screen, small, state["status"], (VIDEO.x, WIN_H - 32))
    pygame.display.flip()


async def connect_robot():
    from . import robots

    return await robots.connect()


async def _old_connect_robot():
    from roborock.cli import RoborockContext

    context = RoborockContext()
    manager = await context.get_device_manager()
    await manager.ensure_device_manager()
    devices = [d for d in manager._devices.values() if d.v1_properties is not None]
    if not devices:
        raise SystemExit("No Roborock found on the account.")
    return manager, devices[0]


async def refresh_minimap(device, holder: dict, tel=None) -> None:
    """Fetches a fresh map image (with the robot position) every second."""
    await device.v1_properties.start()
    trait = device.v1_properties.map_content
    while True:
        try:
            await trait.refresh()
            md = trait.map_data
            if tel is not None and md is not None and md.vacuum_position is not None:
                vp = md.vacuum_position
                tel.set_pose(vp.x, vp.y, math.radians(vp.a))  # millimeter
                tel.units_per_m = 1000.0
                if md.charger is not None:
                    tel.home = (md.charger.x, md.charger.y)
            if trait.image_content:
                holder["png"] = trait.image_content
                holder["n"] += 1
        except Exception:
            pass
        await asyncio.sleep(1.0)


async def start_camera(camera):
    try:
        await camera.start()
    except Exception as e:
        camera.status = f"No camera: {e}"


async def main() -> None:
    logging.basicConfig(level=logging.WARNING)
    pygame.init()
    controller.init()
    pads = [i for i in range(controller.get_count()) if controller.is_controller(i)]
    ctrl = controller.Controller(pads[0]) if pads else None
    from . import rc as rcmod
    tx = rcmod.find_transmitter()
    rcin = rcmod.RCInput(tx) if tx else None   # RC transmitter (Mode 2) takes priority
    if ctrl is None and rcin is None:
        raise SystemExit("No controller or RC transmitter found. Connect one and try again.")

    def rumble(lo, hi, ms):
        if ctrl is not None:
            ctrl.rumble(lo, hi, ms)

    screen = pygame.display.set_mode((WIN_W, WIN_H))
    pygame.display.set_caption("Roborock FPV")
    fonts = (pygame.font.Font(None, 36), pygame.font.Font(None, 28), pygame.font.Font(None, 21))
    map_img = load_map(WIN_W - PANEL_X - 24, 170)

    state = {
        "name": "Simulation" if DRY_RUN else "Connecting...",
        "ctrl_name": rcin.name if rcin else ctrl.name,
        "status": "Connecting to the vacuum...",
        "camera_status": "No camera in simulation" if not USE_CAMERA else "Camera starting...",
        "turbo": False, "suction": SUCTION[-1][1], "v": 0.0, "w": 0.0, "max_v": MAX_SPEED_CALM, "fps": 0.0,
    }
    draw(screen, fonts, state, None, map_img)
    pygame.event.pump()

    manager = None
    camera = None
    minimap = {"png": None, "n": 0}
    shown_map = 0
    tel = osd.Telemetry("Simulation")
    state.update(tel=tel, armed=False)
    if DRY_RUN:
        robot = Robot(None)
        robot.status = "Simulation: the vacuum does not move"
    else:
        manager, device = await connect_robot()
        state["name"] = device.name
        tel.name = device.name
        from . import robots

        caps = await robots.probe(device)
        print(f"{device.name}: {caps.describe()}")
        if not caps.remote:
            raise SystemExit(f"{caps.model_name} does not support remote control (manual driving), which the FPV "
                             "program needs. The map tools (dusthunt-map3d, dusthunt-livemap) still work.")
        robot = Robot(device.v1_properties.command)
        robot.apply_caps(caps)
        await robot.read_suction(device.v1_properties)
        asyncio.create_task(refresh_minimap(device, minimap, tel))
        asyncio.create_task(tel.poll(device.v1_properties))
        if USE_CAMERA and not caps.camera:
            state["camera_status"] = f"{caps.model_name} has no live camera"
        elif USE_CAMERA:
            from .camera import RobotCamera

            camera = RobotCamera(device)
            asyncio.create_task(start_camera(camera))
    if rcin is None:
        await robot.rc_start()
        rumble(0.4, 0.4, 250)
        if not DRY_RUN:
            robot.status = "Drive carefully!"
    else:
        robot.status = "RC: flip the ARM switch (throttle at the bottom) to drive"

    loop = asyncio.get_running_loop()
    started = loop.time()
    turbo = moving = go_home = False
    last_send = 0.0
    video_surface = None
    shown_frames = 0
    fps_t, fps_n = loop.time(), 0
    running = True
    try:
        while running:
            for ev in pygame.event.get():
                if ev.type == pygame.QUIT or (ev.type == pygame.KEYDOWN and ev.key == pygame.K_ESCAPE):
                    running = False
                elif ev.type == pygame.CONTROLLERDEVICEREMOVED and ctrl is not None and not ctrl.attached():
                    ctrl = None
                    robot.status = "Controller disconnected"
                elif ev.type == pygame.CONTROLLERDEVICEADDED and ctrl is None and controller.is_controller(ev.device_index):
                    ctrl = controller.Controller(ev.device_index)
                    robot.status = "Controller is back"
                elif ev.type == pygame.CONTROLLERBUTTONDOWN:
                    b = ev.button
                    if b == pygame.CONTROLLER_BUTTON_START:
                        running = False
                    elif b == pygame.CONTROLLER_BUTTON_X:
                        turbo = not turbo
                        rumble(0.2, 0.8 if turbo else 0.2, 150)
                    elif b == pygame.CONTROLLER_BUTTON_A:
                        asyncio.create_task(robot.send("find_me"))
                    elif b == pygame.CONTROLLER_BUTTON_B:
                        robot.move(0.0, 0.0)
                        moving = False
                    elif b == pygame.CONTROLLER_BUTTON_RIGHTSHOULDER:
                        if camera is not None and camera.latest is not None:
                            data, size = camera.latest
                            PHOTO_DIR.mkdir(exist_ok=True)
                            path = PHOTO_DIR / f"{datetime.now():%Y-%m-%d_%H-%M-%S}.png"
                            pygame.image.save(pygame.image.frombuffer(data, size, "RGB"), str(path))
                            robot.status = f"Photo saved: {path.name}"
                            rumble(0.6, 0.6, 80)
                        else:
                            robot.status = "No camera image to save yet"
                    elif b in (pygame.CONTROLLER_BUTTON_DPAD_UP, pygame.CONTROLLER_BUTTON_DPAD_DOWN):
                        name = robot.change_suction(1 if b == pygame.CONTROLLER_BUTTON_DPAD_UP else -1)
                        robot.status = f"Suction: {name}"
                        rumble(0.1 + 0.2 * robot.suction, 0.1, 120)
                    elif b == pygame.CONTROLLER_BUTTON_Y:
                        go_home = True
                        running = False

            # RC transmitter: switches and Mode 2 sticks
            if rcin is not None:
                for ev in rcin.update():
                    if ev == "arm":
                        robot.set_switch_suction(rcin.suction_position())
                        await robot.rc_start()
                        robot.status = "ARMED – drive carefully!"
                    elif ev == "disarm":
                        robot.move(0.0, 0.0)
                        moving = False
                        await robot.rc_end()
                        robot.status = "DISARMED"
                    elif ev == "suction":
                        robot.status = f"Suction: {robot.set_switch_suction(rcin.suction_position())}"
                turbo = rcin.turbo

            max_v = float(cfg.S["speed_turbo"] if turbo else cfg.S["speed_calm"])
            max_turn = float(cfg.S["turn_rate"])
            if rcin is not None:
                rcin.expo = cfg.S["expo"]
                v, w = rcin.drive(max_v, max_turn) if rcin.armed else (0.0, 0.0)
                gas, ly, lx = None, 0.0, 0.0
            elif ctrl is not None:
                gas = trigger(ctrl, pygame.CONTROLLER_AXIS_TRIGGERRIGHT) - trigger(ctrl, pygame.CONTROLLER_AXIS_TRIGGERLEFT)
                ly = cfg.expo(-stick(ctrl, pygame.CONTROLLER_AXIS_LEFTY))
                lx = cfg.expo(stick(ctrl, pygame.CONTROLLER_AXIS_LEFTX))
            else:
                gas = ly = lx = 0.0
            if gas is not None:
                v = (gas if gas != 0 else ly) * max_v + 0.0          # + 0.0 removes "-0.00"
                w = -lx * max_turn + 0.0
            if FLIP_TURN != bool(cfg.S["invert_turn"]):
                w = -w
            active = abs(v) > 0.005 or abs(w) > 0.05

            now = loop.time()
            if active and now - last_send >= SEND_EVERY and robot.idle():
                robot.move(v, w)
                last_send = now
                moving = True
            elif not active and moving and robot.idle():
                robot.move(0.0, 0.0)
                moving = False

            # ny videobild?
            if camera is not None and camera.frames != shown_frames and camera.latest is not None:
                data, size = camera.latest
                frame = pygame.image.frombuffer(data, size, "RGB")
                video_surface = pygame.transform.smoothscale(frame, VIDEO.size)
                fps_n += camera.frames - shown_frames
                shown_frames = camera.frames
            if now - fps_t >= 1.0:
                state["fps"] = fps_n / (now - fps_t)
                fps_t, fps_n = now, 0
            if camera is not None:
                state["camera_status"] = camera.status
            if minimap["n"] != shown_map:
                try:
                    map_img = load_map(WIN_W - PANEL_X - 24, 170, minimap["png"])
                except Exception:
                    pass
                shown_map = minimap["n"]

            state.update(rc=rcin is not None, rc_warning=rcin.warning if rcin else None,
                         throttle=rcin.throttle if rcin else None,
                         armed=(rcin.armed if rcin else robot.rc_active or DRY_RUN), suction=robot.level_name, turbo=turbo, v=v, w=w, max_v=max_v, status=robot.status)
            draw(screen, fonts, state, video_surface, map_img)
            if TEST_SECONDS is not None and now - started >= TEST_SECONDS:
                print(f"Test done: {camera.frames if camera else 0} camera frames, camera: "
                      f"{camera.status if camera else '-'}, status: {robot.status}")
                if DRY_RUN and "--test-image" in sys.argv:
                    pygame.image.save(screen, str(HERE / "fpv-layout.png"))
                running = False
            await asyncio.sleep(1 / 30)
    finally:
        await robot.rc_end()
        if go_home:
            await robot.send("app_charge")
            print("Returning to the dock.")
        if camera is not None:
            await camera.stop()
        print("Remote control ended.")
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
