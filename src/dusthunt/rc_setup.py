#!/usr/bin/env python3
"""Learn the channel layout of your RC transmitter (Radiomaster TX16S etc.), drone Mode 2.

1. Connect the transmitter with USB-C and choose "USB Joystick (HID)" on the radio.
2. Run:  dusthunt-rc-setup
3. Move each stick/switch when asked. Press Enter to skip a step.
The result is saved in ~/.dusthunt/rc_mapping.json and used by dusthunt and dusthunt-fpv.
"""

import json
import os
import select
import sys
import time

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ["SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS"] = "1"
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame  # noqa: E402

from . import rc  # noqa: E402

STEPS = [
    ("axes", "pitch", "Push the RIGHT stick fully UP (forward) and hold it"),
    ("axes", "roll", "Push the RIGHT stick fully RIGHT and hold it"),
    ("axes", "yaw", "Push the LEFT stick fully RIGHT and hold it"),
    ("axes", "throttle", "Push the LEFT stick (throttle) fully UP and hold it"),
    ("switches", "arm", "Flip the switch you want as ARM to the ARMED position"),
    ("switches", "turbo", "Flip the switch you want as TURBO to ON"),
    ("switches", "suction", "Set the 3-position switch you want for SUCTION to the MAX position"),
    ("switches", "record", "Flip the switch you want as RECORD to ON"),
]


def enter_pressed():
    r, _, _ = select.select([sys.stdin], [], [], 0)
    if r:
        sys.stdin.readline()
        return True
    return False


def values(js):
    pygame.event.pump()
    return [js.get_axis(a) for a in range(js.get_numaxes())]


def main():
    pygame.init()
    pygame.joystick.init()
    js = rc.find_transmitter()
    if js is None:
        names = [pygame.joystick.Joystick(i).get_name() for i in range(pygame.joystick.get_count())]
        sys.exit(f"No RC transmitter found. Connected: {names or 'none'}.\n"
                 "Connect the radio with USB and choose 'USB Joystick (HID)'.")
    print(f"Found: {js.get_name()} ({js.get_numaxes()} channels)\n")
    print("Centre both sticks, throttle at the BOTTOM, all switches OFF – then press Enter.")
    input()
    base = values(js)
    mapping = {"axes": {}, "switches": {}}
    used = set()
    for group, name, prompt in STEPS:
        print(f"\n{prompt}   (Enter = skip)")
        found = None
        held_since = None
        while True:
            if enter_pressed():
                print("  skipped")
                break
            cur = values(js)
            deltas = [(abs(cur[a] - base[a]), a) for a in range(len(cur)) if a not in used]
            d, a = max(deltas) if deltas else (0, None)
            if d > 0.5:
                if found == a:
                    if time.monotonic() - held_since > 0.6:
                        break
                else:
                    found, held_since = a, time.monotonic()
            else:
                found = None
            time.sleep(0.02)
        if found is None:
            continue
        v = values(js)[found]
        if name == "throttle":
            invert = v < base[found]           # top must be the high value
        else:
            invert = v < 0                     # up/right/on must be positive
        mapping[group][name] = {"axis": found, "invert": invert}
        used.add(found)
        print(f"  -> channel {found + 1}{' (inverted)' if invert else ''}")
        if group == "axes" and name != "throttle":
            print("  release the stick...")
            while abs(values(js)[found] - base[found]) > 0.2:
                time.sleep(0.02)
    rc.MAPPING_FILE.write_text(json.dumps(mapping, indent=1))
    print(f"\nSaved {rc.MAPPING_FILE}")
    print("Test it: the live view below shows what the programs will see (Ctrl-C to quit).\n")
    r = rc.RCInput(js)
    try:
        while True:
            pygame.event.pump()
            r.update()
            v, w = r.drive(0.3, 2.0)
            print(f"\r  speed {v:+.2f} m/s  turn {w:+.1f} rad/s  throttle {r.throttle * 100:3.0f}%  "
                  f"{'ARMED   ' if r.armed else 'DISARMED'}  turbo {'on ' if r.turbo else 'off'}  "
                  f"suction {['Off', 'Mid', 'Max'][r.suction_position()]:4s}  "
                  f"rec {'on ' if r.switch_on('record') else 'off'}  {r.warning or '':28s}", end="", flush=True)
            time.sleep(0.05)
    except KeyboardInterrupt:
        print()


def run() -> None:
    main()


if __name__ == "__main__":
    run()
