# Driving with an RC transmitter (drone Mode 2)

Any EdgeTX/OpenTX radio that can act as a USB joystick works – tested with a **Radiomaster TX16S MK3**.

## 1. Connect

1. Connect the radio to the computer with a USB cable.
2. On the radio, choose **USB Joystick (HID)**.
3. In the model you use, put the switches you want on channels – for example
   SA → CH5 (ARM), SB → CH6 (TURBO), SC → CH7 (SUCTION, 3‑position), SD → CH8 (RECORD).
   The joystick mode only sends channels, not the switches themselves.

## 2. Teach Dust Hunt your layout

```bash
dusthunt-rc-setup
```

Move each stick/switch when asked (Enter skips a step). The result is saved in
`~/.dusthunt/rc_mapping.json` and a live view shows what the programs will see.
Without this step the default layout is AETR on CH1–4 and switches on CH5–8.

## 3. Controls

| Control | Action |
| --- | --- |
| Right stick up/down (pitch) | drive forward/back |
| Right stick left/right (roll) or left stick left/right (yaw) | turn |
| Left stick up/down (throttle) | speed limit: bottom = crawl, top = full speed |
| ARM switch | start/stop remote control (and suction). In Dust Hunt: arm starts the selected mode, disarm returns to the menu |
| TURBO switch | turbo (shown as ACRO in the OSD) |
| SUCTION switch | Off / middle level / strongest level of your model |
| RECORD switch | start/stop recording (Dust Hunt) |

In the Dust Hunt menu the right stick moves up/down; in Settings left/right changes values.

## Safety: arming like Betaflight

- Dust Hunt never arms if the ARM switch is already on when the program starts – switch it off and on again.
- The throttle must be at the bottom to arm.
- The OSD shows why arming is blocked: `ARMING DISABLED: ARM SWITCH` or `THROTTLE`.
- Disarming stops the robot immediately.

Stick expo (rates) and speeds are set in **Settings → Driving**.
