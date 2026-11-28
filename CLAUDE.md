# PROJECT B.A.N.T.A.Y.: project rules

## Every change must reach the desktop app
The user runs the INSTALLED Electron app from the desktop/Start-menu icon "PROJECT B.A.N.T.A.Y."
(`%LOCALAPPDATA%\Programs\PROJECT BANTAY\PROJECT BANTAY.exe`). Electron (`desktop/`) starts the bundled Python server
(`bantay_server.py`, PyInstaller). The install is a snapshot: code changes do nothing until rebuilt and reinstalled.
After ANY change to `backend/`, `frontend/src/`, `bantay_server.py`, `desktop/` or dependencies:

1. `.venv\Scripts\python -m pytest tests`: all must pass.
2. Close the running app (it holds COM6 and port 8765; also stop any `bantay-server.exe`).
3. `powershell -ExecutionPolicy Bypass -File build_app.ps1` (frontend + server + installer, 10+ minutes).
4. Install it: `& "app\installer\<version>\PROJECT-BANTAY-Setup-<version>.exe" /S`.
   Each build keeps its own folder under `app\installer\<version>\`, so an older installer is never replaced.
5. Launch from the desktop icon and check `http://127.0.0.1:8765/api/status` shows the lidar scanning.
For a public release, bump `desktop/package.json` version and attach the installer to a GitHub Release
(it is too big for git).

Only then report the change as done.

## Data
- The packaged app's data (db, recordings, models, config, log) is in `%LOCALAPPDATA%\BANTAY LiDAR`. Rebuilds never touch it.
- `data\` in this folder is only used when running from source (`start.bat` / `run.py`).
- Never put synthetic/test scans into either data folder. Use `BANTAY_DATA=<scratch dir>` for experiments.

## Hardware facts (verified on the user's unit)
- YDLIDAR T-mini Plus, model code 151, firmware 1.1, CP2102 adapter on COM6, ~6 Hz.
- Mounting rotation: `angle_offset_deg = 90` makes the sensor's front point up on screen (user-confirmed fix).

- A Raspberry Pi Pico W (COM5, MicroPython 1.29) holds firmware from `firmware/pico_rangefinders/main.py`.
  The three range finders are **TF-Luna**. The pins were confirmed from the program on the Pico:
  - **Right: UART0, GP16/17** (pins 21/22).
  - **Left: UART1, GP8/9** (pins 11/12).
  - Rear: I2C0, GP4/5 (pins 6/7), address 0x10. Sensor ground: pin 23.
  All three answered in a live test on 2026-11-27. **The left/right labels were swapped on 2026-11-28** after
  the user's cover test (covering the right sensor dropped GP17; covering the left dropped GP9) - the code had
  them the other way round until then. `firmware SENSORS` and `backend/rangefinders.py SENSORS` must stay
  equal; a test asserts it, and `parse_line` rejects readings whose id and side disagree.
  Firmware v2.2 adds the indicator lamps and is the first version that reads USB input, for
  `$TEST,<channel>,<0|1>` only. **The Pico still ran v2.1 as of 2026-11-28**, and v2.1 sends the OLD side
  labels, so the 1.2 app rejects its left and right readings as an id/position mismatch and only the rear
  sensor works. Uploading `firmware/pico_rangefinders/main.py` again fixes that; check `rangefinders.firmware`
  reads 2.2. The original program is in
  firmware/pico_backup/. Do not change the wiring.
- Two **22 mm metal indicator lamps** (3-6 V) are soldered: left RED GP0 / YELLOW GP1 / GREEN GP2 (ground pin
  3), right RED GP3 / YELLOW GP6 / GREEN GP7 (ground pin 8). **All six channels were lit on 2026-11-28** by
  the user driving the pins directly from Thonny, individually and both lamps together, so all six are
  recorded TESTED and the outputs are enabled in the app (`ind_outputs_enabled`) and firmware v2.2
  (`OUTPUTS_ENABLED = True`). **The lamp current was never measured**, so `ind_electrical_verified` stays
  False and the app still reports the electrical check as PENDING. Do not claim the pins are within the
  RP2040's ~12 mA recommendation; that is unknown.
- Vehicle frame: x forward, y left, origin at the vehicle centre. Mounting values are configurable and
  UNCALIBRATED until measured.

## Honesty rules for the digital twin
- Twin-trained models use method `ml_synthetic` ("ML (digital twin)"). Their accuracy is on simulated objects only.
- Simulated scans never go into the live view, the real dataset or Data History.

## Version 1.2 facts
- The database has **zero** labelled objects (`samples` is empty) and no movement labels at all. Every model in
  the project, including the new `backend/motionnet.py` GRU, is trained on digital-twin data. Never quote one of
  their scores as a real-world figure.
- On the simulated movement task the non-ML baseline (finite-difference velocity + the naming rule) scored
  higher than the GRU, so `motion_model_enabled` is False by default and the model may only fill in a movement
  state the deterministic estimator reports as UNCERTAIN. It must never change a measured level.
- Closing speed (`backend/motion.py`) is a RADIAL range rate from one beam, not a velocity. It returns None
  with a reason whenever the window is short, stale, gapped, noisy or the target changed.
- Risk (`alerting.risk_for`) is separate from the measured level: it may be higher or UNKNOWN, never lower.
