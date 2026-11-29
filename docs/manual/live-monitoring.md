# Live monitoring

## Telling real data from everything else

The app will not let these be confused, and neither should you.

| Source | How it appears |
|---|---|
| **Real sensors** | normal view, source *serial* |
| **Recorded** | a **REPLAY · recorded data** chip in the title bar |
| **Simulated** | a **SIMULATION — NOT REAL HARDWARE DATA** banner, and twin-trained results labelled *ML (digital twin)* |

Simulated scans never enter the live view, the real dataset or Data History. A simulation scenario will not
even render unless the source is set to Simulation, so it cannot overwrite a live measurement.

## The pages

- **Overview** — everything at a glance.
- **Live Scan** — the raw 360° scan, the background model, clusters and tracks.
- **Vehicle** — the four sides, with distance, previous distance, closing speed, movement, time to collision,
  object class and track. This is the page to watch while driving.
- **Object Detection** and **Tracking** — what the clustering and the Kalman tracker are doing.
- **Hardware** — every device, the diagnostics, the LCD and the lamps.

## Reading a side

Each side shows up to five different things. They are deliberately separate:

| Field | Means |
|---|---|
| Distance | the nearest measured clearance from the vehicle body |
| Level | SAFE / WARNING / DANGER / CRITICAL, from the distance alone |
| Closing speed | how fast the range is shrinking. A **range rate**, not a velocity |
| Movement | stationary, approaching, receding, passing, parallel, crossing, uncertain |
| Risk | may be higher than the level, may be UNKNOWN, never lower |

### "No data" is not "clear"

A side with no valid measurement reads **no data** and is never drawn as SAFE. It means no sensor reported
that side — the sensor may be missing, stale or returning an unusable reading. An actually clear road reads
SAFE.

### Freshness

Every reading carries one of five states:

| State | Means |
|---|---|
| CURRENT | measured within the last sample interval |
| DELAYED | a real measurement, older than one interval |
| STALE | too old to stand for the situation now — **not shown as a distance** |
| INVALID | the sensor reported, but with no usable distance |
| DISCONNECTED | no link to that sensor |

Only CURRENT and DELAYED readings are shown as distances.

## Time to collision

Shown only when the object is actually closing, the data is fresh, and the geometry makes it meaningful.
Otherwise it reads **UNAVAILABLE**, which is a real answer and not a failure.

## The diagnostics page

**Hardware → Sensor diagnostics** is the page for "why do these two sensors disagree?". It shows every
clock, each sensor's raw *and* corrected reading, its three timestamps, its age and freshness, where its beam
points, its lost packets, and the remaining difference per side between the range finder and the LiDAR.

Nothing on it is averaged. Where two sensors say different things, both numbers appear. A difference is not
automatically an error: the two sensors have different origins, fields of view and sample times, and the
mounting geometry is uncalibrated until you measure it.
