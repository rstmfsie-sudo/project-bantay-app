# PROJECT BANTAY 1.3.0 — audit and implementation plan

Audit date: 2026-11-29. Audited state: tag `v1.2.0`, commit `f68f6e7`, plus the docs commit `1372aee`.
Development branch: `feature/project-bantay-1.3.0`.

Every statement below is either read from the code and the saved data, or marked as unverified. Nothing here
is inferred from a feature's presence in the interface.

---

## 1. Backup taken before any change

| What | Where |
|---|---|
| Installed app data (db, config, datasets, models, log) | `..\bantay-backup-2026-11-29-v1.2\appdata\` |
| Pico firmware v2.2 as shipped | `..\bantay-backup-2026-11-29-v1.2\firmware\main_v2.2.py` |
| TFT + lamp bench reference | `..\bantay-backup-2026-11-29-v1.2\firmware\bantay_tft_lamp_test.py` |
| Version 1.2 code and history | tags `v1.0.0`, `v1.1.0`, `v1.2.0` on `main`, pushed and released |

13 MB in total. The backup sits outside the repository because it contains the researcher's own measurements,
which `CLAUDE.md` forbids committing.

The hardware reference named in the brief, `bantay_tft_lamp_test.py`, was **not in the project**. It was found
at `C:\Users\hp\Downloads\bantay_tft_lamp_test.py` and is now preserved at
`firmware/bench/bantay_tft_lamp_test.py`.

## 2. What the reference file proves about the display

Read, not executed. Four details in it are load-bearing and must survive integration:

1. `SPI(1, baudrate=40_000_000, polarity=0, phase=0, sck=Pin(10), mosi=Pin(11))` — with no `miso=`.
2. `rst`, `dc`, `cs` and `bl` are constructed **after** `SPI()`. Its comment gives the reason: SPI1's default
   MISO pin would otherwise claim them. On the RP2040, SPI1 RX can be GP8 or GP12 — GP12 is the display's
   RESET and GP8 is UART1 TX. This is the same reason the brief requires SPI1 to be initialised before UART1.
3. Init sequence: `0x01` software reset, `0x11` sleep out, `0x3A = 0x55` for 16-bit colour, `0x36` for the
   orientation, `0x29` display on, then `bl(1)` for the backlight. The bench script sends `0x36 = 0x08`
   (portrait, BGR) and firmware 3.0 reproduced it. **Firmware 3.1 sends `0x36 = 0xA0`** (landscape, RGB),
   which departs from the bench script in two ways. The researcher rotated the panel on the real unit on
   2026-12-02, so the firmware is 320 × 240 and every page is laid out for that. And on 2026-12-12 a
   three-colour test on the panel showed the bench's **BGR bit was wrong for this glass**: it gave
   blue-green-red, while clearing the bit gave red-green-blue. Red and blue had been traded in everything
   drawn since the bench run, hidden because green is symmetric under that swap. The MADCTL byte is the
   only load-bearing detail that departs from the bench script; the sequence, the pins and the 40 MHz bus
   are unchanged.
4. Lamp pins use `Pin(n, Pin.OUT, value=0, drive=Pin.DRIVE_3)` inside a `try`, falling back to a plain output.
   `DRIVE_3` selects the RP2040's 12 mA drive *setting*. It does not measure what the lamp draws.

## 3. Project state

### Works, and is covered by tests

- YDLIDAR T-mini Plus acquisition, background model, DBSCAN clustering and Kalman tracking
  (`backend/ydlidar.py`, `processing.py`, `tracking.py`).
- TF-Luna link over one USB serial line, `$TFL,<seq>,<ms>,<id>,<pos>,<dist_cm>,<amp>,<status>*HH`, with an
  id-to-side binding that `parse_line` enforces (`backend/rangefinders.py`).
- Four-level alerting with hysteresis, N-of-M rise confirmation and a release delay; risk as a separate output
  that can exceed the measured level but never fall below it (`backend/alerting.py`).
- Closing speed as a radial range rate with outlier rejection and gap, staleness and target-change detection
  (`backend/motion.py`).
- Indicator lamp planning: one colour per lamp, no GREEN without fresh data, rear can only raise a lamp
  (`backend/indicators.py`), with 25 tests and an exhaustive firmware-versus-app agreement test.
- Per-object fusion that compares a TF-Luna beam against the LiDAR range along that beam and **reports
  disagreement** instead of averaging (`backend/fusion.py`).
- Digital twin, SQLite history, recording and replay, Electron shell with the bundled PyInstaller server.
- **Baseline test run on this branch: 186 passed, 1 warning, 115.81 s.** No failures before any 1.3.0 change.

### Partially implemented

- **Measurement freshness.** Only two link states exist, `connected` and `stale`, on a fixed 1.0 s threshold
  (`backend/rangefinders.py:291`). Per-beam records carry `valid` and an age. The brief's five states —
  CURRENT, DELAYED, STALE, INVALID, DISCONNECTED — do not exist.
- **Timestamps.** The firmware already sends a sequence number and its own `ticks_ms`, and the host keeps its
  receive time. Neither the Pico clock offset nor `ticks_ms` wraparound is handled, and the YDLIDAR scan has
  no timestamp of its own, so the two streams are never aligned in time.
- **Calibration.** The workspace, profiles, corrections and five validation states exist in code
  (`backend/calibration.py`), but the database holds **0 calibration runs, 0 corrections and 0 profiles**: it
  has never been run on this unit. There is no cross-sensor LiDAR-versus-TF-Luna procedure.
- **Machine learning.** Three models exist on disk (`classifier.joblib`, `pointnet.pt`, `motionnet.pt`), all
  trained on digital-twin data. `samples` and `observations` are both **0 rows**, so there is still nothing
  real to train or test on.

### Not implemented at all

- **TFT display.** `firmware/pico_rangefinders/main.py` contains no SPI, no ILI9341 and no framebuffer code.
  Everything in Phase 4 is new firmware work, built on the bench reference.
- **Browser and mobile access.** The server binds `127.0.0.1` only (`bantay_server.py:24`, `run.py:48`), so no
  other device on the network can reach it.
- **Authentication.** There is none: no password, session, cookie or role anywhere in `backend/`, and no auth
  dependency in `requirements.txt`. Every API route and the WebSocket are open to any local caller.
- **Simulation scenarios.** The twin generates objects, but the three named, repeatable scenarios with
  start/pause/resume/reset and a timeline do not exist.
- **Manual.** `docs/` holds four technical notes. There is no `docs/manual/` and no offline documentation site.

### Verified on physical hardware (recorded in earlier sessions)

| Item | Evidence |
|---|---|
| YDLIDAR T-mini Plus, model 151, firmware 1.1, COM6, ~6 Hz | live test |
| All three TF-Luna sensors answering | live test 2026-11-27 |
| Left and right side labels | cover test 2026-11-28: UART0 = RIGHT, UART1 = LEFT |
| All six lamp channels light | driven from Thonny 2026-11-28 |
| ILI9341 at 40 MHz, correct orientation and colour | `bantay_tft_lamp_test.py` bench run |

### Needs physical verification — still INCOMPLETE

- Lamp current against the RP2040's ~12 mA per-pin recommendation. **Never measured.**
- 3.3 V supply headroom with the TFT backlight on at the same time as the three sensors.
- Which firmware the Pico is actually running. v2.1 sends the old side labels, which 1.2 rejects as an
  id/position mismatch, so left and right go dead while the rear keeps working.
- Any TF-Luna or LiDAR reading against a measured reference distance.
- Live hardware state this session. The app was closed during the audit (`/api/status` refused the
  connection), so nothing here is a live reading taken today.

## 4. Where measurement inaccuracy most likely comes from

The brief reports that YDLIDAR and TF-Luna readings look wrong and unsynchronised. Four candidate causes,
strongest first:

1. **`angle_offset_deg` is 0.0 in the installed app's saved config.** `CLAUDE.md` records 90 as the
   user-confirmed value that makes the sensor's front point up, and `backend/config.py:28` defaults to 0.0.
   A 90° rotation of the whole LiDAR frame puts every scan point on the wrong side of the vehicle, so a
   TF-Luna beam compared against it lands on nothing — exactly the symptom described. This is the first thing
   to fix and the cheapest to test.
2. **No temporal alignment.** The LiDAR turns at ~6 Hz and the TF-Luna stream arrives at ~20 Hz. Nothing
   matches a scan to a range reading by time, so a moving object is compared against where it was up to
   160 ms earlier.
3. **Uncalibrated mounting geometry.** Sensor positions and yaws are configurable and have never been
   measured, and `fusion.py` says so in its own docstring. Fusion can only be as good as those numbers.
4. **No range correction.** 0 calibration runs means every TF-Luna reading is raw, with no offset and no
   piecewise correction across distance.

## 5. Honesty problems found in the installed app's saved config

These values in `%LOCALAPPDATA%\BANTAY LiDAR\config.json` disagree with what has actually been demonstrated,
and the first two make the app claim more than it can defend:

| Key | Saved value | Code default | Why it is wrong |
|---|---|---|---|
| `ind_electrical_verified` | `true` | `false` | Makes the app report "recorded as verified by the researcher" while the lamp current has never been measured. |
| `motion_model_enabled` | `true` | `false` | The GRU scored ≈81 % against the non-ML baseline's ≈99 % on simulated data, so 1.2 ships it off. |
| `angle_offset_deg` | `0.0` | `0.0` | Should be 90 on this unit; see section 4. |

Fixing these is a settings change, not a code change. The first two will be reset, and the app will go back to
reporting the electrical check as PENDING.

## 6. Performance bottlenecks

Not yet measured on this branch. `/api/benchmark` exists from 1.2 and times the measurement, alert, lamp and
model paths. The structural risks visible in the code are the LCD rendering that does not exist yet — it must
not block the firmware's acquisition loop — and the single 25 Hz WebSocket, which will have to serve several
browser clients at once once Phase 13 lands.

## 7. Implementation plan

Ordered so that a runnable application survives every step, and so the cheap accuracy fixes come before the
large new surfaces. Each stage ends with its own tests passing and is committed separately.

| Stage | Phases | Work | Risk |
|---|---|---|---|
| A | 5, 6 | Timestamps, clock-offset estimation, `ticks_ms` wraparound, the five freshness states, time-matched fusion, the diagnostic view, and the `angle_offset_deg` fix. | Low: backend only, in a heavily tested area. |
| B | 2, 4, 7, 17A–D | ILI9341 in the firmware from the bench reference, four LCD pages with dirty-region rendering, lamp integration kept non-blocking. | **Highest.** Touches the only working firmware, needs the Pico, and ends in a flash the researcher performs. |
| C | 8, 9, 11 | Sound cadence and cooldown, the Traffic Mode scenarios, closing-speed refinements. | Low. |
| D | 13, 14 | Bind to the LAN, Argon2id password with a forced first-login change, sessions, roles, authenticated WebSocket, responsive mobile layout. | Medium. New dependency and a new attack surface. |
| E | 15, 10 | Three repeatable simulation scenarios with controls and a timeline; dataset re-inspection and whatever model work the real data supports. | Low. |
| F | 16 | `docs/manual/` and the offline documentation site. | Low, but large. |
| G | 12, 17–19, 21, 22 | Benchmarks with before-and-after numbers, the full test matrix, the final report, then the release. | Low. |

### What I will stop and ask about

Per Phase 20, before any of these I will come back with the reason, the risk and the alternatives:

- Any change to a GPIO assignment, the wiring, the power distribution or the drive strength.
- Flashing the Pico. I can write and test the firmware, but the only working unit is yours, so the flash is
  yours to perform and the v2.2 backup stays in place.
- Exposing the application beyond the local network, or touching a firewall or a router.
- Lowering the 40 MHz SPI speed. The brief says to diagnose first, and I will.

### Known scope conflict to settle before Stage G

The brief names the GitHub account as `rstmf`. The repository that 1.0, 1.1 and 1.2 were actually published to
on 2026-11-29, confirmed by the researcher the day before, is `rstmfsie-sudo/project-bantay-app`, and the
authenticated CLI account is `rstmfsie-sudo`. No repository under an owner named `rstmf` has been verified to
exist. Unless told otherwise, 1.3.0 will be released to `rstmfsie-sudo/project-bantay-app`, because Phase 19
forbids guessing a repository URL.
