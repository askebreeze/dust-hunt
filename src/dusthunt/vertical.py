"""Dust Hunt in 9:16 portrait format – for phones, Reels and TikTok recordings.

Run:  dusthunt-vertical   (takes the same options as dusthunt)
"""

import sys


def run() -> None:
    if "--vertical" not in sys.argv:
        sys.argv.append("--vertical")  # must be set before the game module reads its layout
    from . import game

    game.run()


if __name__ == "__main__":
    run()
