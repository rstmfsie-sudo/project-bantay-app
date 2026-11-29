"""Sensor synchronization end to end: timestamps through the link, freshness in a view, alignment in fusion.

SOFTWARE TESTS with injected serial lines and injected times. No Pico and no LiDAR is involved, so nothing
here says anything about the real hardware's latency. What it does prove is the properties that must hold
whatever the hardware does: a stale reading never reaches the alerting path, a reading whose timestamp is too
far from the LiDAR's is refused instead of compared, and nothing is interpolated to make two sensors agree.
"""
import pytest

from backend import fusion, timing as tm
from backend.config import DEFAULTS
from backend.rangefinders import RangefinderLink, SEQ_PERIOD
from backend.vehicle import sensor_geometry

CFG = dict(DEFAULTS)


# The id-to-side binding was corrected on 2026-11-29: id 1 (UART0, GP16/17) is LEFT and id 2
# (UART1, GP8/9) is RIGHT. parse_line rejects a line whose id and side disagree, so these fixtures
# have to use the real pairing.


def link(cfg=None):
    return RangefinderLink(lambda: dict(cfg or CFG))


def tfl(seq, ms, sid, cm, amp=100, status="OK"):
    """One $TFL line for sensor `sid`, with the side the app expects for that id.

    The side is looked up rather than passed in: parse_line rejects a line whose id and side disagree, so
    hard-coding it here would make these tests fail every time the binding is corrected on the bench.
    """
    from backend.rangefinders import SENSORS
    pos = SENSORS[sid][1]
    body = f"TFL,{seq},{ms},{sid},{pos},{cm},{amp},{status}"
    cs = 0
    for ch in body:
        cs ^= ord(ch)
    return "$%s*%02X" % (body, cs)


def view_of(lk, pos, now):
    lk.status.state = "connected"
    return {v["pos"]: v for v in lk.views(now)}[pos]


# ----------------------------------------------------------------- timestamps through the link
def test_a_reading_keeps_the_picos_own_time_and_the_host_receive_time_apart():
    lk, t = link(), 1000.0
    lk.handle_line(tfl(1, 5000, 1, 150), now=t)
    v = view_of(lk, "L", t)
    assert v["pico_ms"] == 5000
    assert v["t_rx"] == t
    assert v["t_sensor"] is not None
    assert v["latency_s"] is not None


def test_the_sensor_time_is_earlier_than_or_equal_to_the_receive_time():
    lk, t = link(), 1000.0
    lk.handle_line(tfl(1, 5000, 1, 150), now=t)
    lk.handle_line(tfl(2, 5050, 1, 151), now=t + 0.08)       # 30 ms of extra USB delay
    v = view_of(lk, "L", t + 0.08)
    assert v["t_sensor"] <= v["t_rx"] + 1e-9, "a measurement cannot be taken after it was received"


def test_a_wrapped_pico_counter_does_not_throw_the_mapping_away():
    lk, t = link(), 1000.0
    lk.handle_line(tfl(1, tm.TICKS_PERIOD - 20, 1, 150), now=t)
    lk.handle_line(tfl(2, 10, 1, 151), now=t + 0.03)
    assert lk.clock.view()["wraps"] == 1
    assert lk.clock.elapsed_ms == 30


def test_a_boot_line_resets_the_clock_because_ticks_restart():
    lk, t = link(), 1000.0
    lk.handle_line(tfl(1, 900_000, 1, 150), now=t)
    assert lk.clock.view()["samples"] == 1
    body = "BOOT,2.2,1:R:UART0:GP17"
    cs = 0
    for ch in body:
        cs ^= ord(ch)
    lk.handle_line("$%s*%02X" % (body, cs), now=t + 0.1)
    assert lk.clock.view()["samples"] == 0


def test_missing_packets_from_one_sensor_are_counted_not_smoothed_over():
    lk, t = link(), 1000.0
    lk.handle_line(tfl(10, 1000, 1, 150), now=t)
    lk.handle_line(tfl(14, 1200, 1, 151), now=t + 0.2)       # 3 of its own cycles missing
    assert view_of(lk, "L", t + 0.2)["seq_gaps"] == 3


