# PROJECT BANTAY 1.2

Release description for the GitHub release on tag `v1.2.0`. Attach
`app\installer\1.2.0\PROJECT-BANTAY-Setup-1.2.0.exe` as a binary: it is too large for git.

---

1.1 could tell you how far away something was. **1.2 tells you whether it is getting closer**, keeps what an
object *is*, what it is *doing* and how *risky* it is as three separate answers, and shows the rider which
side through two physical lamps.

## New in this release

**Closing speed.** Each range finder's distances are turned into a closing speed — positive while the range
shrinks — over a short window, with timestamp validation, gap and staleness checks, outlier rejection, a
minimum sample count and detection of the beam finding a different target. The Vehicle view shows distance,
previous valid distance, closing speed, movement, time to collision, object class and track per side, or says
UNAVAILABLE and why. A closing speed is a *radial range rate* along one beam, not an object's velocity.

**Risk, class and movement separated.** Risk can be higher than the measured level — an object closing fast
at WARNING distance reads as DANGER risk — and is UNKNOWN where there is no valid measurement. It is never
lower than the measured level and never invents CRITICAL: only a measured distance inside the critical
threshold does that.

**Traffic Mode redesigned.** Repeated non-critical sounds are held only while the scene is calm. An
approaching object, a new obstacle, a threshold crossing or a path entering the vehicle's corridor breaks the
hold at once. CRITICAL is never held and Traffic Mode does not change how often it plays. The vehicle's own
movement is reported as UNKNOWN, because nothing in the system measures it.

**Two 22 mm indicator lamps.** Left RED GP0 / YELLOW GP1 / GREEN GP2 (ground pin 3), right RED GP3 / YELLOW
GP6 / GREEN GP7 (ground pin 8). GREEN means that side is clear *and* its data is fresh; a side with no valid
data is OFF, never GREEN. YELLOW is a WARNING, RED a DANGER, rapid red a CRITICAL. A rear warning appears on
both lamps in a configurable pattern and a rear CRITICAL always does. Only one colour per lamp is ever driven.

**Correct left and right.** A cover test showed that UART0 (GP16/17) is the **right** TF-Luna and UART1
(GP8/9) the **left** one — the opposite of what the code had said since the sensors were wired. The labels are
fixed in the firmware and the app, a test keeps the two tables equal, and the app has a cover test so the
labels can be re-checked after the sensors are mounted on the vehicle.

**Movement model (PyTorch).** A small GRU reads eight scans of a tracked object's measured range and bearing
and answers what it is doing. Fully versioned: schema version, feature list, label map, training
configuration, evaluation, inference latency, model size and a checksum, with an incompatible or altered
model refused rather than loaded.

**Field observations.** Capture what the sensors measured, what the app derived, what you saw and what a model
guessed — in separate columns, with CSV export. Measured values cannot be edited afterwards.

**Benchmark.** `/api/benchmark` and a Benchmark card time the measurement, alert, lamp and model paths on your
machine, so a change can be judged instead of asserted.

## Hardware compatibility

| Device | Status |
|---|---|
| YDLIDAR T-mini Plus (model 151, CP2102) | working, as in 1.0 and 1.1 |
| TF-Luna right · UART0 GP16/17 (pins 21/22) | communication tested 2026-11-27; side label corrected 2026-11-28 |
| TF-Luna left · UART1 GP8/9 (pins 11/12) | communication tested 2026-11-27; side label corrected 2026-11-28 |
| TF-Luna rear · I2C0 GP4/5 @ 0x10 (pins 6/7) | communication tested 2026-11-27 |
| Raspberry Pi Pico W | working; firmware v2.2 included in this release, upload it with Thonny |
| Left indicator lamp (GP0 / GP1 / GP2) | all three channels **lit 2026-11-28**; current not measured |
| Right indicator lamp (GP3 / GP6 / GP7) | all three channels **lit 2026-11-28**; current not measured |
| TFT SPI 240 × 320 | **PLANNED / NOT FUNCTIONAL** — no driver, controller not identified |

**Lamp outputs are enabled in this release.** All six channels were lit from the Pico's GPIO pins on
2026-11-28, so they are recorded as TESTED. The lamp **current was not measured**, and the app keeps reporting
that check as PENDING: the RP2040 datasheet recommends at most about 12 mA per GPIO pin, and a pin driven
above that can work for a while and then degrade. Measure it with a multimeter in series across 3.3 V; above
about 12 mA, add a small NPN transistor or a logic-level MOSFET per channel.

**Firmware 2.2 is required.** Version 2.1 and earlier send the old side labels, which this release rejects as
an id/position mismatch — the left and right sensors go dead while the rear keeps working. Upload
`firmware/pico_rangefinders/main.py` with Thonny and check that Hardware reports firmware 2.2.

