"""Where Dust Hunt keeps things.

User data (settings, high scores, calibration, recordings, photos, map cache) lives in
~/.dusthunt – or wherever the DUSTHUNT_HOME environment variable points. Files that ship
with the package (dust bunny sprites, the 3D map template) live in assets/.
"""

import os
from pathlib import Path

DATA = Path(os.environ.get("DUSTHUNT_HOME", Path.home() / ".dusthunt")).expanduser()
DATA.mkdir(parents=True, exist_ok=True)
ASSETS = Path(__file__).resolve().parent / "assets"
RECORDINGS = DATA / "recordings"
PHOTOS = DATA / "photos"
