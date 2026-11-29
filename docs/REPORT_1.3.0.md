# PROJECT BANTAY 1.3.0 — development report

Written 2026-11-30. Phase 22 of the 1.3.0 brief.

Every figure here was measured or counted on this machine. Where something was not measured, this report
says so rather than leaving the reader to assume.

---

## A. Project summary

### What was already there
A working 1.2 release: YDLIDAR acquisition, background modelling, DBSCAN clustering, Kalman tracking,
rule-based and Random Forest classification, four-level alerting with hysteresis, a calibration workspace,
the digital twin, SQLite history, recording and replay, two indicator lamps, and an Electron desktop app with
a bundled Python server. Nothing of it was replaced.

### Preserved
Every 1.0, 1.1 and 1.2 feature. All three trained models, the calibration workspace, the profile store, the
recording and replay path, the digital twin, Optimization Mode, and 6544 detections and 220 alerts of real
history that survived every upgrade. The git history was not rewritten and no historical tag was moved.

### New in 1.3.0
- Three clocks kept apart, with wraparound handling and a one-way offset estimate (`backend/timing.py`).
- Five measurement freshness states.
- Fusion that refuses an unaligned comparison instead of calling it a disagreement.
- A sensor diagnostics page built to answer "why do these two disagree?".
- Cross-sensor calibration.
- The ILI9341 LCD in Pico firmware 3.0: four pages, dirty-region rendering, a host-fed 2-D radar.
- A median filter on the Pico's own readings, and the app's calibration pushed down to it.
- A sound cooldown, urgency from rising risk, and no overlapping beeps.
- Browser and mobile access behind an Argon2id login with roles, sessions, CSRF and an authenticated
  WebSocket.
- Three repeatable scripted simulation scenarios with controls and a timeline.
- A dataset inspection that counts the real store.
- A 20-page offline manual served by the app.

### Bugs fixed — see section K for the full list
Nine, of which the most consequential were a 90° mounting rotation that put every scan point on the wrong
side, a rear sensor lighting the wrong side's lamp, and a silent 60 % packet rejection that looked like two
dead sensors.

---

## B. Hardware report

| Device | State | How that is known |
|---|---|---|
| Raspberry Pi Pico W | working, firmware 3.0 | 8074 good lines against 165 bad, 2026-11-29 |
| LEFT TF-Luna, UART0 GP16/17 | working | live reading; cover test 2026-11-29 |
| RIGHT TF-Luna, UART1 GP8/9 | working | live reading; cover test 2026-11-29 |
| REAR TF-Luna, I2C0 GP4/5 @ 0x10 | working | live reading 2.77 m |
| YDLIDAR T-mini Plus | working, ~6 Hz | unchanged since 1.0 |
| LEFT lamp GP0/1/2 | lights | all three channels, 2026-11-28 |
| RIGHT lamp GP3/6/7 | lights | all three channels, 2026-11-28 |
| 2.4" ILI9341 LCD | lights and draws | bench run 2026-11-29 |

**No pin changed in 1.3.0.** The left/right side labels were corrected — twice — and a test now asserts that
every sensor's interface and pin string is still identical to firmware 2.2, so the record shows a relabelling
and not a rewiring.

### Not measured
The lamp current against the RP2040's ~12 mA per-pin recommendation; the LCD panel's current; and the 3.3 V
headroom with the sensors, lamps and backlight all drawing. The lamps light, which does not prove the pins
are inside their rating.

---

## C. Measurement report

### What was fixed
`angle_offset_deg` defaulted to 0.0 where 90 is correct on this unit. At 0 the whole LiDAR frame is rotated,
so every point lands on the wrong side of the vehicle and a TF-Luna beam compared against it hits nothing.
This is the most likely cause of the measurement problem that opened the brief.

### Synchronization
Three clocks are now distinct: the Pico's `ticks_ms` (wrapping at 2³⁰, handled with MicroPython's own signed
rule), the host's receive time, and the wall clock, which is used only for storage. The Pico-to-host offset is
estimated with a one-way minimum filter, since this link cannot do a round trip, and the spread of that window
is published as the timestamp's uncertainty rather than hidden.

