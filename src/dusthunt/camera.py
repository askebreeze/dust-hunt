"""Live video from the Roborock camera over WebRTC (aiortc).

The video-monitoring code (PIN or pattern from the Roborock app) is asked for in a dialog the
first time and then stored in the macOS keychain (service "roborock-kamera", one entry per robot).

Test the camera:  dusthunt-camera-test   (prints statistics only, shows no images)
"""

import asyncio
import logging
import subprocess
import sys
import time
import uuid

from aiortc import RTCConfiguration, RTCIceServer, RTCPeerConnection, RTCSessionDescription
from aiortc.sdp import candidate_from_sdp

from roborock.data.camera import CameraQuality
from roborock.protocols.camera_signaling import parse_ice_candidate

_LOGGER = logging.getLogger("dusthunt.camera")
KEYCHAIN_SERVICE = "roborock-kamera"

PIN_DIALOG = (
    'text returned of (display dialog "Enter the video monitoring code from the Roborock app.'
    '\\n\\nIf it is a pattern: type the dots in the order you draw them, as digits 1–9 '
    '(row by row, top left = 1, bottom right = 9)." '
    'default answer "" with hidden answer with title "Roborock camera" '
    'buttons {"Cancel", "OK"} default button "OK" cancel button "Cancel" giving up after 600)'
)


def pin_from_keychain(robot_id: str | None = None) -> str | None:
    if sys.platform != "darwin":
        return None
    """Code for this robot (keychain account = device id); falls back to the code saved before
    per-robot codes existed (account "roborock")."""
    for account in ([robot_id] if robot_id else []) + ["roborock"]:
        r = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", account, "-w"],
                           capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    return None


def ask_pin() -> str:
    if sys.platform != "darwin":
        import getpass

        pin = getpass.getpass("Video monitoring code from the Roborock app (digits): ").strip()
        if not pin:
            raise SystemExit("No code entered.")
        return pin
    r = subprocess.run(["osascript", "-e", PIN_DIALOG], capture_output=True, text=True)
    pin = r.stdout.strip()
    if r.returncode != 0 or not pin:
        raise SystemExit("No code entered.")
    return pin


def save_pin(pin: str, robot_id: str | None = None) -> None:
    if sys.platform != "darwin":
        return
    subprocess.run(
        ["security", "add-generic-password", "-U", "-s", KEYCHAIN_SERVICE, "-a", robot_id or "roborock", "-w", pin],
        capture_output=True,
    )


def forget_pin(robot_id: str | None = None) -> None:
    if sys.platform != "darwin":
        return
    subprocess.run(["security", "delete-generic-password", "-s", KEYCHAIN_SERVICE, "-a", robot_id or "roborock"],
                   capture_output=True)


