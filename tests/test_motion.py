"""Closing speed, motion state and time to collision (backend/motion.py).

SOFTWARE TESTS on synthetic distance series. No sensor, no hardware and no recorded data is involved here;
every distance below is a number this file made up to exercise one branch of the estimator.
"""
import pytest

from backend import motion
from backend.config import DEFAULTS

CFG = dict(DEFAULTS)


def feed(series, cfg=CFG, sensor="L", t0=1000.0):
    """Push a list of (dt, distance) through one RangeRate and return the last view."""
    r = motion.RangeRate(sensor)
    t, out = t0, r.view()
    for dt, m in series:
        t += dt
        out = r.update(m, t, cfg)
    return r, out


def ramp(start, mps, n=10, dt=0.05):
    """A target closing at `mps` metres per second (negative = receding)."""
    return [(dt, start - mps * dt * (i + 1)) for i in range(n)]


# ----------------------------------------------------------------- 1. stable distance
def test_stable_distance_reads_stationary_with_a_closing_speed_near_zero():
    _, v = feed([(0.05, 2.00)] * 12)
    assert v["unavailable"] is None
    assert v["closing_mps"] == pytest.approx(0.0, abs=1e-6)
    assert v["state"] == motion.MOTION_STATIONARY


# ----------------------------------------------------------------- 2. approaching
def test_approaching_target_gives_a_positive_closing_speed():
    _, v = feed(ramp(3.0, 1.0))
    assert v["state"] == motion.MOTION_APPROACHING
    assert v["closing_mps"] == pytest.approx(1.0, abs=0.02)    # sign: shrinking range is POSITIVE
    assert v["prev_m"] is not None and v["samples"] >= CFG["motion_min_samples"]


# ----------------------------------------------------------------- 3. receding
def test_receding_target_gives_a_negative_closing_speed():
    _, v = feed(ramp(1.0, -0.8))
    assert v["state"] == motion.MOTION_RECEDING
    assert v["closing_mps"] == pytest.approx(-0.8, abs=0.02)


# ----------------------------------------------------------------- 4. rapid approach
def test_rapid_approach_is_measured_not_clamped():
    _, v = feed(ramp(6.0, 8.0, n=12, dt=0.05))
    assert v["state"] == motion.MOTION_APPROACHING
    assert v["closing_mps"] == pytest.approx(8.0, rel=0.05)


# ----------------------------------------------------------------- 5. noisy readings
def test_a_single_outlier_does_not_invent_a_closing_speed():
    series = [(0.05, 2.0)] * 6 + [(0.05, 0.4)] + [(0.05, 2.0)] * 6   # one bad sample in a stable series
    _, v = feed(series)
    # the spike is either rejected as an outlier or breaks the window as a target change; either way the
    # estimator must not report a large closing speed from it
    assert v["closing_mps"] is None or abs(v["closing_mps"]) < 0.5


def test_readings_too_noisy_for_a_fit_report_unavailable():
    cfg = dict(CFG, motion_max_rms_m=0.01, motion_jump_m=10.0, motion_outlier_k=1e9)
    series = [(0.05, m) for m in (2.0, 2.4, 1.7, 2.3, 1.8, 2.5, 1.6, 2.2)]
    _, v = feed(series, cfg)
    assert v["closing_mps"] is None and v["unavailable"] == motion.NOISY


# ----------------------------------------------------------------- 6. invalid timestamp
def test_a_timestamp_that_does_not_advance_is_refused():
    r = motion.RangeRate("L")
    t = 1000.0
    for i in range(6):
        r.update(2.0 - 0.05 * i, t + 0.05 * i, CFG)
    before = r.view()["closing_mps"]
    v = r.update(1.5, t + 0.05 * 5, CFG)        # same instant as the previous sample
    assert v["unavailable"] == motion.BAD_TIME
    assert v["closing_mps"] == before           # the old estimate is kept, the bad sample is not used


def test_a_backwards_timestamp_is_refused():
    r = motion.RangeRate("L")
    for i in range(6):
        r.update(2.0, 1000.0 + 0.05 * i, CFG)
    assert r.update(1.0, 999.0, CFG)["unavailable"] == motion.BAD_TIME


