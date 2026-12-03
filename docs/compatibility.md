# Model compatibility

Dust Hunt asks the robot what it supports when it connects and prints a line such as

```
My Robot: S6 MaxV · remote control · camera · suction Off/Quiet/Balanced/Turbo/Max
```

| Feature | Needs |
| --- | --- |
| FPV driving, Dust Hunt | Remote control (manual driving) – `is_remote_supported` |
| Live video, AR, OSD on video | Video monitoring – `is_video_monitor_supported`, and the code set in the Roborock app |
| Suction while driving | Starts a cleaning run and takes it over (only verified on S6 MaxV) |
| 3D map, live map | Any model with a map using the V1 protocol |

Models using newer protocols (some Q‑series, e.g. Q7/Q10) are not supported. Models added to
Mi Home instead of the Roborock app are not supported.

## Reported models

| Model | Driving | Camera | Suction while driving | AR | Reported by |
| --- | --- | --- | --- | --- | --- |
| Roborock S6 MaxV (`roborock.vacuum.a10`) | ✅ | ✅ 640×480, ~7 fps | ✅ | ✅ | @askebreeze |

Tried another model? Please open a **Model report** issue so this table can grow.
