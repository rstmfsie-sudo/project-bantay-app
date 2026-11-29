"""Per-object fusion: a TF-Luna beam that lands on a tracked LiDAR object gives that object a precise range.

The LiDAR sees every object but its range is a cluster-box estimate; a TF-Luna sees only along its beam but its
distance is accurate. If a beam crosses a track's box we compare the two distances along the beam:
  agree (within fusion_tol_m)  -> status "confirmed", range_fused = LiDAR range shifted by the measured difference
  disagree                     -> status "mismatch" (TF-Luna sees something else); the LiDAR range is left alone
  too far apart in time        -> status "unaligned"; nothing is fused and the reason is reported
Mounting geometry is UNCALIBRATED by default, so agreement is only as good as the measured mounting values.

TIMING. The two sensors never sample the same instant: a revolution takes ~165 ms at 6 Hz and the TF-Luna
stream arrives at ~20 Hz. Beyond `fusion_max_dt_s` the readings are not compared at all, because an object at
5 m/s moves further in that gap than `fusion_tol_m` and the "disagreement" would really be the time
difference. One honest limit remains: `Scan.t` is the time the revolution COMPLETED, so a point measured at
the start of the sweep is up to one revolution older than that. Per-point sweep times are not implemented, so
the revolution period is reported as the LiDAR timestamp's uncertainty instead of being silently ignored.
"""
from __future__ import annotations

import math

from . import timing

PAD_M = 0.10          # box padding: cluster boxes are tight and the TF-Luna beam has a ~2 deg field of view


def beam_hit(origin, angle_deg, box, pad=PAD_M):
    """Distance along a ray (plot frame) to where it enters box [xmin, ymin, xmax, ymax], or None if it misses."""
    a = math.radians(angle_deg)
    d = (math.cos(a), math.sin(a))
    lo = [box[0] - pad, box[1] - pad]
    hi = [box[2] + pad, box[3] + pad]
    t0, t1 = 0.0, math.inf
    for i in (0, 1):
        if abs(d[i]) < 1e-9:
            if not lo[i] <= origin[i] <= hi[i]:
                return None
            continue
        ta, tb = (lo[i] - origin[i]) / d[i], (hi[i] - origin[i]) / d[i]
        t0, t1 = max(t0, min(ta, tb)), min(t1, max(ta, tb))
        if t0 > t1:
            return None
    return t0


def beam_range(points, origin, angle_deg, half_width_deg=2.0, max_m=12.0):
    """Nearest LiDAR point lying inside a TF-Luna's beam cone, as a distance from that sensor's face.

    This is what the LiDAR would report if it were looking where the TF-Luna looks, which is what a
    cross-sensor check needs: the same direction, from the same origin, at the same moment. It SELECTS a
    measured point; it does not fit, smooth or interpolate one.

    `points` is the frame's [x, y, kind] list in the plot frame. Every point is considered, background
    included, because a calibration target is deliberately stationary and would be absorbed as background.
    Returns (distance_m, n_points_in_cone) with distance None when the cone is empty.
    """
    a0 = math.radians(angle_deg)
    ox, oy = origin
    best, n = None, 0
    for px, py, _kind in points or ():
        dx, dy = px - ox, py - oy
        r = math.hypot(dx, dy)
        if r < 1e-6 or r > max_m:
            continue
        # smallest absolute angle between the point and the beam axis, wrapped to +/- 180 degrees
        off = math.degrees(math.atan2(math.sin(math.atan2(dy, dx) - a0), math.cos(math.atan2(dy, dx) - a0)))
        if abs(off) > half_width_deg:
            continue
        n += 1
        if best is None or r < best:
            best = r
    return best, n


def fuse(d: dict, cfg: dict, geometry: dict, tfl: dict, times: dict | None = None,
         scan_t: float | None = None, scan_period_s: float | None = None):
    """Fusion record for one described track `d` (None if no fresh TF-Luna beam crosses it).

    geometry: vehicle.sensor_geometry(cfg); tfl: {pos: metres or None} of fresh valid readings.
    times:    {pos: acquisition time in host seconds}, from RangefinderLink.times(). Omitted means the
              comparison is made without a timing check, which is what 1.0 to 1.2 did.
    Returns {sensor, tfl_m, lidar_m, delta_m, status, dt_s, aligned, simulated}; d["range_fused"] is not
    set here. A record with status "unaligned" must not be fused: the engine checks for "confirmed".
    """
    times = times or {}
    best = None
    for pos, m in tfl.items():
        if m is None or pos not in geometry:
            continue
        g = geometry[pos]
        t = beam_hit((g["x"], g["y"]), g["angle"], d["box"])
        if t is None:
            continue
        delta = m - t
        al = (timing.align(scan_t, times.get(pos), cfg["fusion_max_dt_s"])
              if (scan_t is not None and times) else {"dt_s": None, "aligned": True, "why": "not checked"})
        if not al["aligned"]:
            status = "unaligned"
        elif abs(delta) <= cfg["fusion_tol_m"]:
            status = "confirmed"
        else:
            status = "mismatch"
        rec = {"sensor": pos, "tfl_m": m, "lidar_m": t, "delta_m": delta, "status": status,
               "dt_s": al["dt_s"], "aligned": al["aligned"], "why": al["why"],
               # Scan.t is the end of the revolution, so a point from the start of the sweep is this much
               # older. It is reported, not corrected for.
               "lidar_t_uncertainty_s": scan_period_s,
               "simulated": cfg["source"] == "simulation"}
        # Prefer a beam we may actually use: an aligned beam always beats an unaligned one, and among
        # equals the best-agreeing one wins.
        if best is None or (rec["aligned"], -abs(delta)) > (best["aligned"], -abs(best["delta_m"])):
            best = rec
    return best