# ----------------------------------------------------------------- 7. sudden target change
def test_a_distance_jump_is_treated_as_a_different_target_not_as_movement():
    series = [(0.05, 5.0)] * 8 + [(0.05, 1.0)]        # the beam suddenly finds something much closer
    r, v = feed(series)
    assert v["unavailable"] == motion.TARGET_CHANGED
    assert v["closing_mps"] is None, "a target change must never be reported as a huge closing speed"
    assert r.target_changes == 1 and v["continuity"] == 1


def test_after_a_target_change_a_new_estimate_builds_up_again():
    r, _ = feed([(0.05, 5.0)] * 8 + [(0.05, 1.0)])
    t = 1000.0 + 0.05 * 9
    for i in range(8):
        t += 0.05
        v = r.update(1.0 - 0.5 * 0.05 * (i + 1), t, CFG)
    assert v["unavailable"] is None and v["closing_mps"] == pytest.approx(0.5, abs=0.05)


# ----------------------------------------------------------------- 8. stale data
def test_stale_readings_are_discarded_and_reported():
    r, _ = feed(ramp(3.0, 1.0))
    t = 1000.0 + 0.05 * 10
    v = r.update(None, t + CFG["motion_stale_s"] + 0.01, CFG)
    assert v["unavailable"] == motion.STALE and v["closing_mps"] is None and v["samples"] == 0


def test_a_brief_dropout_does_not_destroy_the_estimate():
    r, _ = feed(ramp(3.0, 1.0))
    v = r.update(None, 1000.0 + 0.05 * 10 + 0.1, CFG)       # one missed reading, well inside the stale limit
    assert v["closing_mps"] == pytest.approx(1.0, abs=0.05)


def test_a_gap_between_two_readings_breaks_the_window():
    r, _ = feed(ramp(3.0, 1.0))
    v = r.update(2.0, 1000.0 + 0.05 * 10 + CFG["motion_max_gap_s"] + 0.01, CFG)
    assert v["unavailable"] == motion.GAP and v["closing_mps"] is None


# ----------------------------------------------------------------- 9. insufficient observations
def test_too_few_samples_gives_no_estimate():
    _, v = feed([(0.05, 2.0), (0.05, 1.9)])
    assert v["closing_mps"] is None and v["unavailable"] == motion.TOO_FEW
    assert v["state"] == motion.MOTION_UNCERTAIN


def test_no_reading_at_all_is_no_data():
    r = motion.RangeRate("L")
    v = r.update(None, 1000.0, CFG)
    assert v["unavailable"] == motion.NO_DATA and v["state"] == motion.MOTION_UNCERTAIN


# ----------------------------------------------------------------- time to collision
def test_ttc_is_distance_over_closing_speed_only_while_closing():
    assert motion.ttc(4.0, 2.0, CFG) == pytest.approx(2.0)
    assert motion.ttc(4.0, -2.0, CFG) is None, "a receding object has no time to collision"
    assert motion.ttc(4.0, 0.05, CFG) is None, "barely closing: no meaningful TTC"
    assert motion.ttc(None, 2.0, CFG) is None
    assert motion.ttc(4.0, None, CFG) is None
    assert motion.ttc(100.0, 0.25, CFG) is None, "400 s away is reported as unavailable, not as a TTC"


# ----------------------------------------------------------------- MotionTracker
def test_tracker_keeps_one_estimate_per_sensor():
    mt = motion.MotionTracker()
    t = 1000.0
    for i in range(10):
        t += 0.05
        out = mt.update({"L": 3.0 - 1.0 * 0.05 * (i + 1), "R": 2.0, "B": None}, t, CFG)
    assert out["L"]["state"] == motion.MOTION_APPROACHING
    assert out["R"]["state"] == motion.MOTION_STATIONARY
    assert out["B"]["state"] == motion.MOTION_UNCERTAIN and out["B"]["unavailable"] == motion.NO_DATA


# ----------------------------------------------------------------- 2-D tracks
def test_track_straight_at_the_sensor_is_approaching():
    m = motion.track_motion(5.0, 0.0, -6.0, 0.0, True, CFG)
    assert m["state"] == motion.MOTION_APPROACHING
    assert m["closing_mps"] == pytest.approx(6.0) and m["ttc_s"] == pytest.approx(5.0 / 6.0)


