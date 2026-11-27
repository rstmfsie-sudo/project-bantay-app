"""TF-Luna calibration: statistics, correction models, status, profiles and raw-data preservation.

Automated software tests on synthetic numbers. No sensor is read and no hardware result is claimed.
"""
import pytest

from backend import calibration as cal
from backend.config import DEFAULTS
from backend.db import DB

CFG = dict(DEFAULTS)


# ----------------------------------------------------------------------------- statistics
def test_stats_and_error_against_the_reference():
    s = cal.summarize_run(2.00, [1.90, 1.92, 1.94, 1.96, 1.98])
    assert s["n"] == 5
    assert s["mean_m"] == pytest.approx(1.94) and s["median_m"] == pytest.approx(1.94)
    assert s["stdev_m"] == pytest.approx(0.0316227766, abs=1e-6)
    assert s["min_m"] == pytest.approx(1.90) and s["max_m"] == pytest.approx(1.98)
    assert s["error_m"] == pytest.approx(-0.06)              # reads 6 cm short of the reference


def test_empty_and_no_reference_give_nones_not_invented_numbers():
    s = cal.stats([])
    assert s == {"n": 0, "mean_m": None, "median_m": None, "stdev_m": None, "min_m": None, "max_m": None}
    assert cal.summarize_run(None, [1.0, 1.1])["error_m"] is None
    assert cal.stats([1.0])["stdev_m"] == 0.0                # a single reading has no spread, not an error


def test_median_is_robust_to_a_dropout():
    assert cal.summarize_run(1.0, [1.0, 1.0, 1.0, 8.0])["error_m"] == pytest.approx(0.0)


# ----------------------------------------------------------------------------- correction models
def test_no_correction_leaves_a_reading_untouched():
    assert cal.correct(1.234, None) == (1.234, False)
    assert cal.correct(1.234, {"mode": "none", "points": [[1.0, 1.2]]}) == (1.234, False)
    assert cal.correct(None, {"mode": "offset", "points": [[1.0, 1.2]]}) == (None, False)


def test_offset_model_applies_one_mean_offset():
    c = {"mode": "offset", "points": [[0.95, 1.00], [1.90, 2.00]]}
    m, extra = cal.correct(1.00, c)
    assert m == pytest.approx(1.075) and extra is False      # mean offset of +0.05 and +0.10


def test_piecewise_model_interpolates_between_reference_distances():
    # measured -> reference: short range reads 5 cm short, long range reads 20 cm short
    c = {"mode": "piecewise", "points": [[0.95, 1.00], [2.80, 3.00]]}
    assert cal.correct(0.95, c)[0] == pytest.approx(1.00)
    assert cal.correct(2.80, c)[0] == pytest.approx(3.00)
    mid, extra = cal.correct(1.875, c)                       # halfway between the two points
    assert mid == pytest.approx(2.0) and extra is False
    # a single offset would have been wrong here: it would give 1.875 + 0.125 = 2.0 only by luck, so check
    # a point where the two models genuinely differ
    near = cal.correct(1.20, c)[0]
    assert near == pytest.approx(1.0 + (1.20 - 0.95) / (2.80 - 0.95) * 2.0, abs=1e-9)


def test_outside_the_calibrated_span_the_result_is_flagged_extrapolated():
    c = {"mode": "piecewise", "points": [[0.95, 1.00], [2.80, 3.00]]}
    below, e1 = cal.correct(0.40, c)
    above, e2 = cal.correct(5.00, c)
    assert e1 is True and e2 is True
    assert below == pytest.approx(0.45) and above == pytest.approx(5.20)   # nearest offset held


# ----------------------------------------------------------------------------- status
def _run(ts, ref, median, kind="calibration", error=None):
    return {"ts": ts, "kind": kind, "reference_m": ref, "median_m": median,
            "error_m": median - ref if error is None and ref is not None else error}


def test_status_uncalibrated_then_partial_then_validated():
    g = cal.geometry_fingerprint(CFG, "L")
    assert cal.status([], None, g)["status"] == "UNCALIBRATED"
    one = [_run(10, 1.0, 0.95)]
    assert cal.status(one, None, g)["status"] == "PARTIALLY_CALIBRATED"       # measured, no correction
    corr = {"mode": "piecewise", "points": [[0.95, 1.0]], "updated": 20, "geom": g}
    assert cal.status(one, corr, g)["status"] == "PARTIALLY_CALIBRATED"       # only one reference distance
    two = one + [_run(11, 3.0, 2.8)]
    corr2 = {"mode": "piecewise", "points": [[0.95, 1.0], [2.8, 3.0]], "updated": 20, "geom": g}
    assert cal.status(two, corr2, g)["status"] == "NEEDS_VALIDATION"          # nothing recorded since
    good = two + [_run(30, 1.0, 1.0)]
    assert cal.status(good, corr2, g)["status"] == "CALIBRATED"
    bad = two + [_run(30, 1.0, 1.2)]
    assert cal.status(bad, corr2, g)["status"] == "NEEDS_VALIDATION"          # still 20 cm out