def test_the_sequence_counter_wrapping_is_not_counted_as_a_million_lost_packets():
    lk, t = link(), 1000.0
    lk.handle_line(tfl(SEQ_PERIOD - 1, 1000, 1, 150), now=t)
    lk.handle_line(tfl(0, 1050, 1, 151), now=t + 0.05)
    assert view_of(lk, "L", t + 0.05)["seq_gaps"] == 0


# ----------------------------------------------------------------- freshness in a view
def test_a_fresh_reading_is_current_and_is_shown():
    lk, t = link(), 1000.0
    lk.handle_line(tfl(1, 1000, 1, 150), now=t)
    v = view_of(lk, "L", t + 0.01)
    assert v["freshness"] == tm.CURRENT and v["m"] == pytest.approx(1.5)


def test_a_reading_past_the_current_window_is_delayed_but_still_shown():
    lk, t = link(), 1000.0
    lk.handle_line(tfl(1, 1000, 1, 150), now=t)
    v = view_of(lk, "L", t + CFG["fresh_current_s"] + 0.05)
    assert v["freshness"] == tm.DELAYED and v["m"] == pytest.approx(1.5)


def test_a_stale_reading_is_never_handed_to_the_alerting_path():
    lk, t = link(), 1000.0
    lk.handle_line(tfl(1, 1000, 1, 150), now=t)
    late = t + CFG["fresh_stale_s"] + 0.1
    v = view_of(lk, "L", late)
    assert v["freshness"] == tm.STALE
    assert v["m"] is None and v["m_raw"] is None, "a stale distance must not be presented as live"
    lk.status.state = "connected"
    assert lk.readings(late)["L"] is None


def test_a_line_with_no_usable_distance_is_invalid_not_a_clear_road():
    lk, t = link(), 1000.0
    lk.handle_line(tfl(1, 1000, 1, -1, amp=0, status="NODATA"), now=t)
    v = view_of(lk, "L", t + 0.01)
    assert v["freshness"] == tm.INVALID and v["m"] is None


def test_a_sensor_that_never_spoke_is_disconnected():
    lk = link()
    lk.status.state = "connected"
    v = {x["pos"]: x for x in lk.views(1000.0)}["B"]
    assert v["freshness"] == tm.DISCONNECTED and v["m"] is None


def test_a_dropped_link_reports_disconnected_rather_than_the_last_reading():
    lk, t = link(), 1000.0
    lk.handle_line(tfl(1, 1000, 1, 150), now=t)
    lk.status.state = "error"
    v = {x["pos"]: x for x in lk.views(t + 0.01)}["L"]
    assert v["freshness"] == tm.DISCONNECTED and v["m"] is None


def test_every_view_reports_one_of_the_five_states_and_a_reason():
    lk, t = link(), 1000.0
    lk.handle_line(tfl(1, 1000, 1, 150), now=t)
    lk.status.state = "connected"
    for v in lk.views(t + 0.01):
        assert v["freshness"] in tm.FRESHNESS
        assert v["freshness_why"]


def test_a_reading_claims_no_uncertainty_while_no_calibration_run_exists():
    lk, t = link(), 1000.0
    lk.handle_line(tfl(1, 1000, 1, 150), now=t)
    v = view_of(lk, "L", t + 0.01)
    assert v["uncertainty_m"] is None
    assert "no calibration run" in v["uncertainty_why"]


def test_a_simulated_reading_gets_its_own_timestamps_and_is_still_marked_simulated():
    lk, t = link(), 1000.0
    lk.inject_simulated({"R": 2.0}, now=t)
    lk.status.state = "simulation"
    v = {x["pos"]: x for x in lk.views(t + 0.01)}["R"]
    assert v["source"] == "simulation" and v["status"] == "SIMULATED"
    assert v["t_sensor"] == t and v["pico_ms"] is None


def test_times_reports_nothing_for_a_sensor_without_a_usable_reading():
    lk, t = link(), 1000.0
    lk.handle_line(tfl(1, 1000, 1, 150), now=t)
    lk.status.state = "connected"
    assert lk.times(t + 0.01)["L"] is not None
    assert lk.times(t + CFG["fresh_stale_s"] + 0.2)["L"] is None


