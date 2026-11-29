# Getting started

## 1. Plug in the hardware

Two USB cables: the **YDLIDAR T-mini Plus** and the **Raspberry Pi Pico W**. The app finds both by their USB
identity, so it does not matter which port you use.

Close Thonny if it is open. It holds the Pico's serial port and the app will not be able to.

## 2. Open the app

Launch **PROJECT B.A.N.T.A.Y.** from the desktop or Start menu.

## 3. Sign in

The first time, the app asks you to sign in and then immediately to change the password. That is intended:
until you have replaced the starting password, every page except the password change is closed.

- If `BANTAY_INITIAL_ADMIN_PASSWORD` was set before first launch, that is the password.
- Otherwise the app generated one and wrote it to **`first-password.txt`** in
  `%LOCALAPPDATA%\BANTAY LiDAR\`. It deletes that file once you change the password.

The username is `admin`.

## 4. Check the hardware is talking

Go to **Hardware**. You want:

- **YDLIDAR**: *scanning*, with a frequency around 6 Hz.
- **Pico W**: *Receiving · firmware 3.0*, and all three TF-Luna sensors showing a distance.

If the Pico line says **WRONG FIRMWARE**, the firmware on the device is older than the app expects. See
[Firmware installation](firmware-installation.md). If left and right are both OFFLINE while the rear works,
that is the same problem.

## 5. Look at the live view

**Overview** and **Live Scan** show what the LiDAR sees. **Vehicle** shows the four sides with their
distances, closing speeds and risk.

A side showing **no data** is not a clear road. It means nothing measured that side.

## 6. Before you trust a single number

Two things are worth doing before the readings mean anything:

1. **Measure the mounting geometry** and enter it under Settings → Vehicle geometry, then tick
   *I measured these on the real vehicle*. Until then every position is computed from defaults.
2. **Calibrate the range finders** against a tape measure. See [Calibration](calibration-guide.md). The
   store ships with zero calibration runs, so every distance is raw.

## What to read next

[System overview](system-overview.md) explains which part decides a warning, and
[Known limitations](known-limitations.md) says plainly what this cannot do.
