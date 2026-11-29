"""Clocks, timestamps, freshness and temporal alignment (backend/timing.py).

SOFTWARE TESTS. Every timestamp here is injected by the test, so nothing in this file is evidence about the
real Pico, the real USB latency or the real LiDAR. What it does check is that the rules hold for any input:
that a wrapped tick counter never produces a jump, that a stale reading is never reported as live, and that
two measurements taken too far apart are refused rather than compared.
"""
import pytest

from backend import timing as tm
from backend.config import DEFAULTS

CFG = dict(DEFAULTS)


# ----------------------------------------------------------------- ticks_diff
def test_a_small_forward_step_is_just_the_difference():
    assert tm.ticks_diff(1500, 1000) == 500


def test_a_backward_step_is_negative():
    assert tm.ticks_diff(1000, 1500) == -500


def test_the_counter_wrapping_does_not_look_like_a_12_day_jump():
    """The whole point: the RP2040 counter wraps at 2**30 ms, and a naive subtraction would read -12.4 days."""
    period = tm.TICKS_PERIOD
    before, after = period - 5, 7                       # 12 ms apart, across the wrap
    assert after - before < 0, "a naive subtraction really is negative here"
    assert tm.ticks_diff(after, before) == 12


def test_half_a_period_is_the_limit_and_is_documented():
    period = tm.TICKS_PERIOD
    assert tm.ticks_diff(period // 2 - 1, 0) == period // 2 - 1
    # Beyond half a period the nearest-difference rule necessarily guesses the other way round. This is
    # MicroPython's own behaviour, and 2**29 ms is about 6.2 days.
    assert tm.ticks_diff(period // 2 + 1, 0) < 0


def test_ticks_diff_of_a_value_with_itself_is_zero():
    assert tm.ticks_diff(12345, 12345) == 0


# ----------------------------------------------------------------- PicoClock
def test_the_first_line_has_no_offset_estimate_before_it_arrives():
    c = tm.PicoClock()
    assert c.offset is None
    c.update(1000, 500.0)
    assert c.offset is not None


def test_a_pico_timestamp_comes_back_in_host_seconds():
    c = tm.PicoClock()
    t = c.update(1000, 500.0)
    assert t == pytest.approx(500.0)                   # first line: offset absorbs everything


def test_elapsed_time_tracks_the_pico_not_the_host():
    c = tm.PicoClock()
    c.update(1000, 500.0)
    c.update(1200, 500.5)                              # Pico says 200 ms, host says 500 ms
    assert c.elapsed_ms == 200


def test_the_minimum_filter_picks_the_least_delayed_sample():
    """host - pico = offset + delay, and delay is never negative, so the smallest value is the best offset."""
    c = tm.PicoClock()
    base = 1000.0
    # The clock counts from the FIRST line it sees, so that line's Pico time is 0 whatever its raw tick was.
    for i, delay in enumerate([0.030, 0.012, 0.004, 0.025]):     # ms ticks advance 100 per step
        c.update(1000 + i * 100, base + i * 0.1 + delay)
    assert c.offset == pytest.approx(base + 0.004, abs=1e-6)


def test_a_wrap_mid_stream_keeps_elapsed_time_monotonic():
    c = tm.PicoClock()
    period = tm.TICKS_PERIOD
    c.update(period - 100, 10.0)
    c.update(period - 50, 10.05)
    c.update(10, 10.11)                                # wrapped: 60 ms after the previous tick
    assert c.elapsed_ms == 110
    assert c.view()["wraps"] == 1


def test_a_reordered_line_is_counted_and_not_hidden():
    c = tm.PicoClock()
    c.update(2000, 10.0)
    c.update(1900, 10.01)
    assert c.view()["backwards"] == 1


def test_a_reboot_resets_the_mapping_because_the_counter_restarts():
    c = tm.PicoClock()
    c.update(900_000, 10.0)
    c.reset("Pico reported BOOT")
    v = c.view()
    assert v["samples"] == 0 and v["offset_s"] is None and v["elapsed_ms"] == 0


def test_jitter_is_reported_as_the_bound_on_a_delay_we_cannot_see():
    c = tm.PicoClock()
    c.update(1000, 10.000)
    c.update(1100, 10.130)                             # 30 ms later than the ideal 100 ms
    v = c.view()
    assert v["jitter_s"] == pytest.approx(0.030, abs=1e-6)
    assert v["samples"] == 2


def test_the_window_is_bounded_so_drift_cannot_pin_the_estimate():
    c = tm.PicoClock(window=4)
    for i in range(20):
        c.update(1000 + i * 100, 10.0 + i * 0.1)
    assert c.view()["samples"] == 4


# ----------------------------------------------------------------- freshness
def test_a_brand_new_reading_is_current():
    assert tm.freshness(0.01, True, True, CFG) == tm.CURRENT


def test_a_reading_older_than_one_sample_interval_is_delayed_not_current():
    assert tm.freshness(CFG["fresh_current_s"] + 0.01, True, True, CFG) == tm.DELAYED


def test_an_old_reading_is_stale():
    assert tm.freshness(CFG["fresh_stale_s"] + 0.01, True, True, CFG) == tm.STALE


def test_a_line_that_carried_no_distance_is_invalid_not_stale():
    assert tm.freshness(0.01, False, True, CFG) == tm.INVALID


def test_no_link_is_disconnected_whatever_the_age():
    assert tm.freshness(0.01, True, False, CFG) == tm.DISCONNECTED
    assert tm.freshness(None, True, True, CFG) == tm.DISCONNECTED


def test_an_old_invalid_reading_reports_the_newer_truth_that_nothing_arrived():
    assert tm.freshness(5.0, False, True, CFG) == tm.STALE


@pytest.mark.parametrize("state,ok", [(tm.CURRENT, True), (tm.DELAYED, True),
                                      (tm.STALE, False), (tm.INVALID, False), (tm.DISCONNECTED, False)])
def test_only_a_real_recent_measurement_may_be_shown_as_live(state, ok):
    assert tm.usable(state) is ok


def test_every_state_has_a_reason_the_interface_can_show():
    assert set(tm.FRESHNESS_WHY) == set(tm.FRESHNESS)
    assert all(tm.FRESHNESS_WHY[s] for s in tm.FRESHNESS)


def test_the_stale_threshold_still_matches_releases_1_0_to_1_2():
    """1.3.0 must not quietly change which readings count as live."""
    from backend.rangefinders import STALE_S
    assert CFG["fresh_stale_s"] == STALE_S


# ----------------------------------------------------------------- align
def test_two_simultaneous_measurements_are_aligned():
    a = tm.align(100.0, 100.0, 0.12)
    assert a["aligned"] is True and a["dt_s"] == 0.0


def test_a_gap_inside_the_limit_is_aligned_and_its_size_is_reported():
    a = tm.align(100.0, 100.05, 0.12)
    assert a["aligned"] is True and a["dt_s"] == pytest.approx(0.05)


def test_a_gap_beyond_the_limit_is_refused_with_the_numbers_in_the_reason():
    a = tm.align(100.0, 100.5, 0.12)
    assert a["aligned"] is False
    assert "500 ms" in a["why"] and "120 ms" in a["why"]


def test_a_missing_timestamp_is_not_treated_as_agreement():
    for args in ((None, 100.0), (100.0, None), (None, None)):
        a = tm.align(*args, 0.12)
        assert a["aligned"] is False and a["dt_s"] is None


def test_alignment_is_symmetric_in_magnitude():
    assert tm.align(100.0, 99.5, 0.12)["aligned"] is tm.align(99.5, 100.0, 0.12)["aligned"]


# ----------------------------------------------------------------- nearest
def test_nearest_selects_the_closest_sample_in_time():
    got = tm.nearest(10.0, [(9.5, "a"), (10.02, "b"), (10.4, "c")], 0.12)
    assert got == (10.02, "b")


def test_nearest_returns_nothing_rather_than_the_least_bad_sample():
    assert tm.nearest(10.0, [(9.0, "a"), (11.0, "b")], 0.12) is None


def test_nearest_never_interpolates_a_value_that_was_not_measured():
    samples = [(10.0, 1.0), (10.1, 3.0)]
    t, v = tm.nearest(10.05, samples, 0.12)
    assert v in (1.0, 3.0), "a selected sample, never an average of two"


def test_nearest_with_no_reference_time_returns_nothing():
    assert tm.nearest(None, [(10.0, 1.0)], 0.12) is None