## Machine-learning results

Trained and evaluated on **digital-twin simulated movement only**, split by simulated object so no frame of
one object appears in two subsets. The project database contains **zero labelled objects and no movement
labels**, so there is nothing real to train or test on yet.

| | GRU model | Non-ML baseline |
|---|---|---|
| Accuracy on held-out simulated objects | ≈ 81 % | ≈ 99 % |
| Recall on APPROACHING | lower | higher |

The baseline is the finite-difference velocity plus the app's own naming rule — what the app already does.
**The model does not beat it**, so it ships off by default and the app says so on the Machine Learning page.
On this simulated task the label is itself a rule applied to the simulator's true velocity, which a filter
recovers almost exactly; a learned model can only prove its worth on real measurements with real movement
labels. These figures say nothing about real-world accuracy.

When the model is switched on it may only fill in a movement state the deterministic estimator reports as
UNCERTAIN, and only in the risk/context output. It cannot change a measured distance, a measured level, an
audible warning or a CRITICAL alert, and tests assert that no confident wrong prediction can lower any level.

## Known limitations

- The indicator lamps light, but their current has not been measured against the ~12 mA per-pin recommendation.
- The TFT display is not implemented; its provisional GP15 backlight pin still collides with the buzzer.
- No real labelled objects and no real movement labels exist, so no model has a known real-world accuracy.
- Closing speed from a range finder is radial: it cannot distinguish an object driving straight at the sensor
  from one crossing the beam at an angle, and a TF-Luna never identifies an object.
- Mounting geometry (sensor positions and yaws, vehicle size) stays uncalibrated until measured.
- Alert thresholds and time-to-collision figures are configurable research values, not certified
  vehicle-safety limits.
- Traffic Mode is manual. There is no GPS, wheel encoder, IMU or speed input, so the app cannot tell that the
  vehicle is stationary and never claims to.
- Physical road testing has not been performed.

## Install

1. Download `PROJECT-BANTAY-Setup-1.2.0.exe`.
2. Run it. It installs for the current user, no admin rights. The installer is not code-signed, so Windows
   SmartScreen may warn: **More info → Run anyway**.
3. Launch **PROJECT B.A.N.T.A.Y.** from the desktop or Start menu.
4. For the three TF-Luna sensors, upload `firmware/pico_rangefinders/main.py` to the Pico as `main.py` with
   Thonny (close the app first, it holds the port). Firmware v2.2 is required for the indicator test command.

Your data (database, recordings, models, settings, log) stays in `%LOCALAPPDATA%\BANTAY LiDAR` and is kept
across upgrades. Each version's installer keeps its own folder under `app\installer\<version>\`.

## Run from source

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m pip install torch --index-url https://download.pytorch.org/whl/cpu   # optional
cd frontend; npm install; npm run build
start.bat
```

Tests: `.venv\Scripts\python -m pytest tests` — 186 tests, all passing in this release.

---

## Published

Released on 2026-11-29 to <https://github.com/rstmfsie-sudo/project-bantay-app>.

| Release | Tag | Commit | Installer asset |
|---|---|---|---|
| PROJECT BANTAY 1.2 (latest) | `v1.2.0` | `f68f6e7` | `PROJECT-BANTAY-Setup-1.2.0.exe`, 285,324,059 bytes |
| PROJECT BANTAY 1.1 | `v1.1.0` | `75e1f70` | `PROJECT-BANTAY-Setup-1.1.0.exe`, 175,121,577 bytes |
| PROJECT B.A.N.T.A.Y. 1.0.0 | `v1.0.0` | `5360d69` | published 2026-11-27, untouched by this release |

This working folder was created with `git init` rather than cloned, so its history was unrelated to the
remote's: `git merge-base` found no common commit. The baseline commit's tree was byte-identical to the
remote `main` tip (`410b905` on both), so the four local commits were replayed onto the real remote history
with `git rebase --onto origin/main 509ab7b master` and each rebased tree was checked against its original
before tagging. No commit was erased and nothing was force-pushed; the push to `main` was a fast-forward
(`5360d69..f68f6e7`). The 1.0.0 tag and release already on the remote were left exactly as they were, so the
local `v1.0.0` tag was deleted instead of being pushed.

The installers are not in git — they are release assets only. `app\installer\<version>\` keeps each build
locally.

Note: the published 1.0.0 asset is 285,658,417 bytes while this folder's `app\installer\1.0.0\` installer is
175,078,524 bytes, so the binary attached to the 1.0.0 release is not the one in this folder. That release
predates this work and was not changed.
