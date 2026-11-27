"""TF-Luna distance calibration: statistics, correction models, calibration status.

RULES THIS MODULE ENFORCES
  * Raw measurements are never modified. A correction is a separate layer applied on top of a raw reading,
    and both values are reported.
  * A single offset is NOT assumed to hold over the sensor's whole range: a correction built from two or
    more reference distances uses piecewise-linear interpolation between them, and outside the calibrated
    span it falls back to the nearest calibrated offset and says so (`extrapolated`).
  * Entering a correction does NOT make a sensor "calibrated". A sensor is only CALIBRATED when it has at
    least two reference distances, an active correction, and a validation run recorded AFTER that
    correction whose remaining error is within tolerance.
  * If the sensor's mounting geometry changes after the correction was stored, the status becomes OUTDATED.
"""
from __future__ import annotations

import statistics

MODES = ("none", "offset", "piecewise")
VALIDATE_TOL_M = 0.05          # remaining error accepted by a validation run
STATUS = ("UNCALIBRATED", "PARTIALLY_CALIBRATED", "NEEDS_VALIDATION", "CALIBRATED", "OUTDATED")


def stats(values: list[float]) -> dict:
    """Mean, median, sample standard deviation, range. Empty input gives Nones, never fabricated numbers."""
    vals = [float(v) for v in values if v is not None]
    if not vals:
        return {"n": 0, "mean_m": None, "median_m": None, "stdev_m": None, "min_m": None, "max_m": None}
    return {"n": len(vals), "mean_m": statistics.fmean(vals), "median_m": statistics.median(vals),
            "stdev_m": statistics.stdev(vals) if len(vals) > 1 else 0.0,
            "min_m": min(vals), "max_m": max(vals)}


def summarize_run(reference_m: float | None, raw: list[float]) -> dict:
    """Statistics of one collection run plus its error against the reference, if a reference was given."""
    s = stats(raw)
    # the median is used for the error because it is robust to the occasional dropout of a TF-Luna
    s["error_m"] = None if (reference_m is None or s["median_m"] is None) else s["median_m"] - reference_m
    s["reference_m"] = reference_m
    return s


def geometry_fingerprint(cfg: dict, pos: str) -> str:
    """Identifies the mounting of one TF-Luna, so a later mounting change invalidates its correction."""
    return ",".join(f"{cfg[f'tfl_{pos}_{k}']:.4f}" for k in ("x_m", "y_m", "yaw_deg"))


def build_points(runs: list[dict]) -> list[list[float]]:
    """Correction points [[measured_median, reference], ...] from the newest run per reference distance."""
    by_ref: dict[float, dict] = {}
    for r in sorted(runs, key=lambda r: r["ts"]):          # later runs overwrite earlier ones
        if r.get("reference_m") is None or r.get("median_m") is None:
            continue
        by_ref[round(float(r["reference_m"]), 3)] = r
    return [[float(r["median_m"]), float(ref)] for ref, r in sorted(by_ref.items())]


def correct(raw_m: float | None, corr: dict | None) -> tuple[float | None, bool]:
    """Apply a correction to one raw distance. Returns (corrected_m, extrapolated).

    mode "none"      -> unchanged.
    mode "offset"    -> raw + mean offset of all calibration points (honest only near those distances).
    mode "piecewise" -> linear interpolation between calibration points; beyond the ends the nearest
                        point's offset is held and `extrapolated` is True.
    """
    if raw_m is None or not corr or corr.get("mode") == "none":
        return raw_m, False
    pts = [(float(m), float(r)) for m, r in corr.get("points", []) if m is not None and r is not None]
    if not pts:
        return raw_m, False
    pts.sort()
    if corr["mode"] == "offset":
        return raw_m + statistics.fmean(r - m for m, r in pts), False
    if raw_m <= pts[0][0]:
        return raw_m + (pts[0][1] - pts[0][0]), len(pts) > 0 and raw_m < pts[0][0]
    if raw_m >= pts[-1][0]:
        return raw_m + (pts[-1][1] - pts[-1][0]), raw_m > pts[-1][0]
    for (m0, r0), (m1, r1) in zip(pts, pts[1:]):
        if m0 <= raw_m <= m1:
            f = 0.0 if m1 == m0 else (raw_m - m0) / (m1 - m0)
            return r0 + f * (r1 - r0), False
    return raw_m, False


def status(runs: list[dict], corr: dict | None, geom_now: str) -> dict:
    """Calibration status of one sensor from its recorded runs and its active correction."""
    cal = [r for r in runs if r.get("kind") == "calibration" and r.get("reference_m") is not None]
    refs = {round(float(r["reference_m"]), 3) for r in cal}
    if not cal:
        return {"status": "UNCALIBRATED", "reason": "no calibration run recorded",
                "references": 0, "runs": 0, "corrected": bool(corr and corr.get("mode") != "none")}
    has_corr = bool(corr and corr.get("mode") != "none" and corr.get("points"))
    out = {"references": len(refs), "runs": len(cal), "corrected": has_corr,
           "updated": (corr or {}).get("updated")}
    if has_corr and corr.get("geom") and corr["geom"] != geom_now:
        return out | {"status": "OUTDATED", "reason": "the sensor's mounting values changed after calibration"}
    if not has_corr:
        return out | {"status": "PARTIALLY_CALIBRATED", "reason": "measured, but no correction is applied"}
    if len(refs) < 2:
        return out | {"status": "PARTIALLY_CALIBRATED",
                      "reason": "only one reference distance: the correction is unverified elsewhere in the range"}
    after = [r for r in runs if corr.get("updated") and r["ts"] > corr["updated"]
             and r.get("error_m") is not None]
    if not after:
        return out | {"status": "NEEDS_VALIDATION", "reason": "no run recorded since the correction was applied"}
    worst = max(abs(r["error_m"]) for r in after)
    if worst > VALIDATE_TOL_M:
        return out | {"status": "NEEDS_VALIDATION",
                      "reason": f"validation run still off by {worst:.3f} m"}
    return out | {"status": "CALIBRATED", "reason": f"validated within {worst:.3f} m", "worst_error_m": worst}
