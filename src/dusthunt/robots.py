"""Find the right Roborock on the account and find out what this model can do.

Shared by all Dust Hunt tools, so they work on
other Roborock models (with or without camera) and on accounts with several robots.

  --robot "Name"   pick a robot by (part of) its name or its device id
"""

import sys
from dataclasses import dataclass, field

# suction modes that are not plain "how hard to suck" levels
_SPECIAL_SUCTION = ("off", "gentle", "custom", "smart", "mop", "auto")


def wanted_robot():
    return sys.argv[sys.argv.index("--robot") + 1] if "--robot" in sys.argv else None


def pick_device(devices, wanted=None):
    """V1 robots only; by name/id if given, otherwise the first one (and say so if there are more)."""
    v1 = [d for d in devices if d.v1_properties is not None]
    if not v1:
        others = [d.name for d in devices]
        raise SystemExit("No supported Roborock found on the account"
                         + (f" (found {', '.join(others)}, which use a newer protocol)" if others else "") + ".")
    if wanted:
        w = wanted.lower()
        match = [d for d in v1 if w == d.duid.lower() or w in d.name.lower()]
        if not match:
            raise SystemExit(f"No robot called '{wanted}'. Robots: {', '.join(d.name for d in v1)}")
        return match[0]
    if len(v1) > 1:
        print(f"Several robots on the account: {', '.join(d.name for d in v1)}. "
              f"Using '{v1[0].name}' – choose another with --robot \"Name\".")
    return v1[0]


async def connect(wanted=None):
    """Connect with the saved login (~/.roborock). Returns (manager, device)."""
    from roborock.cli import RoborockContext

    context = RoborockContext()
    manager = await context.get_device_manager()
    await manager.ensure_device_manager()
    device = pick_device(list(manager._devices.values()), wanted if wanted is not None else wanted_robot())
    return manager, device


@dataclass
class Capabilities:
    model: str = "unknown"            # e.g. roborock.vacuum.a10
    model_name: str = "Roborock"      # e.g. S6 MaxV
    remote: bool = True               # remote control (manual driving)
    camera: bool = False              # live video
    suction: list = field(default_factory=list)   # [(code or None, "Name"), ...], first is Off

    def describe(self):
        bits = [self.model_name, "remote control" if self.remote else "NO remote control",
                "camera" if self.camera else "no camera",
                "suction " + "/".join(n for _, n in self.suction)]
        return " · ".join(bits)


async def probe(device) -> Capabilities:
    """Ask the robot what it supports. Never raises – falls back to safe defaults."""
    caps = Capabilities()
    try:
        caps.model = device.product.model
        caps.model_name = device.product.name or caps.model
    except Exception:
        pass
    props = device.v1_properties
    try:
        await props.start()
    except Exception:
        pass
    feats = getattr(props, "device_features", None)
    if feats is not None:
        caps.remote = bool(getattr(feats, "is_remote_supported", True))
        caps.camera = bool(getattr(feats, "is_video_monitor_supported", False))
    caps.camera = caps.camera and getattr(props, "camera", None) is not None
    levels = []
    try:
        await props.status.refresh()
        for opt in sorted(props.status.fan_speed_options, key=lambda o: o.code):
            name = str(opt.value)
            if any(s in name.lower() for s in _SPECIAL_SUCTION):
                continue
            levels.append((opt.code, name.replace("_", " ").title().replace("Plus", "+")))
    except Exception:
        pass
    if not levels:  # classic Roborock levels
        levels = [(101, "Quiet"), (102, "Balanced"), (103, "Turbo"), (104, "Max")]
    caps.suction = [(None, "Off")] + levels
    return caps


def model_slug(caps: Capabilities | None):
    return caps.model.replace("roborock.vacuum.", "").replace(".", "_") if caps else None
