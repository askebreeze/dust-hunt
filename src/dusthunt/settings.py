"""Shared settings for Dust Hunt and the FPV program, saved in ~/.dusthunt/settings.json.

Change them in Dust Hunt (menu → Settings) or edit settings.json by hand.
"""

import json
import sys
from pathlib import Path

from . import paths

FILE = paths.DATA / "settings.json"

# (key, section, label, values, display names)  – display None = str(value)
SPEC = [
    ("speed_calm", "Driving", "Speed", [0.10, 0.15, 0.20, 0.25], ["0.10 m/s", "0.15 m/s", "0.20 m/s", "0.25 m/s"]),
    ("speed_turbo", "Driving", "Turbo speed", [0.20, 0.25, 0.30], ["0.20 m/s", "0.25 m/s", "0.30 m/s (max)"]),
    ("turn_rate", "Driving", "Turn rate", [1.0, 1.5, 2.0, 2.5], ["Slow", "Medium", "Fast", "Very fast"]),
    ("expo", "Driving", "Stick expo", [0.0, 0.2, 0.4, 0.6], ["0 (linear)", "0.2", "0.4", "0.6"]),
    ("invert_turn", "Driving", "Invert left/right", [False, True], ["Off", "On"]),
    ("dust_spacing", "Game", "Dust spacing", [0.5, 0.7, 1.0], ["Dense (0.5 m)", "Normal (0.7 m)", "Sparse (1.0 m)"]),
    ("super_time", "Game", "Super Suction time", [5.0, 10.0, 15.0], ["5 s", "10 s", "15 s"]),
    ("bunny_rooms", "Game", "Dust bunnies", ["chase", "room"], ["Chase you everywhere", "Stay in their room"]),
    ("game_time", "Game", "Game time", [60, 120, 180, 300], ["1 min", "2 min", "3 min", "5 min"]),
    ("difficulty", "Game", "Difficulty", ["easy", "normal", "hard"],
     ["Easy – 2 slow bunnies", "Normal – 3 bunnies", "Hard – 4 fast bunnies"]),
    ("osd", "Display", "OSD", ["full", "simple", "off"], ["Full", "Simple", "Off"]),
    ("units", "Display", "Speed units", ["kmh", "ms"], ["km/h", "m/s"]),
    ("compass", "Display", "Compass", [True, False], ["On", "Off"]),
    ("ar_bunny_size", "Display", "AR dust bunny size", [0.75, 1.0, 1.5], ["Small", "Normal", "Large"]),
    ("rec_quality", "Recording", "Quality", ["1080p", "720p"], ["1080p", "720p"]),
    ("rec_fps", "Recording", "Frame rate", [30, 60], ["30 fps", "60 fps"]),
    ("auto_record", "Recording", "Record automatically", [False, True], ["Off", "On – when a game starts / ARM"]),
    ("rec_sound", "Recording", "Sound in recordings", [True, False], ["On", "Off"]),
    ("game_sound", "Sound", "Game sounds", [True, False], ["On", "Off"]),
    ("volume", "Sound", "Volume", [25, 50, 75, 100], ["25 %", "50 %", "75 %", "100 %"]),
    ("arm_beep", "Sound", "Beep on ARM / DISARM", [True, False], ["On", "Off"]),
    ("player", "Players", "Player (type to rename)", [0, 1, 2, 3], None),
]

DEFAULTS = {
    "speed_calm": 0.20, "speed_turbo": 0.30, "turn_rate": 2.0, "expo": 0.2, "invert_turn": False,
    "dust_spacing": 0.7, "super_time": 10.0, "bunny_rooms": "chase", "game_time": 180, "difficulty": "normal",
    "osd": "full", "units": "kmh", "compass": True, "ar_bunny_size": 1.0,
    "rec_quality": "1080p", "rec_fps": 30, "auto_record": False, "rec_sound": True,
    "game_sound": True, "volume": 75, "arm_beep": True,
    "player": 0, "players": ["Player 1", "Player 2", "Player 3", "Player 4"],
}

S = dict(DEFAULTS)
S["players"] = list(DEFAULTS["players"])
try:
    saved = json.loads(FILE.read_text())
    S.update({k: v for k, v in saved.items() if k in DEFAULTS})
except Exception:
    pass
if "--no-rec-audio" in sys.argv:
    S["rec_sound"] = False


def save():
    FILE.write_text(json.dumps(S, indent=1, ensure_ascii=False))


def display(key):
    for k, _, _, values, names in SPEC:
        if k == key:
            if key == "player":
                return S["players"][S["player"]]
            v = S[key]
            return names[values.index(v)] if names and v in values else str(v)
    return str(S.get(key))


def change(index, step):
    key, _, _, values, _ = SPEC[index]
    i = values.index(S[key]) if S[key] in values else 0
    S[key] = values[(i + step) % len(values)]


def player_name():
    return S["players"][S["player"]]


def expo(x):
    """Rates/expo like on a drone: softer around centre, full at the ends."""
    e = S["expo"]
    return (1 - e) * x + e * x * x * x


def osd_options():
    return {"level": S["osd"], "units": S["units"], "compass": S["compass"]}
