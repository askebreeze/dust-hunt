"""Screen recording of the game window straight to .mp4 (via ffmpeg), with the game sounds.

Frames are captured *before* the REC indicator is drawn, so the indicator is
visible to the player but never appears in the video. Frames are encoded in a
background thread so the game does not stutter. The video is upscaled to full
HD (1080x1920 in 9:16, 1920x1080 in 16:9).

Sound: every game sound played while recording is logged with its time. When the
recording stops, the same samples are mixed into a soundtrack on the same clock as
the video frames and added to the file as AAC (the picture is not re-encoded).
"""

import array
import queue
import wave
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import pygame

FPS = 30  # default; start() can pick 30 or 60
from . import paths

OUT_DIR = paths.RECORDINGS


def _ffmpeg():
    for p in ("/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg"):
        if Path(p).exists():
            return p
    return shutil.which("ffmpeg")


class Recorder:
    def __init__(self, prefix="dusthunt", audio_rate=22050):
        self.prefix = prefix
        self.audio_rate = audio_rate      # mono, 16-bit samples
        self.audio_events: list[tuple[float, bytes]] = []
        self.audio_enabled = True         # False = video without soundtrack
        self.proc = None
        self.thread = None
        self.q: queue.Queue = queue.Queue(maxsize=120)
        self.fps = FPS
        self.started = 0.0
        self.frames = 0
        self.path: Path | None = None
        self.dropped = 0

    @property
    def active(self):
        return self.proc is not None

    def start(self, size, quality="1080p", fps=30):
        ff = _ffmpeg()
        if ff is None:
            raise RuntimeError("ffmpeg not found (brew install ffmpeg)")
        w, h = size
        self.fps = fps
        long_side, short_side = (1920, 1080) if quality == "1080p" else (1280, 720)
        out_w, out_h = (short_side, long_side) if h > w else (long_side, short_side)
        OUT_DIR.mkdir(exist_ok=True)
        self.path = OUT_DIR / f"{self.prefix}_{datetime.now():%Y-%m-%d_%H-%M-%S}.mp4"
        cmd = [ff, "-hide_banner", "-loglevel", "error", "-y",
               "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(self.fps), "-i", "-",
               "-vf", f"scale={out_w}:{out_h}:flags=lanczos",
               "-c:v", "h264_videotoolbox" if sys.platform == "darwin" else "libx264", "-b:v", "12M", "-pix_fmt", "yuv420p",
               "-movflags", "+faststart", str(self.path)]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        self.started = time.monotonic()
        self.frames = 0
        self.dropped = 0
        self.audio_events = []
        self.thread = threading.Thread(target=self._writer, daemon=True)
        self.thread.start()

    def _writer(self):
        while True:
            data = self.q.get()
            if data is None:
                break
            try:
                self.proc.stdin.write(data)
            except (BrokenPipeError, ValueError):
                break

    def add_audio(self, samples: bytes, volume: float = 1.0):
        """Log a sound (mono 16-bit at audio_rate) at the current time of the recording."""
        if self.active and self.audio_enabled:
            self.audio_events.append((time.monotonic() - self.started, samples, volume))

    def _mux_audio(self, path: Path, duration: float):
        """Mix the logged sounds into a WAV and add it to the video as AAC."""
        n = int(duration * self.audio_rate) + 1
        mix = array.array("i", bytes(4 * n))
        for t, samples, vol in self.audio_events:
            src = array.array("h", samples)
            start = int(t * self.audio_rate)
            for i in range(min(len(src), max(0, n - start))):
                mix[start + i] += int(src[i] * vol)
        pcm = array.array("h", (max(-32768, min(32767, v)) for v in mix))
        wav = path.with_suffix(".wav")
        with wave.open(str(wav), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(self.audio_rate)
            w.writeframes(pcm.tobytes())
        out = path.with_name(path.stem + "_a.mp4")
        r = subprocess.run([_ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-i", str(path), "-i", str(wav),
                            "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
                            "-shortest", "-movflags", "+faststart", str(out)], capture_output=True)
        wav.unlink(missing_ok=True)
        if r.returncode == 0 and out.exists():
            out.replace(path)
        else:
            out.unlink(missing_ok=True)

    def capture(self, surface):
        """Call once per drawn frame, before drawing anything that must not be recorded."""
        if not self.active:
            return
        due = int((time.monotonic() - self.started) * self.fps) + 1
        if due <= self.frames:
            return
        data = pygame.image.tobytes(surface, "RGB")
        # keep real-time pace: repeat the frame if the game drew slower than FPS
        for _ in range(min(due - self.frames, 4)):
            try:
                self.q.put_nowait(data)
            except queue.Full:
                self.dropped += 1
        self.frames = due

    def stop(self) -> Path | None:
        if not self.active:
            return None
        self.q.put(None)
        self.thread.join(timeout=10)
        try:
            self.proc.stdin.close()
        except Exception:
            pass
        self.proc.wait(timeout=30)
        path, self.proc = self.path, None
        try:
            if self.audio_enabled:
                self._mux_audio(path, self.frames / self.fps)
        except Exception as e:  # keep the silent video if the sound step fails
            print("Could not add sound to the recording:", e)
        return path

    @property
    def seconds(self):
        return time.monotonic() - self.started if self.active else 0.0


def draw_indicator(surface, rec: Recorder, pos=None):
    """Red REC dot and timer – drawn AFTER capture, so it is only seen on screen."""
    if not rec.active:
        return
    w, h = surface.get_size()
    x, y = pos or (w // 2 - 48, h - 82)  # above the OSD bottom row
    box = pygame.Surface((96, 26), pygame.SRCALPHA)
    box.fill((0, 0, 0, 150))
    surface.blit(box, (x, y))
    if int(time.monotonic() * 2) % 2 == 0:
        pygame.draw.circle(surface, (235, 40, 40), (x + 14, y + 13), 7)
    t = int(rec.seconds)
    f = pygame.font.Font(None, 24)
    surface.blit(f.render(f"REC {t // 60}:{t % 60:02d}", True, (255, 255, 255)), (x + 26, y + 5))