# ----------------------------------------------------------------- alignment in fusion
def box_in_front_of(pos, cfg, dist=1.5, half=0.25):
    """A cluster box straddling one TF-Luna's beam at `dist` from its face."""
    g = sensor_geometry(cfg)[pos]
    import math
    a = math.radians(g["angle"])
    cx, cy = g["x"] + dist * math.cos(a), g["y"] + dist * math.sin(a)
    return [cx - half, cy - half, cx + half, cy + half]


def track(pos, cfg, dist=1.5, half=0.25):
    return {"box": box_in_front_of(pos, cfg, dist, half), "range": dist}


def entry(pos, cfg, dist=1.5, half=0.25):
    """What beam_hit reports for `track(...)`: the distance to the box's NEAR face, less the beam padding.

    A cluster box is not a point, so a TF-Luna that agrees with the LiDAR reads this, not the box centre.
    """
    return fusion.beam_hit(tuple(sensor_geometry(cfg)[pos][k] for k in ("x", "y")),
                           sensor_geometry(cfg)[pos]["angle"], box_in_front_of(pos, cfg, dist, half))


def test_two_readings_taken_together_are_compared_and_can_confirm():
    cfg = dict(CFG)
    d = track("R", cfg)
    rec = fusion.fuse(d, cfg, sensor_geometry(cfg), {"R": entry("R", cfg)}, {"R": 100.0}, 100.0, 0.165)
    assert rec is not None and rec["aligned"] is True
    assert rec["status"] == "confirmed"


def test_two_readings_taken_too_far_apart_are_refused_instead_of_called_a_disagreement():
    cfg = dict(CFG)
    d = track("R", cfg)
    rec = fusion.fuse(d, cfg, sensor_geometry(cfg), {"R": entry("R", cfg)}, {"R": 100.0 - 0.5}, 100.0, 0.165)
    assert rec["status"] == "unaligned" and rec["aligned"] is False
    assert "500 ms" in rec["why"]


def test_an_unaligned_record_is_never_fused_into_a_range():
    """The engine only fuses on "confirmed", so an unaligned record must not carry that status."""
    cfg = dict(CFG)
    d = track("R", cfg)
    rec = fusion.fuse(d, cfg, sensor_geometry(cfg), {"R": entry("R", cfg)}, {"R": 100.0 - 1.0}, 100.0, 0.165)
    assert rec["status"] != "confirmed"


def test_a_real_disagreement_inside_the_time_limit_is_still_reported_as_a_mismatch():
    cfg = dict(CFG)
    d = track("R", cfg)
    rec = fusion.fuse(d, cfg, sensor_geometry(cfg), {"R": 3.0}, {"R": 100.02}, 100.0, 0.165)
    assert rec["status"] == "mismatch", "fusion must not hide a disagreement by blaming the clock"


def test_the_lidar_timestamp_uncertainty_is_reported_not_silently_ignored():
    cfg = dict(CFG)
    d = track("R", cfg)
    rec = fusion.fuse(d, cfg, sensor_geometry(cfg), {"R": entry("R", cfg)}, {"R": 100.0}, 100.0, 0.165)
    assert rec["lidar_t_uncertainty_s"] == 0.165


def test_fusion_without_timestamps_behaves_as_it_did_in_1_0_to_1_2():
    cfg = dict(CFG)
    d = track("R", cfg)
    rec = fusion.fuse(d, cfg, sensor_geometry(cfg), {"R": entry("R", cfg)})
    assert rec["status"] == "confirmed" and rec["why"] == "not checked"


def test_an_aligned_beam_is_preferred_over_an_unaligned_one_that_agrees_better():
    """Two beams crossing one object: the usable comparison wins even if the stale one looks closer."""
    cfg = dict(CFG, tfl_L_x_m=0.0, tfl_L_y_m=0.0, tfl_L_yaw_deg=0.0,
               tfl_R_x_m=0.0, tfl_R_y_m=0.0, tfl_R_yaw_deg=0.0)
    geom = sensor_geometry(cfg)
    d = track("R", cfg)
    e = entry("R", cfg)
    rec = fusion.fuse(d, cfg, geom, {"R": e + 0.2, "L": e}, {"R": 100.0, "L": 99.0}, 100.0, 0.165)
    assert rec["sensor"] == "R" and rec["aligned"] is True