def test_track_crossing_the_beam_sideways_is_passing_not_approaching():
    m = motion.track_motion(3.0, 0.0, 0.0, 4.0, True, CFG)
    assert m["closing_mps"] == pytest.approx(0.0)
    assert m["tangential_mps"] == pytest.approx(4.0)
    assert m["state"] in (motion.MOTION_PASSING, motion.MOTION_CROSSING)
    assert m["ttc_s"] is None, "no TTC for an object that is not closing"


def test_track_far_away_moving_sideways_reads_parallel():
    m = motion.track_motion(0.0, 20.0, 5.0, 0.0, True, dict(CFG, motion_lookahead_s=0.5))
    assert m["state"] == motion.MOTION_PARALLEL


def test_track_without_enough_frames_is_uncertain_not_stationary():
    m = motion.track_motion(5.0, 0.0, -6.0, 0.0, False, CFG)
    assert m["state"] == motion.MOTION_UNCERTAIN and m["closing_mps"] is None
    assert m["unavailable"] == motion.TOO_FEW


def test_track_standing_still_is_stationary():
    assert motion.track_motion(2.0, 1.0, 0.01, 0.0, True, CFG)["state"] == motion.MOTION_STATIONARY


# ----------------------------------------------------------------- path conflict
def test_path_conflict_only_when_the_measured_velocity_enters_the_corridor():
    # pedestrian walking across the front of the vehicle, towards its centre line
    assert motion.path_conflict(3.0, 2.0, -1.0, -1.0, CFG) is True
    # same speed, walking away from it
    assert motion.path_conflict(3.0, 2.0, 1.0, 1.0, CFG) is False
    # standing still: no projection, no conflict claimed
    assert motion.path_conflict(1.0, 0.5, 0.0, 0.0, CFG) is False
    # moving fast but parallel and well clear of the body
    assert motion.path_conflict(0.0, 8.0, 5.0, 0.0, CFG) is False


# ----------------------------------------------------------------- Phase 11: a new target inherits nothing
def test_a_new_target_never_inherits_the_previous_objects_closing_speed():
    """The brief's rule, end to end: a TF-Luna cannot identify an object, so when the beam finds a
    different one the previous estimate must be thrown away rather than attributed to the newcomer."""
    r = motion.RangeRate("L")
    t = 1000.0
    for dt, m in ramp(4.0, 2.0, n=10):            # something closing fast at 2 m/s
        t += dt
        r.update(m, t, CFG)
    assert r.closing_mps is not None and r.closing_mps > 1.0
    fast = r.closing_mps
    t += 0.05                                      # the beam now lands on something else entirely
    out = r.update(0.6, t, CFG)
    assert out["closing_mps"] is None, "the new target must not be handed the old one's speed"
    assert out["unavailable"] == motion.TARGET_CHANGED
    assert out["closing_mps"] != fast
    assert r.continuity == 1, "continuity restarts with the new target"


def test_no_time_to_collision_is_shown_across_a_target_change():
    r = motion.RangeRate("L")
    t = 1000.0
    for dt, m in ramp(4.0, 2.0, n=10):
        t += dt
        r.update(m, t, CFG)
    assert motion.ttc(2.0, r.closing_mps, CFG) is not None, "a real closing target does have a TTC"
    t += 0.05
    out = r.update(0.6, t, CFG)
    assert motion.ttc(0.6, out["closing_mps"], CFG) is None, "no closing speed means no TTC"


def test_a_new_targets_estimate_describes_the_new_target_once_it_rebuilds():
    """After the reset the window refills from the newcomer, so the sign follows the newcomer's movement."""
    r = motion.RangeRate("L")
    t = 1000.0
    for dt, m in ramp(4.0, 2.0, n=10):            # approaching
        t += dt
        r.update(m, t, CFG)
    t += 0.05
    r.update(0.6, t, CFG)                          # different target, much nearer
    for dt, m in ramp(0.6, -0.8, n=10):           # and this one is moving AWAY
        t += dt
        out = r.update(m, t, CFG)
    assert out["closing_mps"] is not None and out["closing_mps"] < 0, "receding, not the old approach"
    assert out["state"] == motion.MOTION_RECEDING
