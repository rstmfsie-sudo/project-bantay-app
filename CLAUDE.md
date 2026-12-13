# PROJECT B.A.N.T.A.Y.: project rules

## Every change must reach the desktop app
The user runs the INSTALLED Electron app from the desktop/Start-menu icon "PROJECT B.A.N.T.A.Y."
(`C:\Users\hp\OneDrive\Desktop\newPROJECTBANTAY\PROJECT BANTAY\PROJECT BANTAY.exe`). It is NOT
under `%LOCALAPPDATA%\Programs\`, which this file claimed until 2026-11-29: the NSIS installer reuses
the directory it recorded on an earlier install, and the real location was read back from the running
process. Note that this path is inside OneDrive, so every reinstall re-syncs about 285 MB. Electron (`desktop/`) starts the bundled Python server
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
  **Power moved off the Pico on 2026-12-12**: red now takes 5 V from an **HW-131** supply module, and black
  goes to **Pico GND pin 38** so the two share a ground. The scan DATA still reaches the PC through the
  CP2102 adapter, so the app is unchanged - `port` is `"auto"` and finds it. The firmware has no LiDAR
  code and needs none.
  **Yellow (the LiDAR's RX) is on GP20 and green (its TX) on GP21, and firmware 3.2 drives them.** Yellow
  is an input, so the earlier warning about two outputs clashing on GP20 was wrong and is withdrawn.
  GP20 WAS the status LED; 3.2 gives the pin to UART1's TX and drops the LED. See the 3.2 entry below.
  **GP20/GP21 is UART1's alternate mapping**, the same peripheral as the right TF-Luna on GP8/GP9, so
  only one of the two can hold it - which is why 3.2 moved that sensor to PIO. The directions are fixed
  in silicon: GP20 is TX-only and GP21 is RX-only, so `UART(1, tx=Pin(21))` raises
  `ValueError: bad TX pin` and yellow and green cannot be swapped in software, only at the jumpers.
  **A whole day was lost to a dead rail, and the record is kept so it is not repeated.** Several earlier
  entries here claimed GP20/GP21 "cannot carry the LiDAR at all", that green was open, and that GP21 was
  fed by a stray TF-Luna. **All of that is withdrawn.** The wiring was correct throughout. What actually
  happened: the three TF-Lunas take their 5 V from the HW-131 rail, that rail lost its input when the
  overheating 12 V adapter was pulled, and the sensors went silent together - which read as a broken
  sensor, a broken wire and a broken PIO program in turn. The lesson: **when several independent things
  fail at once, check the shared rail before testing any of them.**
  The installed config held `port: "COM5"` - the Pico - so the LiDAR thread fought the rangefinder
  thread with `PermissionError(13)` every two seconds. Reset to `"auto"` on 2026-12-13
  (`config.json.bak-2026-12-13`), and `LidarDriver.pick_port` now **refuses** a configured port whose
  VID is the Pico's `0x2E8A` instead of opening it. `rf_port: "COM5"` is correct and stays.
  **THE LIDAR NOW WORKS ON THE PICO, measured 2026-12-13.** `lidar_capture.py` read 39311 bytes in 3 s:
  13104 B/s, 329 packets, **zero bad checksums**. 110 packets/s x 40 samples / 6 Hz = **731 points per
  revolution**, which is T-mini Plus spec, so 13104 B/s is CORRECT - the `~1.1 KB per 50 ms` figure in
  docs/HARDWARE.md is for 12 Hz, and any claim that 13 kB/s is "thin" is withdrawn.
  What it took, in order: yellow on GP20 and green on GP21 (both proven; the motor spun from `A5 60` on
  GP20, twice), and **5 V that can hold 300-400 mA**. The 12 V router adapter into the HW-131 cooked its
  AMS1117 - `(12 - 5) V x 0.4 A = 2.8 W` - and the stream died after ~700 ms every time. Pico **pin 40
  (VBUS)** fixed it. A 9 V battery cannot do this either: ~1.7 ohm internal resistance, so ~1 V sag at
  0.6 A, the same 2.4 W of regulator heat, and 20-30 minutes of runtime.
  **THE THREE TF-LUNAS RUN OFF THE HW-131 5 V RAIL.** When the 12 V adapter came out, all three went
  silent at once - that is what sent the GP9 investigation down a dead end, and the PIO receiver was
  never at fault. Their rail must be powered independently of the LiDAR's.
  **The status LED on GP20 is gone from firmware 3.2.** `Pin(20, Pin.OUT)` and UART1 TX cannot share a
  pin. The LED soldered there now flickers when a command goes out; that is cosmetic. GP18/GP19 and both
  22 mm lamps are unaffected. **GP8 is now free**, so SPI1's old GP8 hazard is gone and only GP12 (RESET)
  remains.
- Mounting rotation: `angle_offset_deg = 90` makes the sensor's front point up on screen (user-confirmed fix).

- A Raspberry Pi Pico W (COM5, MicroPython 1.29) holds firmware from `firmware/pico_rangefinders/main.py`.
  The three range finders are **TF-Luna**. The pins were confirmed from the program on the Pico:
  - **Left: UART0, GP16/17** (pins 21/22).
  - **Right: UART1, GP8/9** (pins 11/12).
  - Rear: I2C0, GP4/5 (pins 6/7), address 0x10. Sensor ground: pin 23.
  All three answered in a live test on 2026-11-27. **THE PINS HAVE NEVER CHANGED.**
  The left/right labels have been set twice and the **2026-11-29 result above is the current one**. A cover
  test on 2026-11-28 concluded UART0 = RIGHT. A second cover test on 2026-11-29, run on firmware 3.0 with the
  display and both lamps working, contradicted it: covering the sensor **physically on the right** moved the
  `L` channel - the left reading changed, the left lamp lit and the left value on the display changed. Three
  independent outputs agreed, against one output in the earlier test, so UART0 is LEFT and UART1 is RIGHT.
  `firmware SENSORS` and `backend/rangefinders.py SENSORS` must stay equal; a test asserts it, and
  `parse_line` rejects readings whose id and side disagree. If a future cover test disagrees again, change
  only these labels - never a pin.
  Firmware v2.2 adds the indicator lamps and is the first version that reads USB input, for
  `$TEST,<channel>,<0|1>` only. **The Pico still ran v2.1 as of 2026-11-28**, and v2.1 sends the OLD side
  labels, so the 1.2 app rejects its left and right readings as an id/position mismatch and only the rear
  sensor works. Uploading `firmware/pico_rangefinders/main.py` again fixes that; check `rangefinders.firmware`
  reads 2.2. The original program is in
  firmware/pico_backup/. Do not change the wiring.
- Two **22 mm metal indicator lamps** (3-6 V) are soldered: left RED GP0 / YELLOW GP1 / GREEN GP2 (ground pin
  3), right RED GP3 / YELLOW GP6 / GREEN GP7 (ground pin 8). **LEFT YELLOW (GP1) DID NOT LIGHT ON
  2026-12-12** and is undiagnosed: lamp, lead or pin, nobody has checked which. On **2026-12-13 the left
  lamp's GREEN (GP2) failed too**, came back, and went again. Two channels of one lamp failing together
  point at what they share - most likely its **ground lead on pin 3** - rather than at two separate
  faults; left RED (GP0) was never reported failing, which argues for the lead, not the pin. It tracked
  the session's power changes, but the lamps run off Pico GPIO on USB power and NOT off the HW-131 rail,
  so sag is the weaker explanation. Still unchecked. **Do not record the left lamp as working.**
  **All six channels were lit on 2026-11-28** by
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

## Version 1.3.0 facts (in development)
- Branch `feature/project-bantay-1.3.0`. Audit and staged plan: `docs/AUDIT_1.3.0.md`.
- `angle_offset_deg` now defaults to **90** in `backend/config.py`, the value confirmed on this unit. It was
  0.0 through 1.2, including in the installed app's saved config, which rotated every scan point onto the
  wrong side and is the most likely cause of the reported LiDAR/TF-Luna disagreement. Tests that check the
  scan transform itself pin it back to 0.
- The verified ILI9341 + lamp bench reference is `firmware/bench/bantay_tft_lamp_test.py`. Its two
  non-obvious requirements: create `SPI(1, ...)` with **no `miso=`** and construct `rst`/`dc`/`cs`/`bl`
  **after** it, because SPI1's default RX pin can claim GP12 (RESET) and GP8 (UART1 TX). `Pin.DRIVE_3` is a
  12 mA drive *setting*, not a measurement of lamp current.
- Three clocks are kept apart (`backend/timing.py`): the Pico's `ticks_ms` (wraps at 2**30), the host receive
  time, and the wall clock. Freshness has five states; a distance is shown only while CURRENT or DELAYED.
- Fusion refuses a comparison more than `fusion_max_dt_s` apart (status `unaligned`) instead of calling it a
  disagreement. Nothing is ever interpolated to make two sensors agree.
- The installed app's config had `ind_electrical_verified` and `motion_model_enabled` set to true, both
  unjustified. Reset to false on 2026-11-29; the old file is `config.json.bak-2026-11-29`. The lamp current
  is still unmeasured, so the electrical check stays PENDING.
- Backup of the 1.2 state (app data, models, firmware, bench reference):
  `..\bantay-backup-2026-11-29-v1.2\`.
- **Pico firmware 3.0** adds the ILI9341 display and removes the buzzer. The researcher confirmed on
  2026-11-29 that **no buzzer is wired**, so GP15 is the display backlight. Audible warnings come from the PC.
  The Pico still ran 2.2 as of 2026-11-29: upload `firmware/pico_rangefinders/main.py` with Thonny and check
  that the Hardware tab reports firmware 3.0. `firmware/pico_backup/` keeps 2.2 and 2.1.
- Display pins, 40 MHz and the init sequence are reproduced from the bench script and asserted by tests.
  **Never reorder the display setup**: `SPI(1, ...)` before UART1 (SPI1 RX can take GP8 = UART1 TX, the
  LEFT sensor) and the control pins after `SPI(1, ...)` (SPI1 default RX is GP12 = RESET).
- **Pico firmware 3.1 (2026-12-02) is LANDSCAPE, and RGB since 2026-12-12.** The researcher rotated the
  panel on the real unit, so the firmware is `TFT_W, TFT_H = 320, 240`, against the bench script's portrait
  240x320 / `0x08`. `TFT_MADCTL` is **`0xA0`**, not the `0xA8` 3.1 first shipped: both `0x08` and `0xA8`
  set the BGR bit, **this glass is RGB-wired**, and that bit traded red and blue in everything drawn. A
  three-colour test on the panel (`firmware/bench/lcd_colour_check.py`) gave blue-green-red at `0xA8` and
  red-green-blue at `0xA0`. Green is symmetric under that swap, which is why the 2026-11-29 bench run was
  recorded as showing "correct colours" when it was not - **that claim is withdrawn**; the run still proves
  the panel lights, draws and keeps the sensors alive. Only the MADCTL byte and the two extents diverge
  from the bench; no pin and no bus setting changed, `TFT_BENCH_MADCTL` records the old byte, and four
  tests keep the split visible. The bench script is a record of what was
  physically run and is **never edited**. 3.1 also draws the BANTAY mark on the opening screen
  (`logo_rects()`, geometry from `frontend/public/logo.svg`'s 256-unit viewBox) and relaid all four pages
  with a title strip, cyan accents and a level bar per sensor. `page_chrome()` is decoration drawn once per
  page change and **must never contain a level colour** - a test asserts it, because frozen chrome showing a
  level is how a screen starts lying. The 3.0 bench run proved the panel lights and draws; **nobody has seen
  the 3.1 landscape layout on the panel**, and `display_state()` says so.
- Three host-to-Pico commands are display-only and can never change a lamp, an LED or a level: `$PAGE`, `$ST`
  and `$RAD`. The Pico computes warnings from its own TF-Luna readings so they survive the PC being unplugged.
- The Pico has no LiDAR. Its radar page draws only `$RAD` sectors the app sends (36 sectors, 10°, 2 Hz) and
  says NO HOST DATA when none is fresh. A sector with no return is 0 and nothing is drawn there.
- **Firmware 3.0 passed a physical bench test on 2026-11-29**: the panel lit with upright text, the pages
  rotated, and all three sensors and both lamps kept working while it drew. Its colours were NOT correct,
  though they were recorded as such; see the MADCTL note above. The app saw
  firmware 3.0, 8074 good lines against 165 bad, and all three sensors `OK` - including the LEFT sensor on
  GP8/9, which proves the SPI1-before-UART1 order does not steal it. `lcd_verified` is True because of that
  run. Still NOT verified: the on-screen distances tracking the sensors, the radar page with live data, and
  the panel current and 3.3 V headroom, which are **unmeasured**.
- **Pico firmware 3.2 (2026-12-13) adds the YDLIDAR and moves the RIGHT TF-Luna to PIO.** UART1 goes to
  the LiDAR on GP20/GP21, that peripheral's only legal mapping, so the right sensor reads through a PIO
  software UART. **ITS PIN DID NOT CHANGE: still GP9.** PIO was measured before any firmware was touched:
  9045 bytes in 10 s, 1005 good frames, 100/s, zero bad checksums, and 9045 / 9 = 1005 exactly, so not
  one byte was dropped. The scan reaches the PC as `$LID,<seq>,<base64>` lines on the Pico's existing USB
  link - base64 because that channel is newline-delimited ASCII and a raw `0x0A` inside a packet would
  split a frame. A relay benchmark moved all 39301 bytes using 22% of the time.
  **The Pico never parses the scan**; `backend/ydlidar.py` validates every checksum and splits
  revolutions, so there is one parser in the project and a test asserts the firmware holds no second one.
  `lidar_via_pico` is **False by default**, and a relayed scan is dropped before the pipeline unless it is
  on, so nothing in the app changes until the researcher asks for it. **It was set to `true` in the
  INSTALLED config on 2026-12-13** (`config.json.bak-2026-12-13b`); the repository default stays False
  because the direct-USB adapter is still the supported architecture for anyone else. A config change
  needs no rebuild and no restart - the engine reads it on every relayed scan - so the ONLY step left is
  to **upload `firmware/pico_rangefinders/main.py` with Thonny** and check the Hardware tab reports 3.2.
  **NOBODY HAS RUN 3.2 ON THE PANEL OR SEEN THE APP RECEIVE A $LID LINE.** 3.1 is archived as
  `firmware/pico_backup/main_v3.1_2026-12-13.py`.
- **The rear sensor no longer drives the side lamps.** `ind_rear_mode` defaults to `"off"` and `"off"` now
  means off at every level including CRITICAL, reversing a 1.2 rule. On the bench a rear reading at 0.45 m
  lit the LEFT lamp while the left side was clear at 2.80 m, which read as the sides being swapped. The rear
  warning still reaches the display pages, the GP20 status LED, the app level and the sound. The LAMPS ARE
  DRIVEN BY THE FIRMWARE, so this needs a re-upload to take effect.

## Version 1.3.0: the web interface
- Every `/api` route and the WebSocket need a session. One middleware in `backend/app.py` (`guard`) enforces
  the session, the forced bootstrap-password change, the role split and the CSRF token, so a new route is
  protected by default. Do not add per-route auth checks; extend `PUBLIC` / `DURING_MUST_CHANGE` instead.
- Tests sign in through `tests/conftest.py` `sign_in(client)`, which also clears the shared rate limiters.
  **Never add a flag that disables authentication** - the tests would stop exercising the guard.
- `web_lan_enabled` is False, so the server binds `127.0.0.1`. True binds `0.0.0.0` and needs a restart.
  Never open a firewall port, configure a router or expose the app to the internet; ask first.
- Passwords: Argon2id via `argon2-cffi`, stdlib scrypt fallback. A password is stored only as a hash and is
  never logged, returned or put in a URL. `BANTAY_INITIAL_ADMIN_PASSWORD` seeds the first account, which is
  forced to change it. `.env` is gitignored; `.env.example` holds placeholders only.
- `auth.summary()` lists what the login does NOT cover and is shown in the interface. Keep it honest: if a
  gap is closed, move the line; do not delete it silently.