Fusion refuses any comparison more than 120 ms apart, because an object at 5 m/s moves further than the
agreement tolerance in that time and the "disagreement" would really be the clock. Nothing is interpolated to
make two sensors agree.

### Freshness
CURRENT / DELAYED / STALE / INVALID / DISCONNECTED, each with a reason. A distance is shown only while
CURRENT or DELAYED. The stale threshold is still the 0.5 s of 1.0–1.2, asserted by a test, so this release
did not quietly change which readings count as live.

### Remaining measurement error — unknown
The calibration store holds **zero runs**. No reading in this project has been checked against a reference
distance, so the remaining error is not merely unquantified but unmeasured. Benewake specify the TF-Luna as
±6 cm from 0.2 to 3 m; the two decimals shown are resolution, not precision. A median removes outliers; it
cannot remove a systematic offset.

The mounting geometry is likewise uncalibrated: configurable defaults, with `geometry_calibrated` false.

---

## D. LCD report

Four pages — MAIN, 2D RADAR, PROXIMITY, SYSTEM STATUS — rotating every 6 s, with a WARNING or worse pinning
PROXIMITY, because rotating away from a live warning is the one moment the screen would be useless. The touch
pins are not connected and no touch controls are offered.

The radar page is genuinely 2-D and genuinely second-hand: the Pico has no LiDAR, so the app sends 36 sectors
of 10° about twice a second. An empty sector is sent as zero and nothing is drawn there. With no fresh frame
the page says NO HOST DATA.

### Performance
Redraws are capped at 5 Hz and only changed fields are written; static labels and the radar rings are drawn
once per page entry; radar points are erased individually rather than by repainting. Every draw is guarded,
and after five consecutive errors the backlight drops and the sensor loop carries on untouched. The sensor
UARTs hold 512 bytes, about 560 ms of frames at 20 Hz, so a redraw cannot cost a reading.

**The display's own frame rate was not measured.** The 5 Hz figure is the cap the firmware applies, not an
observed rate.

### Verified, and not
Verified on 2026-11-29: the panel lit, text upright and legible, colours correct, pages rotating, and all
three sensors and both lamps still working while it drew. Not verified: that the on-screen distances track
the sensors, and the radar page with live data.

---

## E. Indicator report

The left lamp follows the left TF-Luna and the right lamp the right one, strictly. The Pico computes both
from its own readings, so they keep warning with the PC unplugged.

SAFE green, WARNING yellow blinking, DANGER red, CRITICAL rapid red. At most one colour per lamp. A lamp with
no valid fresh reading is **OFF, never green**.

### The rear was taken off the side lamps
Through 1.2 the rear could raise either side lamp and a rear CRITICAL was forced onto both. On the bench the
rear sensor sat 0.45 m from a wall, which lit the LEFT lamp red while the left side was genuinely clear at
2.80 m; since the right sensor was the close one, the pair read exactly as though they were wired to the
wrong sensors. The two lamps exist to answer *which side*, and a rear warning on them answers it wrongly.

The rear warning still reaches the LCD, the GP20 status LED, the app's level and the sound. A regression test
reproduces the exact bench reading and requires the left lamp to be green.

### Testing results
All six channels lit on 2026-11-28, recorded as TESTED. The **current was never measured**, so the app
reports the electrical check as PENDING. The new behaviour — strict correspondence and the rear removed — is
covered by 29 tests but **has not been observed on the hardware**, because it needs a firmware re-upload.

---

## F. Performance report

Measured on this machine on 2026-11-30, 300 cycles each, with no LiDAR connected:

| Path | Time |
|---|---|
| Alert cycle (runs at 10 Hz) | **0.0450 ms** |
| Vehicle monitor | **0.0068 ms** |
| Closing-speed estimate | **0.0033 ms** |
| Indicator plan | **0.0035 ms** |
| Movement model | not available (NOT_TRAINED) |

