# Data management

## Where everything lives

```
%LOCALAPPDATA%\BANTAY LiDAR\
    bantay.db          detections, alerts, labels, calibration runs, corrections,
                       profiles, field observations, accounts
    config.json        every setting
    models\            trained models and their metadata
    recordings\        raw recorded revolutions (.jsonl)
    datasets\          built training sets
    bantay.log         the application log, rotated
```

Running from source uses `data\` inside the project instead. Point `BANTAY_DATA` at a scratch directory for
experiments, and keep synthetic or test scans out of both real folders.

**Rebuilding and reinstalling never touches this folder.**

## What is in the database

| Table | Holds |
|---|---|
| `detections` | one row per tracked object per log interval |
| `alerts` | every change of the overall level |
| `samples` | **your** object labels |
| `observations` | field observations, with measured / derived / seen / guessed kept apart |
| `calib_runs` | calibration and field-test runs, including every raw reading |
| `corrections` | the active correction per sensor |
| `profiles` | versioned settings snapshots |
| `users` | accounts, passwords only ever as hashes |

## The separation that matters

In `observations`, four kinds of information have their own columns and are never mixed:

- `measured_*` — what the sensors reported. **Cannot be edited afterwards.**
- `derived_*` — what the app computed.
- `actual_*` — what **you** saw. The ground truth.
- `model_*` — what a model predicted. **Not** ground truth.

The same discipline applies to calibration: raw measurements are never modified, and a correction is a
separate layer on top.

## Exporting

CSV export is on the Data History, alerts, calibration runs and observations views. Everything is plain text
and plain SQLite — nothing is locked in.

## Recording and replaying

Turn recording on under Hardware and every raw revolution is written to `recordings\`. Replay one later to
label objects from it, or to re-run a change against the same real data.

A replayed session is marked **REPLAY · recorded data** and is never recorded again, so replaying a file
twice does not duplicate rows.

## Backing up

Copy the whole `BANTAY LiDAR` folder while the app is **closed**. That is the backup: database, settings,
models, recordings and labels.

Do this before an upgrade if you have labelled anything or run a calibration. Those are the parts that cannot
be regenerated.

## Retention

`retention_days` under Settings trims old detections. Labels, calibration runs, observations and profiles are
not trimmed — they are the parts you cannot get back.

## What must never be committed to git

The data folder, `.env`, any real password, token or key, and any recording or export containing data you
would not publish. `.env.example` is the committed template and holds placeholders only.
