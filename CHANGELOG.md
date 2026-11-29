# Changelog

All versions of PROJECT B.A.N.T.A.Y. Each release keeps its own installer folder under
`app\installer\<version>\`, so an older installer is never replaced.

---

## PROJECT BANTAY 1.3.0 — 2026-11-30

Final integration and stabilization. Development branch `feature/project-bantay-1.3.0`. Nothing in this
section is released yet, and each stage is listed only once its own tests pass.

### Stage A — sensor accuracy and synchronization (Phases 5 and 6)

- **Fixed the mounting rotation.** `angle_offset_deg` defaulted to 0.0 while the researcher's confirmed value
  for this unit is 90. At 0 every scan point is rotated onto the wrong side of the vehicle, so a TF-Luna beam
  compared against the LiDAR lands on nothing and the two sensors look as though they disagree about
  everything. This is the most likely cause of the measurement problem that opened the 1.3.0 brief. The
  default is now 90 with the reason written next to it, and the installed app's saved config was corrected
  (its previous copy is kept as `config.json.bak-2026-11-29`).
- **New `backend/timing.py`.** Three clocks produce every measurement and they are now kept apart: the Pico's
  own `ticks_ms`, the host's receive time, and the wall clock used only for storage. `ticks_diff` follows
  MicroPython's signed-difference rule, so the RP2040 counter wrapping at 2**30 ms no longer looks like a
  12.4-day jump, and `PicoClock` accumulates differences instead of raw values.
- **Pico clock offset estimated, not assumed.** `host_t = pico_s + offset + delay` with a delay that is never
  negative, so the smallest `host_t - pico_s` in a bounded window is the best estimate of the offset. The
  spread over that window is reported as the timestamp's uncertainty rather than hidden. A `$BOOT` line or a
  reopened port resets the mapping, because the Pico's counter restarts.
- **Five freshness states**, as the brief names them: CURRENT, DELAYED, STALE, INVALID, DISCONNECTED, each
  with a reason the interface can show. A distance is shown only while it is CURRENT or DELAYED. The stale
  threshold stays at the 0.5 s that 1.0 to 1.2 used, so this release does not quietly change which readings
  count as live, and a test asserts that.
- **Lost packets counted per sensor.** A step of more than one in the firmware's own sequence number means
  that sensor's packets went missing, and the count is reported instead of smoothed over. The counter
  wrapping at 1000000 is not counted as a million lost packets.
- **Fusion now refuses an unaligned comparison.** Readings more than `fusion_max_dt_s` apart (0.12 s) get
  status `unaligned` and are not fused, because an object at 5 m/s moves further in that gap than the
  agreement tolerance, so the "disagreement" would really be the time difference. A genuine disagreement
  inside the time limit is still reported as a mismatch: fusion does not get to blame the clock. Nothing is
  interpolated, because interpolating a distance would invent a reading.
- **The LiDAR's own timestamp limit is reported.** `Scan.t` is when the revolution *completed*, so a point
  from the start of the sweep is up to one revolution older. Per-point sweep times are not implemented, and
  the revolution period is published as the timestamp's uncertainty rather than ignored.
- **New diagnostic page** (Hardware tab, and `GET /api/diagnostics`). Every clock, every sensor's raw and
  corrected reading, its three timestamps, its age, its freshness state, its beam direction in the plot frame
  and its mount in the vehicle frame, its gap to the current revolution, its lost packets, and the remaining
  per-side difference between the TF-Luna and the LiDAR. Nothing is averaged and nothing is reconciled: where
  two sensors say different things, both numbers appear, and a side where neither sensor reported is shown as
  exactly that rather than as a clear road.
- **Cross-sensor calibration** (Phase 6C). A new `cross` run collects a TF-Luna's raw readings and, at the
  same time, the nearest LiDAR point inside that sensor's own beam cone from that sensor's own origin
  (`fusion.beam_range`). Both sensors' statistics, the beam direction, both mount frames, the time gap and
  the difference are stored side by side in their own column; neither value is adjusted to match the other.
- **Honesty fixes in the installed app's config.** `ind_electrical_verified` was `true` although the lamp
  current has never been measured, and `motion_model_enabled` was `true` although the non-ML baseline scores
  higher. Both are back to `false`, so the app reports the electrical check as PENDING again.
- Measurement uncertainty is reported as None with a reason until a calibration run exists. No figure is
  copied out of a datasheet.
- 68 new tests for timing, freshness and alignment, plus 9 for the diagnostics and cross-sensor endpoints.

### Stage B — the ILI9341 display and the Pico firmware (Phases 2, 4, 7)

**Pico firmware 3.0.** The buzzer is gone and GP15 is the display backlight. The researcher confirmed on
2026-11-29 that no buzzer is wired to that pin, which settles the GP15 conflict that 1.2 recorded as
blocking: the backlight and a piezo could not both own it. Audible warnings are produced by the PC app,
which is where they have always come from in practice.

**The display is driven from the bench script that actually worked**, `firmware/bench/bantay_tft_lamp_test.py`.
Its pins, SPI1 at 40 MHz, MADCTL `0x36 = 0x08` for portrait and BGR, and its initialization sequence are
reproduced, and tests assert that the firmware has not drifted from it. Two ordering rules out of that script
are now written down and tested, because breaking either takes hardware away:

- `SPI(1, ...)` is created with no `miso=` and **before UART1**, because SPI1's RX can land on GP8, which is
  UART1's TX for the LEFT TF-Luna.
- `rst`, `dc`, `cs` and `bl` are constructed **after** `SPI(1, ...)`, because SPI1's default RX pin is GP12,
  which is the display's RESET.

**Four pages**, rotating every 6 seconds since the touch pins are not connected and no touch controls are
offered: MAIN, RADAR, PROXIMITY and STATUS. A measured level of WARNING or worse pins the PROXIMITY page,
because rotating away from a live warning would be the one moment the screen is useless. The app can select a
page from the Hardware tab or `POST /api/display/page`.

**The radar page is real 2-D data, and it is honest about whose data it is.** The YDLIDAR is a single-plane
360° 2-D scanner connected to the PC, not to the Pico, so the app sends one nearest range per angular sector
(36 sectors, 10°, 2 Hz by default) over the existing link and the firmware plots those. A sector with no
measured return is sent as `0` and nothing is drawn there: no point is interpolated, carried over from a
neighbour or invented. Without a fresh frame the page says **NO HOST DATA** and draws nothing at all, and it
labels its own 10° coarseness on screen.

**The display can never cost a reading.** Redraws are capped at 5 Hz and only the fields whose text or colour
changed are written; static labels and the radar rings are drawn once per page entry; radar points are erased
individually rather than by repainting the screen. Every drawing call is guarded, an error is counted and
published in a new `$LCD` line, and after five consecutive errors the backlight goes down, the display is
given up on and the sensor loop carries on untouched. The sensor UARTs hold 512 bytes, about 560 ms of frames
at 20 Hz, so a redraw cannot lose one.

**Nothing the app sends can change a warning.** The three new commands — `$PAGE`, `$ST` and `$RAD` — are
display-only, and the firmware ignores them for every lamp, LED and level decision; those still come from the
Pico's own TF-Luna readings, so the warning outputs keep working with the PC unplugged. A test asserts it.
Each command declares the firmware it needs (2.2 for `$TEST`, 3.0 for the rest), and the continuous display
feed writes quietly: an absent Pico or old firmware returns False instead of raising or filling the log.

**Honest status.** The app no longer calls the display PLANNED. It reports it as implemented in firmware 3.0,
quotes the bench run as the evidence for the pins and settings, and keeps `verified: false` with the reason:
the combined firmware that drives the display *and* three sensors *and* two lamps at once has never been run
on the Pico, because the only unit is the researcher's and the flash is theirs to perform.

**Still not measured:** the panel's current, the backlight's current, and the headroom left on the Pico's
3.3 V regulator with the three sensors and both lamps also drawing. The bench run shows the arrangement
starts; it does not show what margin is left.

- 56 new display tests, plus 8 for the radar feed and the display endpoints. All 11 pure functions of the
  tested sensor path in firmware 2.2 are **byte-identical** in 3.0, asserted by an AST comparison against
  `firmware/pico_backup/main_v2.2_2026-11-29.py`; only `buzzer_on` was removed.
- Two layout bugs found by the tests and fixed before any upload: fields that ran off the bottom of the
  320 px panel, and a frame counter that outgrew the 240 px width after a few hours at 20 Hz.

### Stage B bench results and the rear-lamp fix (2026-11-29)

**PHYSICAL BENCH TEST OF FIRMWARE 3.0 — PASSED, in part.** The researcher uploaded 3.0 and observed: the
panel lit with upright, legible text and correct colours; the four pages rotated on their own; and all three
TF-Luna sensors and both indicator lamps kept working while the display was drawing. The app confirmed the
Pico reporting firmware **3.0**, the link connected, 8074 lines good against 165 bad (2 %, against 63 % bad
under the mismatched 2.1), and all three sensors reading `OK`. **The left sensor on GP8/9 survived**, which
is the evidence that creating SPI1 before UART1 does not steal it.

**NOT verified:** that the on-screen distances track the sensors, and the radar page, which had no host data
because the LiDAR was disconnected and the running app was still the installed 1.2.0 build. The panel's
current and the 3.3 V headroom with everything drawing remain unmeasured.

**Bug found on the bench: the rear sensor was lighting a side lamp.** The rear TF-Luna sat 0.45 m from a
wall. Through 1.2 the rear could *raise* either side lamp, and a rear CRITICAL was forced onto both lamps so
that it could never be hidden. So the LEFT lamp went red while the display correctly showed the left side
clear at 2.80 m — and because the right sensor was the genuinely close one at 0.13 m, the pair read as though
the two sides were wired to the wrong lamps.

**The rear is now off the side lamps.** `ind_rear_mode` defaults to `"off"`, and `"off"` now means off at
every level, CRITICAL included. The two lamps exist to answer *which side*, and a rear warning on them
answers it wrongly. The rear warning is not lost: it is still on the display's MAIN and PROXIMITY pages, on
the Pico's GP20 status LED, which uses the overall level, in the app's own alert level and in the audible
warning. Setting `ind_rear_mode` to `"both"` or `"alternate"` puts it back on both lamps deliberately.

This reverses a 1.2 decision, and the test that asserted the old behaviour now asserts the new one with the
reason written next to it. A regression test reproduces the exact bench reading — right 0.13 m, left 2.80 m,
rear 0.45 m — and requires the left lamp to be GREEN.

**The lamps are driven by the Pico, not by the app**, so this fix only takes effect once firmware 3.0 is
uploaded again. Changing the app's setting alone does not change what the lamps do.

### Left and right corrected again, from a three-output cover test (2026-11-29)

**PHYSICAL COVER TEST.** With firmware 3.0 running, the researcher covered the sensor **physically on the
right** and watched three outputs at once: the shell showed the **left** lines change, the lamp **physically
on the left** lit, and the **left** value on the display changed. So the sensor reporting as `L` is the one
mounted on the right.

**The id-to-side binding is now UART0 (GP16/17) = LEFT and UART1 (GP8/9) = RIGHT.** This reverses the
2026-11-28 correction, which had been made from a single output. The 2026-11-29 test agreed across three
independent outputs, so it wins.

**No pin, peripheral or wire changed.** Only the side label bound to each sensor id moved, in both places at
once, as the brief requires: `firmware/pico_rangefinders/main.py` `SENSORS` and `backend/rangefinders.py`
`SENSORS`. A test asserts the two tables are equal and that every sensor's interface and pins are unchanged
from firmware 2.2, and `parse_line` still rejects any reading whose id and side disagree. The Hardware tab's
pin column was wrong in the same direction and is fixed.

The `$TFL` fixture helper in the tests now looks the side up from `rangefinders.SENSORS` instead of
hard-coding it, so this class of breakage cannot recur the next time the bench says otherwise.

### A wrong-firmware mismatch is now named instead of looking like two dead sensors

This failure has cost two bench sessions. The id-to-side table lives in both the firmware and the app, and
`parse_line` rightly refuses a reading whose two halves disagree - but it refused them **silently**, so a
Pico running a build from before the last left/right correction looked exactly like two dead sensors, while
its own lamps and display carried on using the old sides. On 2026-11-29 the live link read 8195 good lines
against **12184 rejected**, with left and right both OFFLINE and only the rear working.

The link now recognises that specific case and says so where the researcher looks: *WRONG FIRMWARE: sensor 1
says R but should say L... Re-upload firmware/pico_rangefinders/main.py with Thonny.* It is logged once per
sensor rather than per line, reported in `side_mismatches`, and cleared when the port is reopened so a
re-upload is believed. A corrupt line is still counted as a bad line and is never blamed on the firmware
version.

### Stage C — sound cadence, Traffic Mode scenarios, closing speed (Phases 8, 9, 11)

**The sound stops nagging about an unchanged scene.** A level that has held the same value on the same sides
for `alert_cooldown_s` (8 s) has its repeat interval multiplied by `alert_cooldown_factor` and capped by
`alert_cooldown_max_ms`. Repeats become **rarer, never silent**, so a standing hazard is still audible. This
is separate from Traffic Mode, which the researcher switches on by hand: the cooldown always applies, which
is what makes the default behaviour less tiring.

Four things reset it immediately: a level change, an escalation, CRITICAL, and **a new side at the same
level** — a second object is a new situation and must not inherit the first one's quiet.

**Rising risk speeds the sound up, and can only speed it up.** When risk is higher than the measured level —
an object closing at a WARNING distance — the faster of the two cadences is used. Risk still cannot change a
measured level or invent CRITICAL; it is allowed to shorten an interval and nothing else. Switchable with
`alert_risk_urgency`.

**Two beeps never overlap.** The next one waits for the current beep plus `alert_min_gap_ms` (60 ms), small
enough that it cannot meaningfully delay an escalation. The reason string now says which rule is in force,
so a quiet system can always be explained: *"WARNING · risk DANGER"*, *"slowed: scene unchanged"*, *"waiting
for the previous beep to finish"*, *"held by Traffic Mode"*.

**What the quiet may never do**, each with its own test: silence a CRITICAL, enter a cooldown at CRITICAL,
lower a measured level, or change anything but the `enabled` flag when muted. Muting leaves the measured
level, the risk output, the lamps, the display and the alert history exactly as they were.

**The five Traffic Mode scenarios from the brief are now tested end to end** through the real `AlertState`,
not in pieces: a pedestrian walking past a stopped vehicle, a stopped vehicle at a stable distance, a vehicle
approaching from one side, passing a parked car, and a pedestrian entering the path. Each asserts both halves
— that the repeats stop, and that the measurement, the level and the reported distance are untouched by the
quiet. A sixth test runs every motion state at CRITICAL distance and requires the sound in all of them.

**Closing speed (Phase 11) needed no new code.** `backend/motion.py` already refuses an estimate across a
target change, a gap, a stale window, a non-advancing clock or a noisy fit, and already withholds a time to
collision unless the object is actually closing. Rather than pad the stage, three end-to-end tests were added
for the clause the brief words most strongly: a new target never inherits the previous object's closing
speed, no TTC is shown across a target change, and once the window refills the estimate describes the **new**
target, including the opposite sign when the newcomer is receding.

- 23 new sound and scenario tests, 3 new closing-speed tests.
- The audio test button the brief asks for already existed in `useAlertSound`; the Live view now also shows
  the interval actually in use and why it differs from the configured one.

### LCD polish, measurement filtering, and the cleanup the researcher asked for (2026-11-29)

**An opening message.** The panel now opens with *PROJECT BANTAY / Never Ride Blind / v3.0*, centred by
computation rather than hard-coded coordinates, and held for 2.5 s by **deferring the first page paint**
rather than sleeping - the sensors, lamps and serial stream run normally underneath it. At scale 2 the 8x8
font fits 15 characters across 240 px and the tagline is 16, so the tagline takes scale 1; shortening it to
15 characters would make it large.

**The weird readings, diagnosed and fixed.** The Pico was displaying the single newest frame, and raw TF-Luna
output jitters by centimetres, so the figure flickered and one corrupt frame could move it by metres. It now
shows and judges the **median of the last 5 valid frames**, about 250 ms at 20 Hz. A median is one of the
samples, so every number on screen was really measured; nothing is smoothed, averaged or predicted. The lamps
use the same median, so the screen and the lamps cannot disagree. A single WEAK frame is skipped rather than
clearing the window - only a real loss of data (STALE, NODATA, BADFRAMES) empties it, and then the display
shows "--.-- m" rather than an old distance.

**A bug caught before it bit: calibration never reached the Pico.** Corrections lived only in the app, so the
first calibration run would have left the LCD and lamps showing raw centimetres while the app showed
corrected ones. The app now pushes its correction down with `$CAL` as whole-centimetre (raw, reference)
pairs, the Pico applies the same piecewise-linear rule as `backend/calibration.correct` - tested equal to
within 0.5 cm, far inside the sensor's tolerance - holds the nearest offset outside the calibrated span
instead of extrapolating, and reports back how many points it holds so a push can be seen to have arrived.

**Units on every distance.** "4.18 m" on the large proximity figure and on the overview, "--.-- m" where
there is no reading.

**What accuracy this does and does not buy.** Two decimals is the sensor's resolution, not its precision:
Benewake give the TF-Luna as plus or minus 6 cm from 0.2 to 3 m. A median removes outliers; it cannot remove
a systematic offset, and only a calibration run can. The calibration store still holds **zero runs**, so no
reading in this project has been checked against a measured reference.

**Cleanup.** The Hardware tab held a duplicate display card with hardcoded text still reading *PLANNED / NOT
FUNCTIONAL* and *controller not identified*, which ignored the real status; it is gone, and the card that
remains is called the LCD. README.md still described the display as a planned component with no driver, and
now describes what it does along with its limits. The one bug introduced during this work - a single WEAK
frame wiping the whole median window, which defeated the filter - was found and fixed with two regression
tests.

### Stage D - browser and mobile access, with a login (Phases 13 and 14)

**The app can now be used from a phone, and it is OFF by default.** The server still binds `127.0.0.1`
until `web_lan_enabled` is turned on, so nothing is reachable from the network until the researcher chooses
it; a test asserts that default. Turning it on binds `0.0.0.0` and takes effect on the next start, which the
setting says. **Nothing here opens a firewall port or touches a router**, and the app never exposes itself to
the internet. The Hardware tab and the sign-in screen show the exact addresses to type on a phone.

**Authentication.** New `backend/auth.py`: Argon2id password hashing (`argon2-cffi`, now a pinned
dependency, with a stdlib scrypt fallback so a build without the wheel still stores a memory-hard hash),
server-side sessions with both a lifetime and an idle timeout, per-account **and** per-address rate limiting,
and the two roles the brief names - ADMINISTRATOR and MONITORING USER.

A password exists only as a hash: there is no clear-text column, no endpoint returns one, and none is written
to the log or a URL. The first account comes from `BANTAY_INITIAL_ADMIN_PASSWORD`, falling back to the
brief's bootstrap value, and is marked as needing a change: **every route except the password change and
logout is refused until it has been replaced**, including the WebSocket.

**One guard, not one per route.** A single middleware decides who may reach what, so a route added later
cannot be left unprotected by accident. It enforces the session, the forced password change, the role split -
a MONITORING USER may read and may change nothing - and a per-session CSRF token on every state-changing
request, which a cross-site page cannot read because the cookie is HttpOnly.

**The WebSocket is not a side door.** It requires the same session and closes with 4401 or 4403 rather than
streaming to a stranger.

**What the login does NOT protect**, listed in `auth.summary()`, shown on the sign-in screen before anyone
signs in, and asserted by tests so it cannot quietly disappear: HTTPS is not configured, so on a LAN the
password and the cookie travel in clear; there is no password reset, no second factor, and no account
lockout; anyone already on the network can reach the login page while LAN access is on; and none of this has
had an independent security review. A working login form is not security, and the app says so.

**No lockout, deliberately.** Rate-limit attempts expire on their own and a correct password clears the
window. A permanent lockout would let a stranger take the researcher's own vehicle monitor away from them.

**Mobile layout.** Under 820 px the sidebar becomes a horizontal strip of icons above the content, the big
numbers grow rather than shrink, wide tables scroll sideways instead of being squeezed, and inputs use a
16 px font so iOS does not zoom on focus.

**`.env.example`** is committed as a template with placeholders only - it deliberately does not repeat even
the bootstrap value - while `.env` and `.env.*` are gitignored.

- 42 new authentication tests, most of them negative: what a signed-out client, a monitoring user, a stale
  token and an unchanged bootstrap password must not be able to do.
- Two bugs fixed on the way: `_Result` carried no `rowcount`, so `delete_user` would have raised; and the
  process-wide rate limiter leaked between tests, which was a test-isolation fault rather than a product one.

### Stage E - three repeatable simulation scenarios, and what the data actually supports (Phases 15, 10)

**Three scripted scenarios**, in a new `backend/scenarios.py`, replacing random traffic with something a
result can be compared against. Every object's position is a closed-form function of the scenario's own
clock, so the same scenario at the same time always produces the same scene; two runners stepped side by
side are asserted to agree frame for frame.

1. **Urban stop-and-go** - the vehicle stopped, a car parked ahead-right at a fixed 2.4 m, a pedestrian
   walking the left side at a normal pace, then a motorcycle closing from behind and passing. Built so that
   nothing should nag: the distances are real and unchanging.
2. **Approaching vehicle from each side** - right, then left, then rear, each closing from far out to inside
   the danger threshold, so distances fall and closing speed rises and the warning has to escalate on the
   correct side.
3. **Pedestrian crossing and a possible path conflict** - parallel, then across the front, then a stop, then
   a step back. The point is genuine ambiguity: the app should say UNCERTAIN rather than predict.

**Controls**: start, pause, resume, reset, restart, stop, scenario selection, and a speed multiplier from
0.25x to 4x. The runner keeps its own clock rather than reading the wall clock, so a pause is exact to the
millisecond and a 2x run is the same scenario, not a different one. A finished scenario does not resume; it
has to be restarted, which is explicit.

**A timeline** per scenario, with the events that have passed marked. The timeline describes what the
**script** is doing, never what the app detected - that is the thing being judged against it.

**It cannot touch live data.** A scenario renders only while the source is Simulation; load one with the
source set to real hardware and the state says `rendering: false` and why. A running scenario replaces the
random traffic entirely rather than mixing with it, because mixing would destroy the repeatability that is
the whole point. Every view carries `SIMULATION - NOT REAL HARDWARE DATA`.

**The scenarios are tested against their own descriptions**, not just for mechanics: that the parked car
never moves, that the pedestrian walks parallel at a believable pace, that the right side closes
monotonically, that the crossing pedestrian genuinely stops and then reverses, and that no script ever puts
a pedestrian inside the vehicle body. A scenario whose summary did not match its script would be worse than
no scenario, because it would be quoted in a report.

**Phase 10, answered from the live database rather than from memory.** New `/api/dataset/inspection` counts
what is actually in the store and derives its verdict from that count. On this machine today: **6544
detections and 220 alerts, but 0 samples, 0 observations, 0 calibration runs, 0 corrections and no labels of
any kind.** All three models are present on disk.

So the verdict the endpoint returns is that there are **no human labels at all**, every model in the project
is trained on digital-twin data, none of their scores is a real-world figure, and no further modelling
changes that. It also reports what would change the answer - labelling real objects, recording real
movement in the observations store, and calibrating so the distances the labels sit on are themselves
checked. No new model was trained, because there is still nothing real to train one on.

- 49 scenario tests, 7 new API tests for the simulation and the inspection.

### Stage F - the offline manual (Phase 16)

**20 pages, about 12,000 words, in `docs/manual/`**, covering every topic the brief lists. Several of the
suggested files are consolidated where splitting them would have produced stubs: pin configuration, power
and safety and connecting the sensors all live in `hardware-setup.md`, and the security guide lives with
browser and mobile access, because that is where the reader will be when the question arises.

**Readable three ways**, and none of them needs the internet:

- **Help / User Manual** in the app, with a page list, full-text search across every page with match counts
  and snippets, and working internal links.
- As Markdown in `docs/manual/`, which is the way in when the reason you need the manual is that you cannot
  sign in.
- `GET /api/manual` returns the whole thing in one response - about 70 kB - which is what lets the search
  work with no round trip per page.

The renderer in the interface is about 90 lines and handles exactly what the manual uses: headings, tables,
lists, fenced code, links, bold and rules. A Markdown dependency would have been tens of kilobytes to support
syntax the manual never contains, and the text is escaped before any of it, so a page cannot inject markup.

Reading order follows the index's own contents table rather than the alphabet.

**The manual is tested against the code, which is the part that matters.** 48 tests assert that every
internal link resolves, that every page the index lists exists and every page is reachable from it, that no
page is a stub, that no page needs the internet, and that every topic the brief names has a home. Then the
honesty assertions, because a manual is the document a reader quotes:

- it says the lamp current has **never been measured** and states the ~12 mA per-pin limit,
- it says there are **no human labels** and that no model's score is a real-world figure,
- it says the distances are **uncalibrated**, with zero runs, and states the sensor's own ±6 cm,
- it says **no road testing has been performed**,
- it calls the system a **research prototype and not a certified safety device**, on the index as well as in
  the limitations,
- it says the LiDAR is **2-D and single-plane**, that closing speed is a **range rate**, that the vehicle's
  own movement is **unknown**, that **a working login form is not security**, that **no data is not a clear
  road**, and that **simulation is not validation**,
- the LCD page separates what was verified on the bench from what was not,
- and the version history covers 1.0 to 1.3.0 with no release that does not exist.

The manual is bundled into the packaged server, so an installed copy carries its own documentation.

### Stage G - benchmarks, acceptance, the report, and two fixes found on the installed build

**Measured performance**, 300 cycles each on one machine with no LiDAR attached: alert cycle **0.045 ms**,
vehicle monitor **0.0068 ms**, closing speed **0.0033 ms**, lamp plan **0.0035 ms**, resident memory
**148 MB**. The alert loop runs every 100 ms, so it uses about **0.045 %** of its budget.

**No performance improvement is claimed.** The brief says not to claim one without benchmarks, and no 1.2
baseline was captured before the work, so there is nothing to compare against.

**`docs/ACCEPTANCE_1.3.0.md`** marks every Phase 21 criterion as PASS (observed), SOFTWARE (automated tests
only) or **INCOMPLETE**, with the evidence beside each. Nothing is ticked because the code exists.

**`docs/REPORT_1.3.0.md`** answers Phase 22 A-N, including the nine bugs found and how each was found.

#### The app would not open, and that was a regression from Stage D

`desktop/main.js` health-checked `/api/status` and accepted only a `200`. Stage D put every `/api` route
behind the login, so that endpoint returns `401` without a session: `up()` returned false forever, the shell
decided the server was down, spawned a second one onto a port already taken, that child exited, and
`server.on("exit", () => app.quit())` quit the app. **The window was never created and nothing was shown.**

It now checks `/api/auth/state`, which is in the backend's `PUBLIC` list for exactly this. A new test reads
`main.js`, extracts the health-check path and asserts it is public, asserts the check still demands a `200`
rather than accepting any reply, and asserts every `PUBLIC` path really answers without a session.

#### The rear TF-Luna and the LiDAR appeared not to correspond

Four separate real effects, none of them a bug, but the interface gave no way to tell them apart - which
made it look like one:

1. **Background absorption.** The per-side LiDAR figure uses foreground points only, and anything still for
   `background_absorb_s` is absorbed and stops counting. A TF-Luna has no background model and keeps
   measuring. A stationary rear target therefore gives a TF-Luna reading and nothing at all from the LiDAR.
2. **One scan plane.** The LiDAR sees a single slice at `mount_height_m`; a low target is invisible to it.
3. **Uncalibrated geometry.** Both sensors are converted to a clearance from the vehicle body using the
   mounting values, so an error in those numbers **appears as a disagreement between the sensors**.
4. **Different footprints.** A ~2 degree beam against the nearest foreground point in a 90 degree sector.

The diagnostics page now reports **`lidar_beam_m`** per sensor - what the LiDAR sees along *that sensor's
own beam, from its own origin, background included* - plus `beam_delta_m`. That is the figure actually
comparable with the TF-Luna reading. It also explains which case applies rather than leaving it to be
inferred, and the frames block states plainly that the geometry is UNCALIBRATED and why that looks like a
sensor disagreement. Four regression tests reproduce the researcher's own case.

- 538 tests passing.

### Still outstanding after 1.3.0

All seven stages are complete. What remains is physical, and belongs to the researcher:

- **Upload firmware 3.0 again.** The Pico is running the build from before the left/right correction and
  before the LCD work. `firmware/pico_backup/` keeps 2.2 and 2.1.
- **Measure the lamp current** against the RP2040's ~12 mA per-pin recommendation.
- **Measure the LCD's current and the 3.3 V headroom** with the sensors, lamps and backlight drawing.
- **Run a calibration** against measured distances. The store holds zero runs, so every distance is raw.
- **Measure the mounting geometry** and tick *I measured these on the real vehicle*. Until then a geometry
  error is indistinguishable from a sensor disagreement.
- **Label real objects.** There are none, so no model has a real-world score.
- Open the web interface in a browser and on a phone; watch a scenario play; see the radar page with live
  data; and judge whether the new sound cadence is actually less annoying.
- **No physical road testing has been performed.**

See `docs/ACCEPTANCE_1.3.0.md` for the criterion-by-criterion result.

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
