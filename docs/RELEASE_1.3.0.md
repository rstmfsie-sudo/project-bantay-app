# PROJECT BANTAY 1.3.0

Release description for the GitHub release on tag `v1.3.0`. Attach
`app\installer\1.3.0\PROJECT-BANTAY-Setup-1.3.0.exe`: it is too large for git.

---

1.2 could tell you how far away something was and whether it was getting closer. **1.3.0 is about making
those numbers trustworthy, and about putting them where you can actually see them** — on a display on the
vehicle, on your phone, and in a manual that admits what has not been proven.

## The bug that mattered most

`angle_offset_deg` defaulted to **0.0** where **90** is correct on this unit — in the code *and* in the
installed app's saved config. At 0 the entire LiDAR frame is rotated, so every scan point lands on the wrong
side of the vehicle and a TF-Luna beam compared against it hits nothing at all. That is almost certainly the
cause of the "the measurements look wrong and the sensors do not agree" problem that opened this release.

## Measurement and synchronization

**Three clocks are now kept apart** instead of treating the host's receive time as the moment of measurement:
the Pico's own `ticks_ms`, the host receive time, and the wall clock used only for storage. The RP2040
counter wraps at 2³⁰ ms, which a naive subtraction reads as a −12.4-day jump; that is handled with
MicroPython's own signed-difference rule. The Pico-to-host offset is estimated with a one-way minimum
filter, since this link cannot do a round trip, and the spread of that window is **published as the
timestamp's uncertainty** rather than hidden.

**Five freshness states** — CURRENT, DELAYED, STALE, INVALID, DISCONNECTED — each with a reason. A distance
is shown only while CURRENT or DELAYED. The stale threshold stays at the 0.5 s of 1.0–1.2, asserted by a
test, so this release does not quietly change which readings count as live.

**Fusion refuses an unaligned comparison** instead of calling it a disagreement. Readings more than 120 ms
apart are not compared, because an object at 5 m/s moves further than the agreement tolerance in that time.
A real disagreement inside the limit is still reported as a mismatch: fusion does not get to blame the clock.
Nothing is interpolated to make two sensors agree.

**A sensor diagnostics page** built to answer one question — why do these two sensors disagree? Every clock,
each sensor's raw *and* corrected reading, its three timestamps, its age and freshness, its beam direction,
its lost packets, and the remaining per-side difference. Nothing averaged; where two sensors disagree, both
numbers appear.

**Cross-sensor calibration**: a run collects a range finder's raw readings and, at the same moment, the
nearest LiDAR point inside that sensor's own beam cone from its own origin. Both sets of statistics are
stored side by side and **neither value is adjusted to match the other**.

## The 2.4-inch LCD, in Pico firmware 3.0

Four pages — overview, a real 2-D radar, a proximity monitor and system status — rotating every 6 seconds,
with a WARNING or worse pinning the proximity page. Built from the bench script that actually worked on this
panel, down to the two ordering rules that will take hardware away if broken: SPI1 before UART1, and the
control pins after `SPI()`.

**The radar page is honest about whose data it is.** The Pico has no LiDAR, so the app sends 36 sectors of
10°, twice a second. An empty sector is sent as zero and nothing is drawn there. Without a fresh frame the
page says **NO HOST DATA**.

**A display fault never stops measurement.** Every draw is guarded; after five consecutive errors the
backlight drops and the sensor loop carries on untouched.

**The buzzer is gone.** GP15 was a PWM piezo pin through 2.x, and no buzzer is wired to this unit, so GP15
belongs to the backlight. Audible warnings come from the PC, which is where they always came from.

## Readings you can believe a little more

The Pico now shows and judges the **median of the last 5 valid frames**, so one corrupt frame can no longer
move a lamp or jump the figure on screen by metres. A median is one of the samples, so what you see was
really measured — nothing is smoothed or predicted. Distances carry their unit: `4.18 m`.

