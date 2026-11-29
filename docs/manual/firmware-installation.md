# Firmware installation

The Pico W runs MicroPython and one file: `firmware/pico_rangefinders/main.py`.

## Why the version matters

The app and the firmware both hold the table that says which sensor is on which side, and the app **refuses
any reading whose sensor id and side disagree**. If the firmware is older than the last side correction, the
left and right sensors go dead in the app while the rear keeps working — and the lamps and the LCD, which the
Pico drives from its own table, keep showing the old sides.

This has cost two bench sessions. The app now names it: the Hardware page says **WRONG FIRMWARE: sensor 1
says R but should say L… Re-upload firmware/pico_rangefinders/main.py**. If you see that, this page is the fix.

## Uploading

1. **Close the BANTAY app.** It holds the Pico's serial port.
2. Open **Thonny**.
3. Open `firmware/pico_rangefinders/main.py` from this project folder.
4. **File → Save as → Raspberry Pi Pico**, filename `main.py`.
5. Reset the Pico, or unplug and replug it.
6. Close Thonny, reopen the app, and check Hardware reports **firmware 3.0**.

### Two ways to get this wrong

- **Do not open the Pico's `main.py` and save it locally.** That is the opposite direction and it overwrites
  your source file with whatever the device had. It has happened.
- **Do not upload `Raspberry Pi Pico W.py`.** Thonny leaves that file in the folder as a copy of whatever was
  open at the time. It is a snapshot of an older version. Upload `main.py`.

## Checking it worked

On the Hardware page:

- Firmware reads **3.0**.
- All three sensors show a distance.
- **Bad lines stop climbing.** A steady count is normal; a rising one means lines are being rejected.

On the LCD: the opening message *PROJECT BANTAY / Never Ride Blind* appears for a couple of seconds, then the
pages begin rotating.

## What firmware 3.0 does

- Reads the three TF-Luna sensors and streams checksummed readings to the PC at about 20 Hz.
- Computes its **own** warning levels, so the lamps and LEDs keep working with the PC unplugged.
- Drives the two indicator lamps and the four LCD pages.
- Shows and judges the **median of the last 5 valid frames** per sensor, so one corrupt frame cannot move a
  lamp or the number on screen. The raw reading is still what goes to the PC, because a calibration has to be
  built from raw data.
- Accepts four commands from the app, three of which are display-only: a lamp self-test, a page selection,
  display context, and the radar sectors. None can change a lamp, an LED or a level.

## Going back

`firmware/pico_backup/` keeps the previous versions with their version numbers in the filenames. Upload one
of those the same way if you need to.
