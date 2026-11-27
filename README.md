# PROJECT B.A.N.T.A.Y.

A local, offline 360° roadside monitoring and object classification workstation for the
**YDLIDAR T-mini Plus** (2D single-plane lidar), built for the Project B.A.N.T.A.Y. research prototype.

## Install on a Windows laptop

1. Download `PROJECT-BANTAY-Setup-<version>.exe` from the [Releases](https://github.com/rstmfsie-sudo/project-bantay-app/releases) page.
2. Run it. It installs for the current user (no admin rights). The installer is not code-signed, so Windows
   SmartScreen may warn: choose **More info → Run anyway**.
3. Double-click **PROJECT B.A.N.T.A.Y.** on the desktop or in the Start menu.

The app opens in its own frameless window. Closing the window stops the lidar motor and exits.
Plug the YDLIDAR in before or after starting; it is found automatically (Windows installs the CP2102 driver).

- Your data (database, recordings, models, settings, log): `%LOCALAPPDATA%\BANTAY LiDAR` (kept on uninstall/upgrade)
- Build the installer: `powershell -ExecutionPolicy Bypass -File build_app.ps1` →
  `app\installer\<version>\PROJECT-BANTAY-Setup-<version>.exe`. The version comes from `desktop/package.json`, and
  each build keeps its own folder, so building a new version never replaces an earlier installer.
  It is an Electron shell (`desktop/`) around the Python server (`bantay_server.py`, PyInstaller).

## Run from source (developer / browser mode)

```powershell
start.bat                      # or: .venv\Scripts\python run.py
```
The app opens at http://127.0.0.1:8765. It binds to localhost only and needs no internet.
Options: `--port 9000`, `--no-browser`.

First-time setup (needs internet once):
```powershell
py -3.12 -m venv .venv                     # or the full path to python 3.12
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m pip install torch --index-url https://download.pytorch.org/whl/cpu   # optional: neural network
cd frontend; npm install; npm run build
```
Tests: `.venv\Scripts\python -m pytest tests`

## Using it at the roadside

1. Plug in the T-mini Plus USB adapter. **Hardware** shows the port, model, health and frequency.
2. With the road clear, press **Learn background** in Hardware. Static walls and poles are then ignored.
3. Turn on **Record raw scans** to keep every original revolution for later analysis or replay.
4. In **Live Scan**, click an object you can identify and label it. This builds the dataset.
5. **Label from recordings** (easier than labeling live): in Live Scan, set *Source → Recording*, pause,
   click an object and label it. The transport bar shows the recorded clock, which you can match to a phone video filmed at the same time.
   Replays never add rows to Data History.
6. When each category has enough objects, open **Machine Learning** and train:
   - **Random Forest**: 12 measurements per object; needs 3+ objects per category. Start here.
   - **Neural network** (PointNet-style, PyTorch): learns from the raw points too; needs 10+ objects per category,
     and realistically hundreds before it beats the forest.
   Both are scored with cross-validation **grouped by object**: the test set never contains frames of an object seen in training.

## Three TF-Luna range finders (Raspberry Pi Pico W)

Flash `firmware/pico_rangefinders/main.py` to the Pico as `main.py` with Thonny (close the app first).
Wiring, read back from the program that was on the Pico on 2026-11-27 and confirmed by a live test in which all
three sensors answered:

| Sensor | Interface | Pins |
|---|---|---|
| Left | UART0 | GP16 TX → TF-Luna RX, TF-Luna TX → GP17 RX |
| Right | UART1 | GP8 TX → TF-Luna RX, TF-Luna TX → GP9 RX |
| Rear | I2C0, address 0x10 | GP4 SDA, GP5 SCL |

Each sensor has its own peripheral, so there is no pin or address conflict. The firmware also drives warning
LEDs (GP18/19/20) and a quiet buzzer (GP15) from its own distances, and the app never writes to the Pico.

All three sensors reach the app over the Pico's **single** USB serial link; they have no USB connections of
their own. The app finds the Pico by USB VID, shows each sensor's own status and freshness, and draws the three
beams on the live scan. Firmware v2 was uploaded on 2026-11-27 but **its live output has not been observed yet**.

A **TFT SPI 240 × 320 display** is a planned component only: not connected, not detected, no driver. See
`docs/HARDWARE.md`.

## Digital twin

**Digital Twin** simulates the T-mini Plus on a pretend road with 3D models of cars, motorcycles, bicycles
and pedestrians, sliced at your mounting height. Training there gives a starter model, labelled
"ML (digital twin)". Its score is on simulated objects only. Once real labels exist it is also scored on them.

## Architecture

```
serial thread (ydlidar.py) ─► bounded queue ─► processing thread ─► latest frame ─► WebSocket ─► React canvas
  parse/verify packets          (drops oldest,     filter → background → DBSCAN       (25 Hz max)
  assemble revolutions           never blocks)     → features → classify → Kalman
                                                    tracking → SQLite log
```

| Path | Role |
|---|---|
| `backend/ydlidar.py` | T-mini Plus protocol (verified against the manual), driver thread, auto-reconnect |
| `backend/processing.py` | validation, flag filtering, polar→Cartesian, background model, DBSCAN, features |
| `backend/classify.py` | rule-based classifier, Random Forest training and inference |
| `backend/pointnet.py` | optional PointNet-style neural classifier (PyTorch, CPU) |
| `backend/tracking.py` | Kalman tracking, TTC and risk levels (proposal thresholds) |
| `backend/vehicle.py` | vehicle/plot frames, clearance from the body, per-side nearest obstacle (measurement) |
| `backend/alerting.py` | the four alert levels, hysteresis, temporal filtering, Traffic Mode, audio scheduling |
| `backend/calibration.py` | statistics, correction models and calibration status for the TF-Lunas |
| `backend/optimize.py` | measured CPU/memory and the visualization budget of each optimization profile |
| `backend/db.py` | SQLite: detections and labeled samples |
| `backend/engine.py`, `app.py` | pipeline glue, recording/replay, REST and WebSocket API |
| `frontend/` | React + TypeScript UI (Canvas 2D, no CSS or chart frameworks) |
| `data/` | config, database, recordings, models, logs (created at runtime) |

## Honesty rules built into the software

- **No simulated data in the app.** With no sensor connected the UI shows an empty grid and says so.
  Replay plays only real recordings and is labelled REPLAY.
- **Separate classification methods.** Every detection records `detection`, `rule_based`,
  `ml_experimental` or `ml_validated`, plus its model version.
- **No confidence from the rules.** ML confidence is the model's uncalibrated class probability. Below the threshold the result is *unknown*.
- **Measured accuracy only.** It is reported only after training, as stratified k-fold cross-validation on your own samples.
  "Validated" is set only by the researcher, after independent field testing.
- **Speed shown as an estimate.** It appears only after enough consecutive scans and is labelled "est.".
- **2D shown as 2D.** The Perspective toggle is decorative and labelled as such.

## Known limitations

- A single horizontal plane sees one cross-section. **Motorcycle and bicycle are not separable by the rules**
  (both are reported *unknown*, "two-wheeler candidate"), and an ML model will likely confuse them too.
- Objects hidden behind others are not seen, and a cluster's centroid shifts as its visible side changes. This biases speed and heading.
- The rule thresholds in `backend/classify.py` are heuristics and must be calibrated on site.
- Physical hardware testing has **not** been done. See the bench checklist in `docs/HARDWARE.md`.
- **Traffic Mode is manual.** There is no GPS, wheel encoder, IMU or any other source of vehicle speed, so the
  app cannot tell that the vehicle is stationary and never claims to. Traffic Mode changes only whether a repeat
  warning sound is played; it never changes a measurement or a level, and never holds back CRITICAL.
- The alert thresholds and the time-to-collision figures are configurable research values, not certified
  vehicle-safety limits.
- CPU and memory figures need `psutil`. Without it they are shown as "not measured" rather than estimated.
- The TFT SPI display is not implemented.

## Alerts, modes and calibration

- **Four levels:** SAFE / WARNING / DANGER / CRITICAL, from the clearance between an obstacle and the vehicle
  body, measured by the TF-Lunas and the LiDAR. Thresholds are per-level and optionally per side. A rise needs
  a short confirmation (except to CRITICAL, which is immediate), and a drop needs hysteresis plus a release
  delay, so the level does not flicker at a threshold.
- **Audible warning:** one pattern per level, scheduled in the backend at the level's own repeat interval, so a
  beep never plays per sensor packet. Volume, beep length and intervals are configurable, with a test button in
  Settings. Muting silences the sound only; detection and the visual warnings are unaffected.
- **Traffic Mode:** holds back repeats of stable WARNING/DANGER sounds, and escalates at once on rapid closing,
  a new obstacle or a threshold crossing. CRITICAL is never held.
- **Optimization Mode** (Auto / Performance / Balanced / High quality): changes only the visualization budget
  (frame rate, displayed background points, trail length, decorative effects) and how often optional analytics
  refresh. Acquisition, detection, tracking and the alert state machine always run at full rate.
- **Calibration tab:** per-sensor collection against measured reference distances with mean, median, standard
  deviation and error; piecewise corrections across several distances; sensor geometry and YDLIDAR alignment;
  field-test records with environment metadata; and versioned profiles with save, load, export, import and
  rollback. Raw measurements are always stored and never overwritten by a correction.
