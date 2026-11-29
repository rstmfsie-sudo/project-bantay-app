# Version history

From the project's own git history and changelog. Every release's installer is kept in its own folder under
`app\installer\<version>\`, so an older one is never overwritten.

## PROJECT BANTAY 1.0 — baseline

YDLIDAR T-mini Plus acquisition, background modelling, DBSCAN clustering, Kalman tracking, rule-based and
Random Forest classification, an optional PointNet-style neural classifier, the digital twin, SQLite history,
recording and replay, and the Electron desktop app with a bundled Python server.

## PROJECT BANTAY 1.1 — 2026-11-28

- Four alert levels with hysteresis, N-of-M rise confirmation (CRITICAL immediate) and a release delay, plus
  optional per-side thresholds.
- Backend-scheduled audible warnings, so a beep never plays per sensor packet.
- The first Traffic Mode: holds repeats of stable non-critical sounds; CRITICAL never held.
- Optimization Mode, affecting the visualization budget only.
- The calibration workspace: per-sensor collection against measured references, offset and piecewise
  corrections, geometry fingerprinting, five calibration states, versioned profiles with export and import.
- Hardware control from the app; alert history with CSV export.
- Per-version installer folders.

## PROJECT BANTAY 1.2 — 2026-11-28

Theme: **detect → track → measure → analyze → warn.**

- **Left and right TF-Luna labels corrected** after a cover test. Pins unchanged.
- **Two 22 mm indicator lamps integrated.** All six channels lit on 2026-11-28; the current was not measured.
- **Closing speed** as a radial range rate with timestamp validation, gap and staleness checks, outlier
  rejection and target-change detection.
- **Object class, motion state and risk separated** into three outputs. Risk may exceed the measured level,
  may be UNKNOWN, and is never lower.
- **Traffic Mode redesigned** to hold repeats only while the scene is calm.
- **A PyTorch GRU movement model**, and the honest finding that it loses to the non-ML baseline, so it ships
  off.
- Field observations keeping measured, derived, seen and guessed in separate columns.
- 186 automated tests.

## PROJECT BANTAY 1.3.0 — in development

Final integration and stabilization. See `CHANGELOG.md` for the detail.

- **Stage A** — three clocks kept apart, `ticks_ms` wraparound handled, **five freshness states**, fusion
  that refuses an unaligned comparison instead of calling it a disagreement, a sensor diagnostics page, and
  the **`angle_offset_deg` fix** (it was 0.0 where 90 is correct, which was the most likely cause of the
  reported sensor disagreement).
- **Stage B** — the **ILI9341 LCD** in Pico firmware 3.0: four pages, dirty-region rendering, and a host-fed
  2-D radar. The buzzer removed, since none is wired, giving GP15 to the backlight.
- **Left and right corrected again** on 2026-11-29 from a cover test watched on three outputs at once:
  UART0 is LEFT, UART1 is RIGHT. No pin changed.
- **The rear sensor taken off the side lamps**, after it lit the left lamp from a wall behind the vehicle and
  made the sides look swapped.
- **Stage C** — a sound **cooldown** for an unchanged scene, urgency from rising risk, no overlapping beeps,
  and the five Traffic Mode scenarios tested end to end.
- **Stage D** — **browser and mobile access behind an Argon2id login**, with sessions, roles, CSRF, an
  authenticated WebSocket and a mobile layout. Local network access **off by default**.
- **Stage E** — **three repeatable scripted simulation scenarios** with controls and a timeline, and a
  dataset inspection that counts the real store rather than asserting what is in it.
- **Stage F** — this manual.

### Still true in 1.3.0

Zero human labels, zero calibration runs, the lamp current and the 3.3 V headroom unmeasured, and no physical
road testing. See [Known limitations](known-limitations.md).