The app's calibration is **pushed down to the Pico**, so the display and the lamps use the same corrected
distance the app does. Without that they would have shown raw centimetres the moment a calibration existed.

## Left and right, settled

A cover test on 2026-11-29, run with the display and both lamps working so three outputs could be watched at
once, showed that **UART0 (GP16/17) is LEFT and UART1 (GP8/9) is RIGHT**. This reverses a correction made on
2026-11-28 from a single output. **No pin changed**, and a test now asserts that every sensor's interface and
pin string is identical to firmware 2.2, so the record shows a relabelling rather than a rewiring.

## The rear is off the side lamps

On the bench the rear sensor sat 0.45 m from a wall, which lit the **left** lamp red while the left side was
genuinely clear at 2.80 m. Since the right sensor was the close one, the two lamps read exactly as though
they were wired to the wrong sensors.

The two lamps exist to answer *which side*, and a rear warning on them answers it wrongly, so the rear no
longer drives them — and `"off"` now means off at every level, CRITICAL included, reversing a 1.2 rule. The
rear warning still reaches the display, the GP20 status LED, the app's level and the sound.

## Sound that stops nagging

A level holding the **same value on the same sides** for 8 seconds has its repeat interval multiplied and
capped: repeats become rarer, never silent. A level change, an escalation, CRITICAL, or **a new side at the
same level** all reset it at once, because a second object is a new situation.

Rising risk may now **shorten** the interval and only shorten it. Two beeps never overlap. The interface says
which rule is in force, so a quiet system is always explainable.

None of it can silence a CRITICAL, lower a measured level, or change anything but the sound when muted —
each asserted by its own test.

## Browser and mobile access, behind a real login

The app can be used from a phone, and **it is off by default**: the server binds `127.0.0.1` until you turn
local network access on and restart. Nothing in the app opens a firewall port or configures a router, and it
never exposes itself to the internet.

Argon2id password hashing, server-side sessions with a lifetime and an idle timeout, rate limiting per
account and per address, two roles (a monitoring user can watch and change nothing), CSRF on state-changing
requests, and an authenticated WebSocket. One middleware enforces all of it, so a route added later is
protected by default. **There is no default password in the source**: the first one comes from an environment
variable or is generated into the data directory, and must be changed before anything else works.

**What this login does not protect** is listed on the sign-in screen before anyone signs in, and tests assert
the list stays there: no HTTPS, so on a LAN the password and cookie travel in clear; no password reset; no
second factor; no lockout; anyone already on the network reaches the login page; and no independent security
review. A working login form is not security.

## Three repeatable simulation scenarios

Urban stop-and-go, an approaching vehicle on each side, and a pedestrian crossing into a possible path
conflict. Every object follows a script, so the same scenario at the same time always produces the same
scene and two runs can be compared. Start, pause, resume, reset, restart, 0.25×–4×, and a timeline that
describes **what the script is doing, not what the app detected**.

A scenario renders only while the source is Simulation and replaces the random traffic rather than mixing
with it, so it can never overwrite a live measurement.

## A 20-page offline manual

`docs/manual/`, about 12,000 words, readable in the app under **Help / User Manual** with full-text search,
as Markdown on disk, or through `GET /api/manual`. Bundled into the installer, so an installed copy carries
its own documentation. Nothing in it needs the internet.

48 tests assert that its links resolve and that **it states the same unverified facts the application does**.

## Machine learning: nothing new, for a reason

The store holds 6544 detections and **0 labelled objects, 0 field observations and 0 movement labels**. A new
`/api/dataset/inspection` counts that live and derives its verdict from the count: every model here is
trained on digital-twin data, **none of their scores is a real-world figure**, and no further modelling
changes that. The movement GRU still loses to the non-ML baseline even on simulated data (≈81 % against
≈99 %), so it ships off and the app says so.

No new model was trained, because there is still nothing real to train one on.

## Measured performance