# ----------------------------------------------------------------- beam_range, for the cross-sensor check
def test_beam_range_selects_the_nearest_point_inside_the_cone():
    pts = [[1.0, 0.0, 1], [2.0, 0.0, 1], [0.0, 3.0, 1]]
    m, n = fusion.beam_range(pts, (0.0, 0.0), 0.0, 2.0, 12.0)
    assert m == pytest.approx(1.0) and n == 2


def test_beam_range_reports_nothing_rather_than_the_nearest_point_anywhere():
    pts = [[0.0, 3.0, 1]]
    m, n = fusion.beam_range(pts, (0.0, 0.0), 0.0, 2.0, 12.0)
    assert m is None and n == 0


def test_beam_range_respects_the_beam_width_setting():
    pts = [[2.0, 0.15, 1]]                              # about 4.3 degrees off the axis
    assert fusion.beam_range(pts, (0.0, 0.0), 0.0, 2.0, 12.0)[0] is None
    assert fusion.beam_range(pts, (0.0, 0.0), 0.0, 6.0, 12.0)[0] is not None


def test_beam_range_measures_from_the_sensors_own_origin_not_the_lidars():
    pts = [[3.0, 0.0, 1]]
    assert fusion.beam_range(pts, (1.0, 0.0), 0.0, 2.0, 12.0)[0] == pytest.approx(2.0)


def test_beam_range_ignores_a_point_beyond_the_range_limit():
    pts = [[20.0, 0.0, 1]]
    assert fusion.beam_range(pts, (0.0, 0.0), 0.0, 2.0, 12.0)[0] is None


def test_beam_range_handles_an_empty_frame():
    assert fusion.beam_range(None, (0.0, 0.0), 0.0) == (None, 0)
    assert fusion.beam_range([], (0.0, 0.0), 0.0) == (None, 0)


# ----------------------------------------------------------------- the geometry fix
def test_the_default_mounting_rotation_is_the_value_confirmed_on_this_unit():
    """CLAUDE.md records 90 degrees as the researcher's confirmed value. 0 rotates every scan point onto
    the wrong side of the vehicle, which is why fusion found nothing to agree with."""
    assert DEFAULTS["angle_offset_deg"] == 90.0


def test_the_vehicle_frame_round_trips_through_the_plot_frame():
    from backend.vehicle import to_plot, to_vehicle
    cfg = dict(CFG)
    for vx, vy in ((1.0, 0.0), (0.0, 2.0), (-1.5, 0.75)):
        px, py = to_plot(vx, vy, cfg)
        bx, by = to_vehicle(px, py, cfg)
        assert bx == pytest.approx(vx) and by == pytest.approx(vy)


def test_the_brief_s_bearings_hold_in_the_vehicle_frame():
    """Forward 0, left +90, right -90, rear 180."""
    import math
    from backend.vehicle import sector
    assert sector(1.0, 0.0) == "front"
    assert sector(math.cos(math.radians(90)), math.sin(math.radians(90))) == "left"
    assert sector(math.cos(math.radians(-90)), math.sin(math.radians(-90))) == "right"
    assert sector(-1.0, 0.0) == "rear"


# ----------------------------------------------------------------- the wrong-firmware trap
def test_the_old_side_table_is_named_as_wrong_firmware_not_a_dead_sensor():
    """The failure that cost two bench sessions: a Pico running a build from before a side correction.

    parse_line is right to refuse a reading whose id and side disagree, but refusing it silently looks
    exactly like two dead sensors, while the Pico's own lamps and display keep using the old sides.
    """
    from backend.rangefinders import side_mismatch
    lk, t = link(), 1000.0
    # what a pre-correction firmware sends: id 1 calls itself R, id 2 calls itself L
    for body in ("TFL,7,1234,1,R,234,800,OK", "TFL,7,1234,2,L,300,800,OK"):
        cs = 0
        for ch in body:
            cs ^= ord(ch)
        assert lk.handle_line("$%s*%02X" % (body, cs), now=t) is False
    assert lk.status.side_mismatches == {1: ("R", "L"), 2: ("L", "R")}
    assert side_mismatch("nonsense") is None


