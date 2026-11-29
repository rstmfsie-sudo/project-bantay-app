# Troubleshooting

## The Pico W is not detected

- Close **Thonny**. It holds the serial port and the app cannot open it at the same time.
- Check the USB cable carries data, not just power.
- Hardware shows the detected ports. If the list is empty, Windows is not seeing the device at all: try
  another cable and another port.
- `Cannot open COM5: FileNotFoundError` means the port vanished — usually unplugged, sometimes a driver.

## Left and right sensors show OFFLINE, rear works

**This is the wrong firmware**, not three broken sensors.

The app refuses any reading whose sensor id and side disagree. A firmware older than the last side correction
sends the old labels, so the left and right readings are rejected while the rear passes. The Hardware page
says **WRONG FIRMWARE: sensor 1 says R but should say L…**

Re-upload the firmware. See [Firmware installation](firmware-installation.md).

## Bad lines keep climbing

Same cause as above in almost every case. A steady count is normal. A *rising* count with working sensors
means lines are being rejected, and the Hardware message names the reason.

## A sensor reads NODATA or BADFRAMES

- **NODATA**: no bytes at all. Check that sensor's wiring and power.
- **BADFRAMES**: bytes arrive but no frame validates. Wrong baud rate or the sensor is not in the expected
  mode. For the rear sensor, check that its pin 5 is grounded to select I2C.
- **WEAK**: the sensor is reporting, but the return is too weak to trust — a dark, angled or distant target.

## A sensor reads but the distance looks wrong

1. Check it against a tape measure. If it is consistently off, that is a calibration offset, and only
   [calibration](calibration-guide.md) fixes it.
2. Remember the sensor's specified range starts at **0.2 m**. Closer than that is out of spec.
3. Two decimals is resolution, not accuracy: the spec is **±6 cm** from 0.2 to 3 m.

## The LiDAR and the range finders disagree about everything

Check `angle_offset_deg` first. If the mounting rotation is wrong, every scan point lands on the wrong side
of the vehicle and a range finder beam compared against it hits nothing. It is 90 on this unit.

Then use **Hardware → Sensor diagnostics**, which shows both numbers per side, their timestamps and the time
gap between them. Readings more than 120 ms apart are not compared at all, and the page says so.

Finally: the mounting geometry is uncalibrated until you measure it, and fusion can only be as good as those
numbers.

## The numbers on the LCD jump around

They should not any more: the Pico shows the median of the last 5 valid frames. If they still jump, the
sensor is seeing different things frame to frame — check for something moving in the beam, a target at a
grazing angle, or a reflective surface.

## The LCD is blank

- Is the backlight on? GP15 HIGH is on. A dark panel with the app otherwise healthy points at the backlight
  pin or the 3.3 V supply.
- Check **Hardware → 2.4" LCD**: it reports what the firmware says about its own panel, including the frames
  drawn and any errors. After five consecutive draw errors the firmware gives up on the display and drops the
  backlight — the error is shown there.
- Check the firmware is 3.0. Earlier versions have no display code at all.
- A display fault never stops the sensors, so working sensors with a blank screen is the expected failure
  shape.

## The LCD flickers or the pages jump

Pages rotate every 6 seconds by design. A WARNING or worse pins the PROXIMITY page deliberately. To hold one
page, pick it under Hardware → 2.4" LCD.

## A lamp does not light

- Check the outputs are enabled in Settings and in the firmware.
- Use **Hardware → Indicator lamps** to drive that one channel for five seconds.
- Check the ground pin for that lamp: left is physical pin 3, right is pin 8.
- Record the result with *It lit* or *Fault* — only you can decide that.

## A lamp shows the wrong side

Two different causes, and they have different fixes:

1. **The labels are swapped.** Cover the sensor physically on the right and see which channel moves. If it is
   `L`, correct the labels in the firmware **and** the app, and re-upload.
2. **The rear sensor is raising a side lamp.** This was the 1.2 behaviour and is off by default now. If
   `ind_rear_mode` is `both` or `alternate`, a close rear object will light both lamps.

## No sound

- Check sound is enabled and the volume is above zero in Settings.
- A browser blocks audio until you interact with the page: click anywhere, then use the test button.
- The Live page says *why* it is quiet. See [Traffic Mode](traffic-mode-guide.md): the reason is shown in
  words, and a cooldown or a Traffic Mode hold is not a fault.
- There is no buzzer on the Pico. All sound comes from the computer.

## Readings feel delayed

Check **Hardware → Sensor diagnostics** for each sensor's age and freshness, and the queue and processing
time in the status bar. `/api/benchmark` times the measurement, alert, lamp and model paths on your machine,
which is how to tell a slow computer from a slow sensor.

## The WebSocket keeps disconnecting

The status bar shows *Reconnecting…* and the app reconnects by itself. If it never connects:

- Your session may have expired — reload and sign in.
- Closing code 4401 means no session; 4403 means the bootstrap password still has to be changed.

## A phone cannot reach it

- Is `web_lan_enabled` on, and was the app **restarted** afterwards?
- Is the phone on the same network?
- Use the address shown on the sign-in screen or the Hardware tab, not `localhost`.
- Windows Firewall may be blocking it. That is your decision to change, not the app's.

## I cannot sign in

- Attempts are rate limited: wait for the window to pass, which it does on its own.
- The first password is in `first-password.txt` in the data directory, unless you set
  `BANTAY_INITIAL_ADMIN_PASSWORD`.
- **There is no password reset.** If the password is lost, the account row in `bantay.db` has to be removed
  so the app creates a fresh one on next start.

## A calibration says OUTDATED

The mounting values changed after the correction was stored. The app fingerprints the geometry when it saves
a correction and refuses to trust it silently. Re-run the calibration.

## A model is unavailable

The app works without any model: that is deliberate. Check PyTorch is installed for the neural models — the
packaged build bundles it. A model that is incompatible or has been altered is refused rather than loaded,
and the Machine Learning page says which.

## Everything looks fine but nothing is detected

- Is the source set to **serial** rather than simulation or replay?
- Has the background model finished learning? It needs a few seconds of a static scene, and it absorbs
  anything that stays still — a parked car becomes background on purpose.
- Is the object inside the LiDAR's single scan plane? It is a 2-D sensor at the height you mounted it.