Process resident memory **148 MB**, 4 cores. The alert loop runs every 100 ms, so it uses about **0.045 %**
of its budget. The scan pipeline figure needs a live LiDAR and was not captured.

### No improvement is claimed
The brief says not to claim performance improvement without benchmarks, and **no 1.2 baseline was captured
before the work**, so there is nothing to compare against. These are the measured 1.3.0 figures and nothing
more. What can be said is that the measurement, alerting and lamp paths are three orders of magnitude inside
their budget, so they are not a bottleneck.

Queues are bounded and drop the oldest frame, which is counted and reported. The Pico's display work is
bounded by construction. Its CPU and memory use were **not** measured.

### Remaining bottlenecks
Unknown, and honestly so: nothing in the measured paths is close to its budget, and the one place load could
bite — several browser clients on one 25 Hz WebSocket — has not been tested with more than one client.

---

## G. Browser and mobile report

Architecture: the Pico and the sensors talk to the PC; the PC serves the desktop app, a browser and a phone.
A phone never connects to the Pico and is never the safety authority. A disconnected phone stops nothing.

**Local network access is off by default.** The server binds `127.0.0.1` until `web_lan_enabled` is turned on
and the app restarted, at which point the sign-in screen and the Hardware tab show the addresses to type.
Nothing in the app opens a firewall port or configures a router, and it never exposes itself to the internet.

Authentication: Argon2id (`argon2-cffi`, with a stdlib scrypt fallback), server-side sessions with a lifetime
and an idle timeout, rate limiting per account and per address, two roles, CSRF on state-changing requests,
and an authenticated WebSocket. One middleware enforces all of it, so a route added later is protected by
default. No default password exists in the source: the first one comes from an environment variable or is
generated into the data directory, and must be changed before anything else works.

