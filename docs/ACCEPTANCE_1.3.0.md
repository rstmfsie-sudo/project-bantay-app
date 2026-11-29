# PROJECT BANTAY 1.3.0 — release acceptance

Checked 2026-11-30 against the criteria in the 1.3.0 brief, Phase 21.

**Nothing here is ticked because the code exists.** An item is ticked only if it was actually observed, and
the evidence column says how. Where it could not be verified it is marked **INCOMPLETE**, which is the
answer the brief asks for rather than an optimistic tick.

Legend: **PASS** observed · **SOFTWARE** automated tests only, no hardware · **INCOMPLETE** not verified.

## Hardware

| Criterion | Result | Evidence |
|---|---|---|
| Pico W operates | **PASS** | firmware 3.0 reported, 8074 good lines, 2026-11-29 |
| RIGHT TF-Luna operates | **PASS** | live reading, cover test 2026-11-29 |
| LEFT TF-Luna operates | **PASS** | live reading, cover test 2026-11-29 |
| REAR TF-Luna operates | **PASS** | live reading 2.77 m, 2026-11-29 |
| LCD operates | **PASS, in part** | panel lit, text upright, colours correct, pages rotated, 2026-11-29. On-screen distances tracking the sensors: **INCOMPLETE** |
| LEFT indicator operates | **PASS** | all three channels lit 2026-11-28 |
| RIGHT indicator operates | **PASS** | all three channels lit 2026-11-28 |
| Startup and shutdown are safe | **SOFTWARE** | firmware holds every lamp, LED and the backlight low on entry and in a `finally`; asserted by test |
| Lamp current within the ~12 mA per-pin recommendation | **INCOMPLETE** | **never measured.** The app reports the electrical check as PENDING |
| 3.3 V headroom with the LCD, sensors and lamps drawing | **INCOMPLETE** | never measured |

## Measurements

| Criterion | Result | Evidence |
|---|---|---|
| Timestamps are available | **PASS** | Pico `ticks_ms` + host receive time, both reported per reading |
| Freshness is handled | **SOFTWARE** | five states, 36 tests; a distance is shown only while CURRENT or DELAYED |
| Coordinates are consistent | **SOFTWARE** | vehicle↔plot round-trip asserted; `angle_offset_deg` = 90 |
| Calibration workflow operates | **SOFTWARE** | collection, statistics, piecewise correction, five states, profiles, all tested |
| Cross-sensor comparisons are meaningful | **SOFTWARE** | same origin, same beam, same moment; refused when >120 ms apart |
| Sensor disagreements are visible | **PASS** | the diagnostics page shows both numbers per side, nothing averaged |
| Stale readings are not presented as current | **SOFTWARE** | asserted directly |
| **Readings checked against a measured reference** | **INCOMPLETE** | **zero calibration runs.** Every distance is raw |
| Mounting geometry measured | **INCOMPLETE** | configurable defaults; `geometry_calibrated` is false |

## Live monitoring

| Criterion | Result | Evidence |
|---|---|---|
| LCD shows real 2-D scan information | **INCOMPLETE** | the radar page has never had live host data; the app that can send it was only just installed |
| Application displays live measurements | **PASS** | observed 2026-11-29 |
| LEFT and RIGHT correctly identified | **PASS** | cover test on three outputs at once, 2026-11-29 |
| REAR data correctly identified | **PASS** | observed |
| Live and simulated data are separated | **SOFTWARE** | a scenario renders only under Simulation; simulated frames never enter the dataset or Data History |

## Warnings

| Criterion | Result | Evidence |
|---|---|---|
| LEFT lamp follows LEFT TF-Luna | **SOFTWARE** | strict correspondence asserted; the rear can no longer raise it. **Needs a firmware re-upload to observe** |
| RIGHT lamp follows RIGHT TF-Luna | **SOFTWARE** | as above |
| Rear warning pattern works | **SOFTWARE** | the rear is deliberately OFF the side lamps; it reaches the LCD, the GP20 status LED, the app level and the sound |
| Sound is less repetitive | **SOFTWARE** | cooldown, 23 tests. **Whether it is actually less annoying is a human judgement and has not been made** |
| CRITICAL overrides lower-priority states | **SOFTWARE** | asserted across every motion state, every mode and muted |

## Application

| Criterion | Result | Evidence |
|---|---|---|
| Desktop application works | **PASS** | installed build verified 2026-11-29 |
| Browser application works | **SOFTWARE** | tsc and production build clean, 47 auth tests. **Not opened in a browser** |
| Mobile browser works | **INCOMPLETE** | responsive CSS written, **never loaded on a phone** |
| Real-time synchronization works | **PASS** | WebSocket observed; now requires a session |
| Authentication works | **SOFTWARE** | 47 tests including the negative cases. **No human has signed in** |
| Reconnection works | **PASS** | observed across disconnects 2026-11-29 |

## Features

| Criterion | Result | Evidence |
|---|---|---|
| Traffic Mode works | **SOFTWARE** | five named scenarios tested end to end |
| Existing ML functions preserved | **PASS** | all three models load; torch bundled in the installer |
| Simulation has three scenarios | **SOFTWARE** | 49 tests, including each scenario against its own description |
| Calibration remains usable | **SOFTWARE** | unchanged from 1.1 plus the cross-sensor check |
| Optimization Mode works | **PASS** | unchanged from 1.1 |
| Historical data remains intact | **PASS** | 6544 detections and 220 alerts survived every upgrade |

## Documentation

| Criterion | Result | Evidence |
|---|---|---|
| User manual exists | **PASS** | 20 pages, ~12,000 words, `docs/manual/` |
| Hardware guide exists | **PASS** | `hardware-setup.md`, every pin |
| Calibration guide exists | **PASS** | `calibration-guide.md` |
| Troubleshooting guide exists | **PASS** | `troubleshooting.md`, every failure the brief lists |
| Browser/mobile guide exists | **PASS** | `browser-and-mobile-guide.md`, including what the login does not protect |
| Manual available offline | **PASS** | served by the app itself; 48 tests, one asserting no page needs the internet |

## Release

| Criterion | Result | Evidence |
|---|---|---|
| Tests completed | **PASS** | 531 automated tests, all passing |
| No known critical regression | **PASS** | see `docs/REPORT_1.3.0.md` for every bug found and fixed |
| Build succeeds | **PASS** | installer built and installed |
| Release notes exist | **PASS** | `docs/RELEASE_1.3.0.md` |
| Git history intact | **PASS** | nothing rewritten, nothing force-pushed, no historical tag moved |
| Pushed to the correct repository | see the release notes | |
| Tag present | see the release notes | |
| GitHub release verified | see the release notes | |

## The honest summary

The **software** is complete and tested. The **hardware integration is partly verified**: the sensors, the
lamps and the display have each been seen working, but four things have never been measured or observed, and
each one blocks a claim:

1. The lamp current, against the ~12 mA per-pin recommendation.
2. The LCD panel's current and the 3.3 V headroom with everything drawing.
3. Any reading against a reference distance — the calibration store is empty.
4. Real object labels — there are none, so no model has a real-world score.

And **no physical road testing has been performed.** This is a research prototype, not a certified safety
device.