class RobotCamera:
    """Starts and receives the robot video stream. The latest frame is in ``latest``."""

    def __init__(self, device, quality: CameraQuality = CameraQuality.HD, audio: bool = False):
        self.device = device
        self.quality = quality
        self.audio = audio
        self.cam = None
        self.pc: RTCPeerConnection | None = None
        self.latest: tuple[bytes, tuple[int, int]] | None = None  # (RGB bytes, (width, height))
        self.frames = 0
        self.status = "Camera is off"
        self._started = False
        self._tasks: list[asyncio.Task] = []

    async def start(self) -> None:
        await self.device.v1_properties.start()
        self.cam = self.device.v1_properties.camera
        if self.cam is None:
            raise RuntimeError("This vacuum does not support live video.")

        rid = getattr(self.device, "duid", None)
        pin = pin_from_keychain(rid)
        from_keychain = pin is not None
        if pin is None:
            pin = ask_pin()
        # S6 MaxV does not answer check_homesec_password, so the code is tried directly at start.
        self.status = "Starting camera..."
        try:
            await self.cam.start_preview(uuid.uuid4().hex, pin, self.quality)
        except Exception as e:
            if from_keychain:
                forget_pin(rid)  # saved code did not work; ask again next time
            raise RuntimeError(f"Camera did not start ({e}). No automatic retry.") from e
        self._started = True
        save_pin(pin, rid)  # (re)save under this robot's own id

        turn = await self.cam.get_turn_server()
        self.pc = RTCPeerConnection(
            RTCConfiguration(iceServers=[RTCIceServer(urls=turn.urls, username=turn.username, credential=turn.credential)])
        )
        self.pc.addTransceiver("video", direction="recvonly")
        if self.audio:
            self.pc.addTransceiver("audio", direction="recvonly")

        @self.pc.on("track")
        def on_track(track):
            if track.kind == "video":
                self._tasks.append(asyncio.ensure_future(self._read_video(track)))

        @self.pc.on("connectionstatechange")
        async def on_state():
            _LOGGER.info("WebRTC: %s", self.pc.connectionState)
            if self.pc.connectionState in ("failed", "closed"):
                self.status = f"Videoanslutningen: {self.pc.connectionState}"

        offer = await self.pc.createOffer()
        await self.pc.setLocalDescription(offer)  # aiortc gathers ICE candidates here
        self.status = "Requesting video..."
        await self.cam.send_sdp_offer(self.pc.localDescription.sdp)

        answer = None
        deadline = time.monotonic() + 20
        while answer is None and time.monotonic() < deadline:
            answer = await self.cam.get_sdp_answer()
            if answer is None:
                await asyncio.sleep(0.5)
        if answer is None:
            raise RuntimeError("The vacuum did not answer the video request.")
        await self.pc.setRemoteDescription(RTCSessionDescription(sdp=answer.sdp, type=answer.type))

        # Send our candidates separately too (the robot expects trickle ICE like the app)
        mid, index = None, -1
        for line in self.pc.localDescription.sdp.splitlines():
            if line.startswith("m="):
                index += 1
                mid = None
            elif line.startswith("a=mid:"):
                mid = line[6:].strip()
            elif line.startswith("a=candidate:"):
                try:
                    await self.cam.send_ice_candidate(parse_ice_candidate(line, sdp_mid=mid, sdp_mline_index=index))
                except Exception as e:
                    _LOGGER.debug("Could not send candidate: %s", e)

        self.status = "Connecting video..."
        self._tasks.append(asyncio.ensure_future(self._poll_remote_ice()))

    async def _poll_remote_ice(self) -> None:
        seen: set[str] = set()
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and self.frames == 0 and self.pc is not None:
            try:
                for c in await self.cam.get_ice_candidates():
                    key = c.to_sdp()
                    if key in seen:
                        continue
                    seen.add(key)
                    cand = candidate_from_sdp(key)
                    cand.sdpMid = c.sdp_mid if c.sdp_mid is not None else "0"
                    cand.sdpMLineIndex = c.sdp_mline_index if c.sdp_mline_index is not None else 0
                    await self.pc.addIceCandidate(cand)
            except Exception as e:
                _LOGGER.debug("ICE polling: %s", e)
            await asyncio.sleep(0.7)

    async def _read_video(self, track) -> None:
        while True:
            try:
                frame = await track.recv()
            except Exception:
                self.status = "Video lost"
                return
            img = frame.to_image()  # PIL-bild i RGB
            self.latest = (img.tobytes(), img.size)
            self.frames += 1
            if self.frames == 1:
                self.status = "Camera on"

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        if self.pc is not None:
            await self.pc.close()
            self.pc = None
        if self._started and self.cam is not None:
            try:
                await self.cam.stop_preview()
            except Exception:
                pass
            self._started = False
        self.status = "Camera is off"


async def _test() -> None:
    """Starts the camera, waits for frames for 15 seconds and prints statistics."""
    import sys

    from roborock.cli import RoborockContext

    logging.basicConfig(level=logging.INFO if "-v" in sys.argv else logging.WARNING)
    context = RoborockContext()
    manager = await context.get_device_manager()
    await manager.ensure_device_manager()
    from . import robots

    device = robots.pick_device(list(manager._devices.values()), robots.wanted_robot())
    camera = RobotCamera(device, audio="--ljud" in sys.argv)
    try:
        await camera.start()
        t0 = time.monotonic()
        while time.monotonic() - t0 < 15:
            await asyncio.sleep(1)
            print(f"{time.monotonic() - t0:4.0f}s  {camera.status}  frames: {camera.frames}", flush=True)
        if camera.latest:
            data, (w, h) = camera.latest
            mean = sum(data[::997]) / len(data[::997])
            print(f"Video works: {w}x{h}, {camera.frames / 15:.1f} fps, mean brightness {mean:.0f}/255")
        else:
            print("No frames received.")
    finally:
        await camera.stop()
        await manager.close()


def run() -> None:
    """dusthunt-camera-test"""
    asyncio.run(_test())


if __name__ == "__main__":
    run()