### Security limitations, stated in the app itself
No HTTPS, so on a LAN the password and cookie travel in clear. No password reset, no second factor, no
account lockout (deliberately — a lockout would let a stranger take the researcher's own monitor away).
Anyone already on the network can reach the login page while LAN access is on. **No independent security
review.** A working login form is not security, and the sign-in screen says so before anyone signs in.

**Not verified:** no human has signed in, and the mobile layout has never been loaded on a phone.

---

## H. Simulation report

Three scripted scenarios, each a closed-form function of its own clock, so the same scenario at the same time
always gives the same scene. Two runners stepped side by side are asserted to agree frame for frame.

| Scenario | Script | Tested result |
|---|---|---|
| Urban stop-and-go | stopped vehicle, car parked ahead-right at a fixed 2.4 m, pedestrian walking the left at 0.6 m/s, motorcycle closing from behind at ~4 m/s | the parked car never moves, the pedestrian stays parallel at constant distance, the motorcycle waits off-scene then closes. The level stays a WARNING and the repeats stop |
| Approaching vehicle | right from 7 m to 0.6 m, then left from 14 m to 0.7 m, then rear from 14 m to 0.8 m | distances fall monotonically, closing speed positive and measurable, each side ends inside its danger threshold, the correct side escalates |
| Pedestrian crossing | parallel on the left, turn, cross the front, stop, step back | PASSING or PARALLEL, then CROSSING, then genuinely stationary, then reversing. No script puts a pedestrian inside the vehicle body |

Controls: start, pause, resume, reset, restart, stop, selection, 0.25×–4×. The runner keeps its own clock, so
a pause is exact and a 2× run is the same scenario. A finished scenario does not resume.

A scenario renders only while the source is Simulation, replaces the random traffic rather than mixing with
it, and is always labelled **SIMULATION — NOT REAL HARDWARE DATA**. The timeline describes the script, never
what the app detected.

49 tests. **No scenario has been watched by a human.**

---

## I. Machine-learning report

### The dataset, counted on 2026-11-30
6544 detections and 220 alerts. **0 labelled objects, 0 field observations, 0 movement labels, 0 calibration
runs.** `/api/dataset/inspection` counts this live and derives its verdict from the count.

### The models
All three are present and load: the Random Forest, the PointNet-style network and the movement GRU. **All are
trained on digital-twin simulated data**, so none of their scores is a real-world figure, and the app labels
twin-trained results *ML (digital twin)*.

### Validation metrics
On held-out simulated objects the movement GRU scored ≈81 % against the non-ML baseline's ≈99 %, with worse
recall on approaching objects — the dangerous kind of mistake. The baseline is a finite-difference velocity
plus the app's own naming rule: what the app already does. **The model therefore ships off and the app
recommends against it.** Inference ≈0.02 ms per window, model ≈43 kB.

### Why no new model was trained in 1.3.0
There is still nothing real to train one on. Training another model on simulated data would have produced
another score that cannot be quoted. The honest deliverable was the inspection that says so from a live count.

### Hybrid safety
When the movement model is on it may only fill in a state the deterministic estimator already called
UNCERTAIN, and only in the risk and context output. It cannot change a measured distance, a measured level,
an audible warning or a CRITICAL alert, and tests assert that no confident wrong prediction lowers any level.
If a model is missing or fails, sensors, monitoring and deterministic warnings continue.

---

## J. User manual

**Folder:** `docs/manual/` — 20 pages, about 12,000 words.
**Entry point:** `docs/manual/index.md`, or **Help / User Manual** in the app, or `GET /api/manual`.

Readable offline three ways, and bundled into the packaged server so an installed copy carries its own
documentation. 48 tests assert that every internal link resolves, that no page is a stub or needs the
internet, and that the manual states the same unverified facts the application does.

---

## K. Test report

**531 automated tests, all passing**, in 71 s.

| Kind | Count | What it means |
|---|---|---|
| SOFTWARE | ~520 | logic, protocol, API and layout, with no hardware |
| SIMULATED | 49 + 19 | the three scenarios and the Traffic Mode situations, on scripted data |
| RECORDED DATA | 0 | there are no recordings |
| PHYSICAL BENCH | 3 sessions | the lamps (2026-11-28), the sensors and the display (2026-11-29) |
| CONTROLLED FIELD | **0** | **no road testing has been performed** |

By area: 36 timing and synchronization, 26 closing speed, 29 indicators, 76 display and protocol, 23 sound,
19 Traffic Mode, 49 simulation scenarios, 47 authentication, 48 manual, 21 movement model, plus the pipeline,
calibration, API and fusion suites.

### Bugs found and fixed

| # | Bug | How it was found | Fix |
|---|---|---|---|
| 1 | `angle_offset_deg` defaulted to 0.0 where 90 is correct — every scan point on the wrong side | reading the config against CLAUDE.md during the audit | default corrected; tests that check the transform pin it to 0 |
| 2 | Corrections lived only in the app, so the LCD and lamps would show raw once a calibration existed | reasoning about the display path | `$CAL` pushes the correction to the Pico, which applies the same piecewise rule |
| 3 | The rear sensor lit a side lamp, making the sides look swapped | bench observation 2026-11-29 | the rear is off the side lamps; `"off"` now means off at every level |
| 4 | Left/right labels inverted | cover test on three outputs 2026-11-29 | labels corrected in firmware and app together; pins untouched |
| 5 | A wrong-firmware mismatch silently rejected 60 % of packets and looked like two dead sensors | measured 8195 good against 12184 bad | the link now names it: "WRONG FIRMWARE: sensor 1 says R but should say L…" |
| 6 | A single WEAK frame wiped the whole median window, defeating the filter | introduced during Stage F work and caught by its own test | only a real loss of data clears the window |
| 7 | Two LCD layout bugs: fields off the bottom of the panel, and a frame counter that outgrew the width | caught by layout tests before any upload | layout fixed; `short_count` added |
| 8 | `_Result` carried no `rowcount`, so `delete_user` would have raised | writing the auth tests | `rowcount` carried through |
| 9 | A hardcoded default password in a public source file, against Phase 14 | reviewing the commit when the researcher asked | removed; the first password is now from an environment variable or generated into the data directory |

Two test-only faults were also fixed: a shared rate limiter leaking between tests, and an order-dependent
bootstrap test.

---

## L. Source code changes

### Created
`backend/timing.py`, `backend/scenarios.py`, `backend/auth.py`, `frontend/src/SignIn.tsx`,
`frontend/src/views/Manual.tsx`, `firmware/bench/bantay_tft_lamp_test.py` (preserved from Downloads),
`docs/manual/` (20 pages), `docs/AUDIT_1.3.0.md`, `docs/RESUME_1.3.0.md`, `docs/ACCEPTANCE_1.3.0.md`,
`docs/REPORT_1.3.0.md`, `docs/RELEASE_1.3.0.md`, `.env.example`, and the test files `test_timing.py`,
`test_sync.py`, `test_display.py`, `test_sound.py`, `test_auth.py`, `test_scenarios.py`, `test_manual.py`.

### Modified
`firmware/pico_rangefinders/main.py` (2.2 → 3.0), `backend/` — `app.py`, `engine.py`, `rangefinders.py`,
`config.py`, `db.py`, `fusion.py`, `alerting.py`, `indicators.py`, `vehicle.py`, `twin.py`;
`frontend/src/` — `App.tsx`, `api.ts`, `styles.css`, `views/Views.tsx`, `views/LiveScan.tsx`;
`bantay_server.py`, `run.py`, `build_app.ps1`, `desktop/package.json`, `requirements.txt`, `README.md`,
`CHANGELOG.md`, `CLAUDE.md`, `docs/HARDWARE.md`, and the existing test files.

### Removed
- `buzzer_on()` and the PWM buzzer from the firmware. The researcher confirmed no buzzer is wired, and the
  display backlight needs GP15. Audible warnings come from the PC, which is where they always came from.
- A duplicate Hardware-tab display card whose hardcoded text still read "PLANNED / NOT FUNCTIONAL" and
  "controller not identified", ignoring the real status.
- `BOOTSTRAP_PASSWORD` from `backend/auth.py` — see bug 9.
- `firmware/pico_rangefinders/Raspberry Pi Pico W.py` untracked (not deleted): a stale Thonny copy of v2.2
  sitting beside a 3.0 `main.py`, which is exactly the file someone would flash by accident.

Nothing else was deleted.

### Dependencies
Added: `argon2-cffi==25.1.0`, for Argon2id password hashing. Nothing else added, changed or removed. No
dependency was added for the Markdown renderer or anything else that could be done in under a hundred lines.

---

## M. GitHub release report

See `docs/RELEASE_1.3.0.md` for the published result, which is recorded only after it has been verified.

---

## N. Remaining work

### Needs the researcher at the bench
1. **Upload firmware 3.0 again.** The Pico is running the version from before the left/right correction and
   before the LCD work. Until then the lamps and the LCD show the old sides.
2. **Measure the lamp current**, against the ~12 mA per-pin recommendation. This is the one measurement
   standing between the lamps and an honest statement that they are within the pin's rating.
3. **Measure the LCD's current and the 3.3 V headroom** with the sensors, lamps and backlight all drawing.
4. **Run a calibration** on each range finder against a tape measure, at two or more distances. This is the
   only thing that can make the distances true.
5. **Measure the mounting geometry** and tick *I measured these on the real vehicle*.
6. **Label real objects**, and record real movement in the observations store. Until then no model can have a
   real-world score.

### Needs a human to look at it
7. Sign in to the web interface, and open it on a phone.
8. Watch a simulation scenario play.
9. Judge whether the new sound cadence is actually less annoying. Only a person can answer that.
10. Watch the radar page with live host data, which has never been seen.

### Deliberately not done
- **No road testing.** The brief forbids unnecessary dangerous tests with pedestrians or riders, and nothing
  about this release justifies one.
- **No new model.** There is still nothing real to train one on.
- **No performance improvement claimed.** No 1.2 baseline was captured, so there is nothing to compare.
