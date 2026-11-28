# Changelog

All versions of PROJECT B.A.N.T.A.Y. Each release keeps its own installer folder under
`app\installer\<version>\`, so an older installer is never replaced.

---

## PROJECT BANTAY 1.2 — 2026-11-28

Theme: **detect → track → measure → analyze → warn.** 1.1 could say how far away something was. 1.2 measures
whether it is getting closer, keeps the object's class, its movement and its risk as three separate answers,
and tells the rider which side through two physical lamps.

### Hardware

- **Left and right TF-Luna labels corrected.** A cover test by the researcher showed that UART0 (GP16/17) is
  the **right** sensor and UART1 (GP8/9) the **left** one; the firmware and the app had them the other way
  round since the sensors were first wired. Pins did not change. A test now asserts that the firmware table
  and the app table are equal, and `parse_line` rejects any reading whose id and side disagree.
- **Cover test in the app** (Hardware → *Which sensor is on which side?*): watches all three sensors for eight
  seconds and reports which one's own reading changed, so the labels can be re-checked after mounting.
- **Two 22 mm metal indicator lamps integrated** — left RED GP0 / YELLOW GP1 / GREEN GP2 (ground pin 3),
  right RED GP3 / YELLOW GP6 / GREEN GP7 (ground pin 8). GREEN means that side is clear *and* its data is
  fresh, YELLOW a WARNING, RED a DANGER, rapid red a CRITICAL; a side with no valid data is OFF, never GREEN.
  A rear warning shows on both lamps in a configurable pattern, and a rear CRITICAL always does. At most one
  colour per lamp is ever driven, blinking is a pure function of the clock, and startup and shutdown leave
  every channel low.
- **All six lamp channels were lit on 2026-11-28** by the researcher driving each pin directly from Thonny,
  individually and both lamps together. They are recorded as TESTED and the outputs are enabled in the app and
  in firmware v2.2. The lamp **current was not measured**, so the app still reports the electrical check as
  PENDING: the RP2040 datasheet recommends about 12 mA per GPIO pin, and lighting a lamp does not prove the
  pin is inside that.
- **Firmware v2.2 must be uploaded.** v2.1 and earlier send the old side labels, which this release rejects as
  an id/position mismatch, so the left and right sensors go dead while the rear keeps working.
- **Firmware v2.2**: indicator outputs (disabled by default, pins left as inputs while disabled), lamp intent
  published as `$IND,...`, a safe shutdown state, and the first command the app may send —
  `$TEST,<channel>,<0|1>` to light one output for its physical test, expiring after five seconds. Firmware
  2.2 is also the first version that reads its USB input, so the app refuses to write to anything older.

### Closing speed (the main feature)

- New `backend/motion.py`: closing speed per range finder beam from a window of timestamped distances, with
  timestamp validation, gap and staleness checks, outlier rejection, a minimum sample count, continuity
  tracking and target-change detection. Positive means the range is shrinking.
- Motion states from one beam: STATIONARY / APPROACHING / RECEDING / UNCERTAIN. PASSING, PARALLEL and
  CROSSING come from a tracked 2-D LiDAR cluster, which has a position and a velocity; a single beam cannot
  tell them apart and does not pretend to.
- Time to collision only where it is meaningful — closing, fresh, physically sensible — otherwise UNAVAILABLE.
- A path-conflict test projects a tracked object's measured velocity forward and reports whether it enters the
  vehicle's own corridor.
- The Vehicle view now shows, per side: distance, previous valid distance, closing speed, movement, time to
  collision, object class, track id and why an estimate is unavailable.

### Traffic Mode, redesigned

- Object class, motion state and risk state are **three separate outputs** instead of one label.
- Risk may be *higher* than the measured level (closing fast at WARNING distance reads as DANGER risk), is
  UNKNOWN where there is no valid measurement, and is **never lower** than the measured level. It never
  invents CRITICAL: only a measured distance inside the critical threshold does that.
- Traffic Mode now holds repeats only while the scene is calm. Anything approaching, any new obstacle, any
  threshold crossing and any path conflict breaks the hold immediately. CRITICAL is never held, and Traffic
  Mode does not change how often it plays.
- The vehicle's own movement is reported as UNKNOWN. There is no GPS, encoder, IMU or speed input, so the app
  never claims to know that the vehicle is stopped.
- Ten scenario tests cover the specification's traffic situations, including a pedestrian walking normally
  beside a stopped vehicle, passing a parked car, a vehicle approaching from each side, a pedestrian entering
  the path, and a critical proximity event.

### Machine learning

- New `backend/motionnet.py`: a small PyTorch GRU over eight scans of a track's measured range and bearing,
  answering what an object is *doing*. Versioned metadata with a schema version, feature list, label map,
  training configuration, evaluation results, inference latency, model size and a checksum; an incompatible
  or tampered model is refused instead of loaded. Statuses: NOT_TRAINED, TRAINING, TRAINED, VALIDATED,
  EXPERIMENTAL, INCOMPATIBLE, UNAVAILABLE.
- Training data is generated by the digital twin and split **by simulated object**, so no frame of one object
  appears in two subsets. Labels come from the simulator's true velocity; the model only ever sees noisy
  measurements.
- **Honest result: the model does not beat the baseline.** On held-out simulated objects the non-ML baseline
  (finite-difference velocity plus the app's own naming rule) scored about 99 % against the GRU's 81 %, and
  had better recall on approaching objects. The app says so on the page, keeps the model off by default, and
  recommends against it. A learned model can only show its worth on real measurements with real movement
  labels, and the project has none yet.
- Hybrid safety: when the model is on, it may only fill in a movement state the deterministic estimator
  reports as UNCERTAIN, and only through the risk/context output. It cannot change a measured distance, a
  measured level, an audible warning or a CRITICAL alert. Tests assert that no confident wrong prediction can
  lower any level.

### Field data and analysis

- New field observations store: the sensors' measurement, what the app derived, what the **researcher saw**,
  and what a **model guessed**, in separate columns. A model prediction is never stored as ground truth, and
  measured and derived values cannot be edited afterwards. CSV export included.
- New `/api/benchmark` and a Benchmark card: times the measurement, alert, lamp and model paths on the data in
  memory, on this machine, so an optimization can be judged instead of asserted.

### Tests

186 automated tests, all passing, including 23 closing-speed tests, 25 indicator tests, 19 Traffic Mode
scenario tests and 21 movement-model tests. Every test that uses simulated or injected values says so.
**No physical hardware test has been performed for the indicator lamps or the TFT display.**

### Still not done

- The indicator lamps light, but their current has never been measured.
- The TFT SPI display remains PLANNED / NOT FUNCTIONAL: no driver, no identified controller, nothing in the
  app depends on it, and its provisional GP15 backlight pin still collides with the buzzer.
- No real labelled objects and no real movement labels exist, so no real-world accuracy is known for any model.
- Mounting geometry stays uncalibrated until measured on the vehicle.

---

## PROJECT BANTAY 1.1 — 2026-11-28

- Four alert levels (SAFE / WARNING / DANGER / CRITICAL) with hysteresis, N-of-M rise confirmation (CRITICAL
  immediate) and a release delay, plus optional per-side thresholds.
- Backend-scheduled audible warnings: one pattern per level at the level's own repeat interval, so a beep
  never plays per sensor packet.
- First Traffic Mode: holds repeats of stable non-critical sounds; CRITICAL never held.
- Optimization Mode (Auto / Performance / Balanced / High quality), affecting the visualization budget only,
  with CPU and memory measured by psutil or reported as not measured.
- Calibration workspace: per-sensor collection against measured references, offset and piecewise corrections,
  geometry fingerprinting that marks a correction OUTDATED, five calibration states, versioned profiles with
  export, import and rollback. Raw measurements are always kept.
- Hardware control: connect, disconnect and reconnect the LiDAR and the Pico from the app; alert history with
  CSV export; the TFT display documented as PLANNED / NOT FUNCTIONAL.
- Per-version installer folders, so building a new version never replaces an older installer.

## PROJECT BANTAY 1.0 — baseline

- YDLIDAR T-mini Plus acquisition, background modelling, DBSCAN clustering, Kalman tracking, rule-based and
  Random Forest classification, optional PointNet-style neural classifier, digital twin, SQLite history,
  recording and replay, Electron desktop app with a bundled Python server.
