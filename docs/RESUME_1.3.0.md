# PROJECT BANTAY 1.3.0 — where we stopped, and how to pick it up

Written 2026-11-29. Resuming Monday. Read this first; `docs/AUDIT_1.3.0.md` has the full plan and
`CHANGELOG.md` has what each stage actually did.

## State

| | |
|---|---|
| Branch | `feature/project-bantay-1.3.0` |
| Head | `2a495f5` |
| Working tree | clean — everything is committed |
| Tests | **483 passing**, `tsc --noEmit` clean, `npm run build` clean |
| Pushed to GitHub | **nothing from 1.3.0.** 15 commits are local only; the remote is still at `1372aee` |
| Tags | `v1.0.0` `v1.1.0` `v1.2.0` on the remote. No `v1.3.0` tag yet, by design |
| Installed app | the **1.3.0 build from 13:05**, which predates Stages C, D and E |
| Pico firmware | **3.0**, but uploaded before the left/right correction and before the LCD work |

## Stages: four done, three to go

| Stage | Phases | State |
|---|---|---|
| A | 5, 6 | **done** — timestamps, five freshness states, aligned fusion, the 90° mounting fix, cross-sensor calibration |
| B | 2, 4, 7 | **done** — ILI9341 in firmware 3.0, four pages, host-fed 2-D radar. Bench-tested in part |
| C | 8, 9, 11 | **done** — sound cooldown, risk urgency, no overlapping beeps, five Traffic Mode scenarios end to end |
| D | 13, 14 | **done** — Argon2id login, sessions, roles, CSRF, authenticated WebSocket, mobile layout. LAN **off** by default |
| E | 15, 10 | **done** — three scripted repeatable scenarios with controls and a timeline; dataset inspection |
| **F** | 16 | **next** — the offline manual: `docs/manual/`, ~24 pages, plus a searchable offline doc site reachable from Help |
| G | 12, 17–19, 21, 22 | benchmarks with before/after numbers, the full test matrix, the acceptance checklist, the final report, then tag and publish |

## Start here on Monday

Stage F needs no hardware and no rebuild. It is the largest remaining piece of writing.

## Decisions waiting on the researcher

1. **Squash the unpushed 1.3.0 commits before publishing?** Commit `eb51f2a` contains
   `BOOTSTRAP_PASSWORD = "RSTMF123"` in its diff. `75d5c08` removed it and no tracked file contains it now,
   but the line is still in that commit's history. It has **never been pushed**, so GitHub has not seen it.
   Squashing would erase it entirely; not squashing publishes a history showing the line added and removed.
   Either is defensible. Nothing will be rewritten without an explicit instruction.
2. **The install lives inside OneDrive**: `C:\Users\hp\OneDrive\Desktop\newPROJECTBANTAY\PROJECT BANTAY\`,
   not under `%LOCALAPPDATA%\Programs\`. The NSIS installer reuses a remembered directory. Every reinstall
   re-syncs about 285 MB to the cloud. Moving it is the researcher's call.
3. **Push the 1.3.0 branch to GitHub now, or at the release?** Nothing is pushed. The brief authorises the
   push once the release criteria pass, which is Stage G. Pushing the branch earlier would be a safety net
   against losing the machine; it is not required.

## Pending on the hardware, for the researcher

None of these block Stage F.

- **Re-upload the firmware.** `firmware/pico_rangefinders/main.py` now has the opening message, the
  5-frame median, units on every distance, and the `$CAL` calibration push. The Pico is running the version
  from before all of that. Thonny → File → Save as → Raspberry Pi Pico → `main.py`. Do **not** open the
  Pico's copy and save it locally; that direction overwrote the local file once already. Ignore
  `Raspberry Pi Pico W.py` in that folder, which is a stale v2.2 copy.
- **Rebuild and reinstall** to get Stages C, D and E into the installed app:
  `powershell -ExecutionPolicy Bypass -File build_app.ps1`, then
  `& "app\installer\1.3.0\PROJECT-BANTAY-Setup-1.3.0.exe" /S`. Takes about 20 minutes.
  On first launch it will ask you to sign in and immediately change the password: that is intended.
  There is **no default password in the source** any more. If `BANTAY_INITIAL_ADMIN_PASSWORD` is unset the
  app generates one and writes it to `first-password.txt` in `%LOCALAPPDATA%\BANTAY LiDAR\`, then deletes
  that file once you change it.
- **Never measured, and still blocking honest claims:** the lamp current against the RP2040's ~12 mA
  per-pin recommendation; the LCD panel's current and the 3.3 V headroom with all three sensors and both
  lamps drawing; and **any reading against a reference distance** — the calibration store holds zero runs,
  which is the only reason the TF-Luna numbers cannot be called accurate.
- **Never checked on the hardware:** that the corrected left/right labels now match the lamps and the LCD;
  that the left lamp stays green while only the rear is close; the radar page with live host data; and
  whether the new sound cadence is actually less annoying, which only you can judge.
- **No human labels exist.** 6544 detections and 220 alerts in the store, but 0 samples, 0 observations and
  0 labels of any kind. Every model is twin-trained and none of their scores is a real-world figure. That
  will not change until real objects are labelled.

## What has and has not been verified

Everything in Stages A, C, D and E is software-verified only: tests, a typecheck and a production build.
Stage B's display had a partial physical test on 2026-11-29 — the panel lit with upright text and correct
colours, the pages rotated, and all three sensors and both lamps kept working while it drew. The on-screen
distances tracking the sensors, and the radar page with live data, have never been seen.
