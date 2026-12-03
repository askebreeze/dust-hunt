"""RC transmitter input (Radiomaster TX16S / EdgeTX / OpenTX in USB Joystick mode), drone Mode 2.

Right stick:   pitch = drive forward/back, roll = turn
Left stick:    throttle = speed limit (bottom = crawl, top = full speed), yaw = turn
Switches (on channels): ARM, TURBO, SUCTION (3-position: Off/Balanced/Max), RECORD

Safety like Betaflight: you can only arm after the ARM switch has been seen OFF, and only
with the throttle at the bottom. Disarming stops the robot immediately.

The channel layout is stored in ~/.dusthunt/rc_mapping.json – create it with dusthunt-rc-setup.
"""

import json
from pathlib import Path

import pygame

from . import paths

MAPPING_FILE = paths.DATA / "rc_mapping.json"
NAME_HINTS = ("opentx", "edgetx", "tx16", "radiomaster", "frsky", "jumper", "boxer", "zorro", "pocket")

DEFAULT_MAPPING = {
    # EdgeTX default joystick: one axis per channel, AETR order, switches on CH5-CH8
    "axes": {
        "roll": {"axis": 0, "invert": False},
        "pitch": {"axis": 1, "invert": False},
        "throttle": {"axis": 2, "invert": False},
        "yaw": {"axis": 3, "invert": False},
    },
    "switches": {
        "arm": {"axis": 4, "invert": False},
        "turbo": {"axis": 5, "invert": False},
        "suction": {"axis": 6, "invert": False},
        "record": {"axis": 7, "invert": False},
    },
    "deadzone": 0.04,
    "arm_throttle_max": 0.08,  # throttle (0..1) must be below this to arm
}



def load_mapping():
    m = json.loads(json.dumps(DEFAULT_MAPPING))
    try:
        saved = json.loads(MAPPING_FILE.read_text())
        for key in ("axes", "switches"):
            m[key].update(saved.get(key, {}))
        for key in ("deadzone", "arm_throttle_max"):
            if key in saved:
                m[key] = saved[key]
    except Exception:
        pass
    return m


def find_transmitter():
    """Returns a pygame Joystick for a connected RC transmitter, or None."""
    for i in range(pygame.joystick.get_count()):
        j = pygame.joystick.Joystick(i)
        if any(h in j.get_name().lower() for h in NAME_HINTS):
            return j
    return None


class RCInput:
    def __init__(self, joystick):
        self.js = joystick
        self.name = joystick.get_name()
        self.m = load_mapping()
        self.armed = False
        self.seen_disarmed = False
        self.arm_block = "ARM SWITCH"   # reason shown in the OSD while arming is blocked
        self.prev = {}
        self.expo = 0.0   # rates/expo (set from settings each frame)

    def _axis(self, spec):
        a = spec.get("axis")
        if a is None or a >= self.js.get_numaxes():
            return 0.0
        v = self.js.get_axis(a)
        return -v if spec.get("invert") else v

    def stick(self, name):
        v = self._axis(self.m["axes"][name])
        dz = self.m["deadzone"]
        if abs(v) < dz:
            return 0.0
        return (abs(v) - dz) / (1 - dz) * (1 if v > 0 else -1)

    @property
    def throttle(self):
        """0 (bottom) .. 1 (top)."""
        return max(0.0, min(1.0, (self._axis(self.m["axes"]["throttle"]) + 1) / 2))

    def switch(self, name):
        spec = self.m["switches"].get(name)
        return self._axis(spec) if spec else -1.0

    def switch_on(self, name):
        return self.switch(name) > 0.33

    def suction_position(self):
        """3-position switch: 0 = Off, 1 = middle, 2 = max (mapped to the robot's own levels)."""
        v = self.switch("suction")
        return 0 if v < -0.33 else (1 if v < 0.33 else 2)

    def drive(self, max_speed, max_turn):
        """Velocity (m/s) and turn rate (rad/s, + = left) from the sticks."""
        scale = 0.25 + 0.75 * self.throttle  # bottom = crawl, top = full speed
        e = self.expo
        ex = lambda x: (1 - e) * x + e * x * x * x  # noqa: E731
        v = ex(self.stick("pitch")) * max_speed * scale
        turn = max(-1.0, min(1.0, ex(self.stick("roll")) + ex(self.stick("yaw"))))
        w = -turn * max_turn * (0.5 + 0.5 * scale)
        return v + 0.0, w + 0.0

    def update(self):
        """Call once per frame. Returns events: 'arm', 'disarm', 'record', 'turbo_on', 'turbo_off', 'suction'."""
        events = []
        arm_sw = self.switch_on("arm")
        if not arm_sw:
            self.seen_disarmed = True
            if self.armed:
                self.armed = False
                events.append("disarm")
            self.arm_block = None
        elif not self.armed:
            if not self.seen_disarmed:
                self.arm_block = "ARM SWITCH"
            elif self.throttle > self.m["arm_throttle_max"]:
                self.arm_block = "THROTTLE"
            else:
                self.armed = True
                self.arm_block = None
                events.append("arm")
        for name, ev_on, ev_off in (("record", "record", "record"), ("turbo", "turbo_on", "turbo_off")):
            now = self.switch_on(name)
            before = self.prev.get(name)
            if before is not None and now != before:
                events.append(ev_on if now else ev_off)
            self.prev[name] = now
        s = self.suction_position()
        if self.prev.get("suction") is not None and s != self.prev["suction"]:
            events.append("suction")
        self.prev["suction"] = s
        return events

    @property
    def turbo(self):
        return self.switch_on("turbo")

    @property
    def warning(self):
        return f"ARMING DISABLED: {self.arm_block}" if (self.arm_block and not self.armed) else None
