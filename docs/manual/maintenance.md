# Maintenance

## Each time you use it

- Glance at **Hardware**: both devices connected, firmware 3.0, three sensors reading, bad lines not
  climbing.
- Glance at the lamps and the LCD. They are driven by the Pico, so they are also the fastest check that it is
  alive.

## Occasionally

- **Wipe the sensor windows.** The LiDAR's window and the three TF-Luna faces. Dust and fingerprints cost
  range and amplitude more than you would expect. A soft dry cloth.
- **Check the mounts.** A sensor that has shifted invalidates its geometry calibration. If anything moved,
  re-measure and re-calibrate; the app will mark a correction OUTDATED if the mounting values change.
- **Check the cables and connectors**, particularly at the Pico and anything that flexes while riding.
- **Re-validate a calibration.** Put a target at a known distance and compare. This is a one-minute check
  that catches drift.
- **Back up** the data folder with the app closed, especially after labelling or calibrating.

## After any change

| Changed | Do |
|---|---|
| Moved a sensor | re-measure the geometry, re-calibrate that sensor |
| Moved the LiDAR | re-check `angle_offset_deg`, re-measure the mount |
| Re-flashed the Pico | check Hardware reports firmware 3.0 and all three sensors read |
| Upgraded the app | check the hardware page; your data is untouched |
| Changed the vehicle | re-measure the vehicle size; clearances are computed from it |

## Still outstanding on this unit

These are not maintenance tasks so much as measurements that have never been taken, and each one blocks an
honest claim:

- **The lamp current**, against the RP2040's ~12 mA per-pin recommendation. Until it is measured the app
  reports the electrical check as PENDING.
- **The LCD panel's current, and the 3.3 V headroom** with all three sensors and both lamps drawing.
- **Any reading against a reference distance.** The calibration store holds zero runs, so every distance is
  raw.
- **Real object labels.** Zero so far, which is why no model has a real-world score.

## Keeping the firmware and the app in step

The sensor side table lives in both `firmware/pico_rangefinders/main.py` and `backend/rangefinders.py`, and
they **must** match: a test asserts it, and the app rejects readings whose id and side disagree. If you change
a side label, change both and re-upload.

`firmware/pico_backup/` keeps older firmware with versions in the filenames. Keep it.

## The log

`bantay.log` in the data folder, rotated. It records what the app did, not your data. It is the first place
to look after an unexplained failure.