def test_a_sensor_that_agrees_with_the_table_raises_no_mismatch():
    lk, t = link(), 1000.0
    assert lk.handle_line(tfl(1, 1000, 1, 150), now=t) is True
    assert lk.status.side_mismatches == {}


def test_a_corrupt_line_is_not_blamed_on_the_firmware_version():
    lk, t = link(), 1000.0
    assert lk.handle_line("$TFL,garbage*00", now=t) is False
    assert lk.status.lines_bad == 1 and lk.status.side_mismatches == {}


# The verdict is cleared when the serial thread reopens the port, so a re-upload is believed. That lives in
# the thread's connect block and is exercised by test_link_over_loopback_serial_with_reconnect; a unit test
# that set and then read back the same dict would assert nothing, so there is none here.


# ----------------------------------------------------------------- the rear mismatch the researcher hit
def _rear_scene(engine, cfg, dist_m, kind):
    """A target `dist_m` along the REAR sensor's own beam, marked foreground (1) or background (0)."""
    import math
    import time
    from backend.vehicle import sensor_geometry
    g = sensor_geometry(cfg)["B"]
    a = math.radians(g["angle"])
    now = time.time()
    engine.frame = {"t": now, "t_wall": now,
                    "points": [[g["x"] + dist_m * math.cos(a), g["y"] + dist_m * math.sin(a), kind]]}
    engine.rf.inject_simulated({"B": dist_m}, now)
    engine.rf.status.state = "simulation"
    return now


def test_a_background_absorbed_target_is_explained_not_left_as_a_mystery():
    """The researcher's own test: a rear target the TF-Luna reads and the LiDAR side does not report.

    The LiDAR per-side figure uses FOREGROUND points only, and anything still for background_absorb_s is
    absorbed. The TF-Luna has no background model, so it keeps measuring. Without an explanation that looks
    like a sensor fault or a calibration error, and it is neither.
    """
    from backend.engine import Engine
    e = Engine()
    cfg = dict(e.cfg.get())
    _rear_scene(e, cfg, 2.0, kind=0)                 # kind 0 = absorbed into the background
    d = e.diagnostics()
    rear = d["disagreement"]["rear"]
    beam = [s for s in d["sensors"] if s["pos"] == "B"][0]

    assert rear["tfl_m"] == pytest.approx(2.0)
    assert rear["lidar_m"] is None, "the side figure is foreground-only, so it reports nothing"
    assert beam["lidar_beam_m"] == pytest.approx(2.0), \
        "but along the sensor's own beam, background included, the LiDAR does see it"
    assert "background model" in rear["explain"]
    assert "no background model" in rear["explain"]


def test_a_target_the_lidar_cannot_see_at_all_is_explained_differently():
    """No point along the beam is a different problem: the scan plane, or the mounting values."""
    from backend.engine import Engine
    e = Engine()
    cfg = dict(e.cfg.get())
    import time
    now = time.time()
    e.frame = {"t": now, "t_wall": now, "points": []}
    e.rf.inject_simulated({"B": 2.0}, now)
    e.rf.status.state = "simulation"
    rear = e.diagnostics()["disagreement"]["rear"]
    assert rear["tfl_m"] == pytest.approx(2.0) and rear["lidar_m"] is None
    assert "scan plane" in rear["explain"]
    assert "mounting values" in rear["explain"]


def test_the_beam_figure_is_the_one_comparable_with_the_tf_luna():
    from backend.engine import Engine
    e = Engine()
    cfg = dict(e.cfg.get())
    _rear_scene(e, cfg, 2.0, kind=1)                 # foreground, so both should report
    beam = [s for s in e.diagnostics()["sensors"] if s["pos"] == "B"][0]
    assert beam["beam_delta_m"] == pytest.approx(0.0, abs=0.01), \
        "measured along the same beam from the same origin, the two must agree"


def test_the_diagnostics_page_says_the_geometry_is_uncalibrated():
    """Both sensors are converted to a clearance using these numbers, so an error in them LOOKS like
    a sensor disagreement. The page has to say so."""
    from backend.engine import Engine
    e = Engine()
    note = e.diagnostics()["frames"]["geometry_note"]
    assert "UNCALIBRATED" in note
    assert "appears as a disagreement between the sensors" in note
