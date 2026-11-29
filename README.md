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
Pins read back from the program that was on the Pico on 2026-11-27 and confirmed by a live test in which all
three sensors answered. The **side labels were corrected on 2026-11-28** after a cover test: covering the right
sensor dropped the GP17 reading and covering the left one dropped GP9, the opposite of what the code said until
then. Hardware → *Which sensor is on which side?* re-runs that test after the sensors are mounted.

| Sensor | Interface | Pins | Physical pins |
|---|---|---|---|
| **Right** | UART0 | GP16 TX → TF-Luna RX, TF-Luna TX → GP17 RX | 21, 22 |
| **Left** | UART1 | GP8 TX → TF-Luna RX, TF-Luna TX → GP9 RX | 11, 12 |
| Rear | I2C0, address 0x10 | GP4 SDA, GP5 SCL | 6, 7 |

Each sensor has its own peripheral, so there is no pin or address conflict. Sensor ground is physical pin 23.
The firmware also drives warning LEDs (GP18/19/20), a quiet buzzer (GP15) and the two 22 mm indicator lamps
from its own distances, so it keeps warning with the laptop unplugged. The app writes exactly one thing to the
Pico: `$TEST,<channel>,<0|1>` to light one indicator output for its physical test.

## Two 22 mm indicator lamps — soldered, TEST PENDING

Left lamp RED GP0 / YELLOW GP1 / GREEN GP2 (ground pin 3); right lamp RED GP3 / YELLOW GP6 / GREEN GP7
(ground pin 8). GREEN means that side is clear *and* its data is fresh, YELLOW a WARNING, RED a DANGER and
rapid red a CRITICAL; a side with no valid data is OFF, never GREEN. A rear warning appears on both lamps,
and a rear CRITICAL always does.

**All six channels were lit on 2026-11-28** (each pin driven directly from Thonny, individually and both
lamps together), so they are recorded as TESTED and the outputs are enabled. The lamp **current has not been
measured**: the RP2040 datasheet recommends at most about 12 mA per GPIO pin, so put a multimeter in series
across 3.3 V and check, and add a small transistor or MOSFET per channel above that. See `docs/HARDWARE.md`.

Firmware **v2.2 or later is required**: earlier versions send the old side labels, which this version rejects
as an id/position mismatch, leaving the left and right sensors dead.

All three sensors reach the app over the Pico's **single** USB serial link; they have no USB connections of
their own. The app finds the Pico by USB VID, shows each sensor's own status and freshness, and draws the three
beams on the live scan. Firmware 3.0 was running on the Pico on 2026-11-29 with all three sensors reporting.

A **2.4-inch ILI9341 LCD, 240 × 320**, is driven by the Pico over SPI1 and shows four pages: an overview, a
2-D radar, a proximity monitor and a system status page. It opened with its own message and rotated through
its pages on the bench on 2026-11-29. The touch pins are not connected, so there are no touch controls.

The Pico shows and judges the **median of the last 5 valid frames** per sensor, so one corrupt frame cannot
move a lamp or the figure on screen; every number displayed was really measured, and the raw reading is what
goes to the app, because a calibration must be built from raw data. The app pushes its calibration down to
the Pico so the screen and the lamps cannot disagree with it.

The radar page draws what the **app** sends it: the YDLIDAR is connected to the PC, not to the Pico. Without
a fresh frame the page says NO HOST DATA and draws nothing. See `docs/HARDWARE.md`.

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
| `backend/alerting.py` | the four alert levels, hysteresis, temporal filtering, risk state, Traffic Mode, audio scheduling |
| `backend/motion.py` | closing speed (radial range rate), motion state, time to collision, path conflict |
| `backend/indicators.py` | what the two 22 mm lamps should show, with priority and non-blocking blink |
| `backend/motionnet.py` | optional PyTorch GRU for movement state, trained on simulated data only |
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
- The LCD is implemented and opened correctly on the bench, but what was checked is narrow: the panel lit
  with upright text and correct colours, the pages rotated, and the sensors and lamps kept working while it
  drew. **Not** checked: that the on-screen distances track the sensors, and the radar page with live data.
  The panel's current and the headroom on the Pico's 3.3 V regulator are **unmeasured**.
- Two decimals on screen is the sensor's resolution, not its accuracy. Benewake give the TF-Luna as
  **±6 cm** from 0.2 to 3 m, and no reading has yet been checked against a measured reference: the
  calibration store holds zero runs.
- **Closing speed is a radial range rate.** A TF-Luna measures distance along one beam; it cannot tell a
  vehicle driving straight at it from one crossing the beam at an angle, and it never identifies an object, so
  it reports only stationary / approaching / receding / uncertain. Passing, parallel and crossing come from a
  tracked 2-D LiDAR cluster. Every estimate can come back UNAVAILABLE, and does whenever the data does not
  support one.
- **The movement model is trained on simulated data only.** The database holds no real movement labels, so its
  accuracy is accuracy on digital-twin objects. On that data the non-ML baseline scores as well or better, so
  the model is off by default and the deterministic path keeps control of every warning.
- **The indicator lamps light, but their current has never been measured** against the RP2040's ~12 mA
  per-pin recommendation.

## Alerts, modes and calibration

- **Four levels:** SAFE / WARNING / DANGER / CRITICAL, from the clearance between an obstacle and the vehicle
  body, measured by the TF-Lunas and the LiDAR. Thresholds are per-level and optionally per side. A rise needs
  a short confirmation (except to CRITICAL, which is immediate), and a drop needs hysteresis plus a release
  delay, so the level does not flicker at a threshold.
- **Audible warning:** one pattern per level, scheduled in the backend at the level's own repeat interval, so a
  beep never plays per sensor packet. Volume, beep length and intervals are configurable, with a test button in
  Settings. Muting silences the sound only; detection and the visual warnings are unaffected.
- **Closing speed:** per range finder beam, from a short window of timestamped distances, with outlier
  rejection, gap and staleness checks and target-change detection. It is reported with its own motion state
  and an optional time to collision, or as UNAVAILABLE with the reason.
- **Risk is a separate output from the measured level.** It may be higher (an object closing fast at WARNING
  distance reads as DANGER risk), it is UNKNOWN where there is no valid measurement, and it is never lower
  than the measured level. Object class, motion state and risk state are three distinct values.
- **Traffic Mode:** holds back repeats of stable WARNING/DANGER sounds while nothing is approaching, and
  escalates at once on rapid closing, a new obstacle, a threshold crossing or a path that enters the vehicle
  corridor. CRITICAL is never held. The vehicle's own movement is reported as UNKNOWN, because nothing
  measures it.
- **Optimization Mode** (Auto / Performance / Balanced / High quality): changes only the visualization budget
  (frame rate, displayed background points, trail length, decorative effects) and how often optional analytics
  refresh. Acquisition, detection, tracking and the alert state machine always run at full rate.
- **Calibration tab:** per-sensor collection against measured reference distances with mean, median, standard
  deviation and error; piecewise corrections across several distances; sensor geometry and YDLIDAR alignment;
  field-test records with environment metadata; and versioned profiles with save, load, export, import and
  rollback. Raw measurements are always stored and never overwritten by a correction.