300 cycles each, on one machine, with no LiDAR attached: alert cycle **0.045 ms**, vehicle monitor
**0.0068 ms**, closing speed **0.0033 ms**, lamp plan **0.0035 ms**, resident memory **148 MB**. The alert
loop runs every 100 ms, so it uses about 0.045 % of its budget.

**No improvement is claimed.** No 1.2 baseline was captured before the work, so there is nothing to compare
against; these are the measured 1.3.0 figures and nothing more.

## Hardware compatibility

| Device | Status |
|---|---|
| YDLIDAR T-mini Plus (model 151, CP2102) | working, as in 1.0–1.2 |
| TF-Luna **left** · UART0 GP16/17 (pins 21/22) | working; side label settled 2026-11-29 |
| TF-Luna **right** · UART1 GP8/9 (pins 11/12) | working; side label settled 2026-11-29 |
| TF-Luna rear · I2C0 GP4/5 @ 0x10 (pins 6/7) | working |
| Raspberry Pi Pico W | working; **firmware 3.0 is required and must be uploaded with Thonny** |
| Left indicator lamp (GP0/1/2) | all three channels light; **current not measured** |
| Right indicator lamp (GP3/6/7) | all three channels light; **current not measured** |
| 2.4" ILI9341 LCD, 240×320 | lights and draws; **panel current and 3.3 V headroom not measured** |

## Known limitations

- **This is a research prototype, not a certified safety device.** It does not replace rider awareness,
  mirrors or any other safety equipment. Its thresholds are configurable research values.
- **No physical road testing has been performed.**
- **Zero calibration runs.** Every distance is raw. The TF-Luna is specified at ±6 cm from 0.2 to 3 m, and
  two decimals on screen is resolution, not accuracy.
- **Mounting geometry is uncalibrated** until measured on the vehicle.
- **The lamp current, the LCD's current and the 3.3 V headroom have never been measured.**
- **No human labels exist**, so no model has a real-world score.
- The LiDAR is **2-D and single-plane**: anything above or below that plane is invisible to it.
- Closing speed from a range finder is a **radial range rate**, not an object's velocity.
- The vehicle's own movement is **UNKNOWN**: there is no GPS, encoder, IMU or speed input.
- The LCD is only partly verified: the panel lights and the pages rotate, but the on-screen distances
  tracking the sensors and the radar page with live data have not been seen.
- The web interface is a local-network login, not hardening. No HTTPS, no independent security review.
- Nobody has signed in through a browser, and the mobile layout has never been loaded on a phone.

See `docs/ACCEPTANCE_1.3.0.md` for the criterion-by-criterion result and `docs/REPORT_1.3.0.md` for the full
development report.

## Install

1. Download `PROJECT-BANTAY-Setup-1.3.0.exe`.
2. Run it. It installs for the current user, no admin rights. It is not code-signed, so SmartScreen may
   warn: **More info → Run anyway**.
3. Launch **PROJECT B.A.N.T.A.Y.**
4. **Sign in and change the password.** Username `admin`. The password comes from
   `BANTAY_INITIAL_ADMIN_PASSWORD`, or was generated into `first-password.txt` in
   `%LOCALAPPDATA%\BANTAY LiDAR\`. The app refuses every other page until you have replaced it.
5. **Upload firmware 3.0** to the Pico: Thonny → File → Save as → Raspberry Pi Pico → `main.py`, from
   `firmware/pico_rangefinders/main.py`. Close the app first; it holds the port.

Your data stays in `%LOCALAPPDATA%\BANTAY LiDAR` across upgrades. Each version keeps its own installer
folder under `app\installer\<version>\`.

## Run from source

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m pip install torch --index-url https://download.pytorch.org/whl/cpu   # optional
cd frontend; npm install; npm run build
start.bat
```

Tests: `.venv\Scripts\python -m pytest tests` — **531 tests, all passing** in this release.