def test_entering_a_correction_alone_does_not_make_a_sensor_calibrated():
    g = cal.geometry_fingerprint(CFG, "R")
    corr = {"mode": "offset", "points": [[1.0, 1.1]], "updated": 5, "geom": g}
    assert cal.status([], corr, g)["status"] == "UNCALIBRATED"                # no run recorded at all


def test_changing_the_mounting_invalidates_the_calibration():
    g_old = cal.geometry_fingerprint(CFG, "B")
    runs = [_run(10, 1.0, 1.0), _run(11, 3.0, 3.0), _run(30, 1.0, 1.0)]
    corr = {"mode": "piecewise", "points": [[1.0, 1.0], [3.0, 3.0]], "updated": 20, "geom": g_old}
    assert cal.status(runs, corr, g_old)["status"] == "CALIBRATED"
    moved = cal.geometry_fingerprint(dict(CFG, tfl_B_x_m=-1.4), "B")
    assert moved != g_old
    assert cal.status(runs, corr, moved)["status"] == "OUTDATED"


def test_build_points_keeps_the_newest_run_per_reference_distance():
    runs = [_run(10, 1.0, 0.90), _run(20, 1.0, 0.95), _run(15, 3.0, 2.80)]
    assert cal.build_points(runs) == [[0.95, 1.0], [2.80, 3.0]]


# ----------------------------------------------------------------------------- storage
def test_runs_keep_every_raw_reading_and_a_correction_never_overwrites_them(tmp_path):
    db = DB(tmp_path / "t.db")
    raw = [1.01, 0.99, 1.00, 1.02]
    s = cal.summarize_run(1.0, raw)
    rid = db.add_calib_run({"ts": 1.0, "kind": "calibration", "sensor": "L", "duration_s": 2.0, "raw": raw,
                            "corrected_m": None, "environment": "indoor", "lighting": "fluorescent",
                            "target_material": "cardboard", "surface": "matte", "notes": "bench",
                            "result": "pass", **{k: s[k] for k in
                            ("reference_m", "n", "mean_m", "median_m", "stdev_m", "min_m", "max_m", "error_m")}})
    assert rid
    rows = db.calib_runs(with_raw=True)
    assert len(rows) == 1 and rows[0]["raw"] == raw and rows[0]["environment"] == "indoor"
    db.set_correction("L", "offset", [[1.0, 1.1]], "applied", "x", "geom1")
    assert db.calib_runs(with_raw=True)[0]["raw"] == raw          # untouched by applying a correction
    assert db.corrections()["L"]["points"] == [[1.0, 1.1]]
    db.delete_correction("L")
    assert db.corrections() == {} and db.calib_runs(with_raw=True)[0]["raw"] == raw


def test_profiles_are_versioned_and_can_be_rolled_back(tmp_path):
    db = DB(tmp_path / "t.db")
    v1 = db.save_profile("Indoor", "indoor", {"settings": {"alert_danger_m": 1.0}})
    v2 = db.save_profile("Indoor", "indoor", {"settings": {"alert_danger_m": 0.7}}, "tighter")
    assert (v1["version"], v2["version"]) == (1, 2)
    listed = db.profiles()
    assert len(listed) == 1 and listed[0]["version"] == 2 and len(listed[0]["versions"]) == 2
    assert db.latest_profile("Indoor")["data"]["settings"]["alert_danger_m"] == 0.7
    assert db.profile(v1["id"])["data"]["settings"]["alert_danger_m"] == 1.0    # rollback source intact
    db.delete_profile("Indoor")
    assert db.profiles() == []


def test_alert_history_records_one_row_per_change(tmp_path):
    db = DB(tmp_path / "t.db")
    db.add_alert(100.0, {"level": 2, "label": "DANGER", "reasons": ["left 0.80 m"],
                         "sides": {"left": {"side": "left", "level": 2, "nearest_m": 0.8}},
                         "monitor": {"sides": {"left": {"source": "TF-Luna Left"}}},
                         "traffic": {"enabled": True}})
    total, rows = db.alerts()
    assert total == 1
    assert rows[0]["label"] == "DANGER" and rows[0]["side"] == "left"
    assert rows[0]["sensor"] == "TF-Luna Left" and rows[0]["traffic_mode"] == 1
    assert rows[0]["reasons"] == ["left 0.80 m"]
    assert db.alerts(min_level=3)[0] == 0
