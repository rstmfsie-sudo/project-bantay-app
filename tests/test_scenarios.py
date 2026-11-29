"""The three scripted simulation scenarios (Phase 15).

SIMULATED TESTS. Every position here comes from a script, not a sensor, and the tests check two different
things: that the machinery is repeatable and controllable, and that each scenario actually produces the
situation its own timeline claims it does. A scenario whose description did not match its script would be a
worse kind of wrong than no scenario at all, because it would be quoted in a report.

Nothing here is evidence about real hardware.
"""
import math

import pytest

from backend import scenarios as sc
from backend import vehicle
from backend.config import DEFAULTS

CFG = dict(DEFAULTS)


def runner(scenario="urban", speed=None):
    r = sc.Runner()
    r.control("start", scenario, speed)
    return r


def at(scenario, t):
    return {o["kind"] + str(o["index"]): o for o in sc.objects_at(scenario, t)}


def clearance_to(o, cfg=CFG):
    """Distance from the vehicle body to a scripted object's centre, as vehicle.monitor would measure it."""
    return vehicle.clearance(o["x"], o["y"], cfg)


# ----------------------------------------------------------------- repeatability
@pytest.mark.parametrize("sid", sc.ORDER)
def test_the_same_scenario_at_the_same_time_is_always_the_same_scene(sid):
    """The whole reason these exist: two runs can be compared."""
    for t in (0.0, 3.3, 12.5, 25.0, 39.9):
        assert sc.objects_at(sid, t) == sc.objects_at(sid, t)


@pytest.mark.parametrize("sid", sc.ORDER)
def test_two_runners_agree_step_for_step(sid):
    a, b = runner(sid), runner(sid)
    for _ in range(40):
        a.tick(0.5)
        b.tick(0.5)
        assert a.objects() == b.objects()
        assert a.view()["t_s"] == b.view()["t_s"]


@pytest.mark.parametrize("sid", sc.ORDER)
def test_a_position_is_held_before_the_first_and_after_the_last_waypoint(sid):
    """A standing object must stand, not drift off the end of its script.

    Positions only: the velocity at t=0 looks FORWARD into the first segment, so it is rightly non-zero
    there while the position is still the starting one.
    """
    xy = lambda objs: [(o["index"], o["x"], o["y"]) for o in objs]
    end = sc.SCENARIOS[sid]["duration_s"]
    assert xy(sc.objects_at(sid, -5.0)) == xy(sc.objects_at(sid, 0.0))
    assert xy(sc.objects_at(sid, 10_000.0)) == xy(sc.objects_at(sid, end + 1.0)) == xy(sc.objects_at(sid, end))


# ----------------------------------------------------------------- controls
def test_pausing_stops_the_clock_exactly():
    r = runner("approach")
    r.tick(6.0)
    r.control("pause")
    r.tick(100.0)
    assert r.view()["t_s"] == 6.0 and r.view()["running"] is False


def test_resuming_carries_on_from_where_it_paused():
    r = runner("approach")
    r.tick(6.0)
    r.control("pause")
    r.control("resume")
    r.tick(1.5)
    assert r.view()["t_s"] == pytest.approx(7.5)


def test_reset_returns_to_the_start_without_discarding_the_scenario():
    r = runner("crossing")
    r.tick(10.0)
    v = r.control("reset")
    assert v["t_s"] == 0.0 and v["running"] is False and v["scenario"] == "crossing"


def test_restart_runs_it_again_from_zero():
    r = runner("urban")
    r.tick(10.0)
    v = r.control("restart")
    assert v["t_s"] == 0.0 and v["running"] is True and v["runs"] == 2


def test_stop_clears_the_scenario_altogether():
    r = runner("urban")
    v = r.control("stop")
    assert v["active"] is False and v["scenario"] is None and v["objects"] == []


def test_the_speed_multiplier_scales_the_clock_and_nothing_else():
    slow, fast = runner("urban", 1.0), runner("urban", 2.0)
    slow.tick(4.0)
    fast.tick(2.0)
    assert slow.view()["t_s"] == pytest.approx(fast.view()["t_s"])
    assert slow.objects() == fast.objects(), "the same scenario time means the same scene"


def test_a_scenario_finishes_at_its_own_duration_and_stops():
    r = runner("urban")
    r.tick(10_000.0)
    v = r.view()
    assert v["finished"] is True and v["running"] is False
    assert v["t_s"] == sc.SCENARIOS["urban"]["duration_s"]
    assert v["progress"] == pytest.approx(1.0)


def test_resuming_a_finished_scenario_does_not_restart_it():
    r = runner("urban")
    r.tick(10_000.0)
    r.control("resume")
    assert r.view()["running"] is False, "use restart, which is explicit"


def test_a_paused_scenario_still_reports_its_scene():
    r = runner("crossing")
    r.tick(12.0)
    r.control("pause")
    assert len(r.view()["objects"]) == len(sc.SCENARIOS["crossing"]["objects"])


@pytest.mark.parametrize("bad", ["", "go", "START", "delete"])
def test_an_unknown_action_is_refused(bad):
    with pytest.raises(ValueError):
        sc.Runner().control(bad)


def test_an_unknown_scenario_is_refused():
    with pytest.raises(ValueError):
        sc.Runner().control("start", "does-not-exist")


@pytest.mark.parametrize("bad", [0.0, 0.1, 10.0, -1.0])
def test_a_speed_outside_the_allowed_range_is_refused(bad):
    with pytest.raises(ValueError):
        sc.Runner().control("start", "urban", bad)


def test_resuming_with_nothing_selected_says_so():
    with pytest.raises(ValueError):
        sc.Runner().control("resume")


# ----------------------------------------------------------------- the timeline
@pytest.mark.parametrize("sid", sc.ORDER)
def test_the_timeline_is_in_order_and_inside_the_duration(sid):
    ts = [e["t_s"] for e in sc.events_upto(sid, 0.0)]
    assert ts == sorted(ts)
    assert max(ts) <= sc.SCENARIOS[sid]["duration_s"]


@pytest.mark.parametrize("sid", sc.ORDER)
def test_events_are_marked_as_they_pass(sid):
    events = sc.SCENARIOS[sid]["events"]
    mid = events[len(events) // 2][0]
    marked = [e for e in sc.events_upto(sid, mid) if e["passed"]]
    assert marked and len(marked) <= len(events)
    assert all(e["passed"] is False for e in sc.events_upto(sid, -1.0))


def test_the_timeline_describes_the_script_not_a_detection():
    v = runner("urban").view()
    assert "describes what the SCRIPT is doing, not what the app detected" in v["note"]


# ----------------------------------------------------------------- it is always labelled as simulated
@pytest.mark.parametrize("sid", sc.ORDER)
def test_every_view_carries_the_simulation_banner(sid):
    v = runner(sid).view()
    assert v["simulated"] is True
    assert v["banner"] == "SIMULATION - NOT REAL HARDWARE DATA"
    assert "never overwrite a live measurement" in v["note"] or "can never overwrite" in v["note"]


def test_a_loaded_scenario_is_not_rendered_while_the_source_is_real_hardware():
    from backend.engine import Engine
    e = Engine()
    e.cfg.update({"source": "simulation"})
    e.simulation_control("start", "urban")
    assert e.simulation_state()["rendering"] is True
    e.cfg.update({"source": "serial"})
    st = e.simulation_state()
    assert st["rendering"] is False
    assert "nothing is being rendered" in st["blocked"]


def test_the_catalogue_describes_all_three_scenarios():
    cat = sc.catalogue()
    assert [c["id"] for c in cat] == list(sc.ORDER)
    for c in cat:
        assert c["name"] and c["summary"] and c["objects"] >= 1 and c["events"] >= 3
        assert c["duration_s"] > 0


# ----------------------------------------------------------------- each scenario does what it says
def test_urban_keeps_a_steady_car_and_walks_a_pedestrian_past():
    """Scenario 1: nothing should be getting worse, which is what the quiet is supposed to be based on."""
    car_early = at("urban", 2.0)["car0"]
    car_late = at("urban", 30.0)["car0"]
    assert car_early["x"] == car_late["x"] and car_early["y"] == car_late["y"], "the parked car never moves"
    assert car_early["moving"] is False

    ped_start = at("urban", 1.0)["pedestrian1"]
    ped_mid = at("urban", 10.0)["pedestrian1"]
    assert ped_start["x"] < ped_mid["x"], "the pedestrian walks forward past the vehicle"
    assert ped_start["y"] == pytest.approx(ped_mid["y"]), "...parallel, at a constant distance on the left"
    assert ped_start["y"] > 0, "left is +y in the vehicle frame"
    assert 0.3 <= ped_mid["speed_mps"] <= 1.8, "a normal walking pace"


def test_urban_brings_a_motorcycle_up_from_behind_only_after_the_pedestrian_has_gone():
    early = at("urban", 5.0)["motorcycle2"]
    assert early["x"] < -10.0 and early["moving"] is False, "it waits off-scene at first"
    later = at("urban", 25.0)["motorcycle2"]
    assert later["speed_mps"] > 2.0 and later["vx"] > 0, "then closes from behind"


def test_approach_closes_on_the_right_then_the_left_then_the_rear():
    """Scenario 2: one side at a time, each ending inside the danger threshold."""
    w, d, c = vehicle.thresholds("right", CFG) if hasattr(vehicle, "thresholds") else (2.0, 1.0, 0.5)
    right = at("approach", 12.0)["car0"]
    assert right["y"] < 0, "right is -y"
    assert clearance_to(right) < 1.0, "it ends up inside the danger threshold"

    left_waiting = at("approach", 5.0)["car1"]
    assert left_waiting["y"] > 10.0 and left_waiting["moving"] is False
    left_closed = at("approach", 27.0)["car1"]
    assert 0 < left_closed["y"] < 1.0, "then closes on the left"

    rear_waiting = at("approach", 10.0)["motorcycle2"]
    assert rear_waiting["x"] < -10.0 and rear_waiting["moving"] is False
    rear_closed = at("approach", 40.0)["motorcycle2"]
    assert rear_closed["x"] > -1.0 and rear_closed["x"] < 0, "the rear object ends up behind and close"


def test_approach_distances_fall_monotonically_while_a_side_is_closing():
    prev = None
    for t in range(0, 13):
        o = at("approach", float(t))["car0"]
        dist = abs(o["y"])
        if prev is not None:
            assert dist <= prev + 1e-9, f"the right side must only get nearer at t={t}"
        prev = dist


def test_approach_closing_speed_is_measurable_and_positive_while_it_closes():
    o = at("approach", 6.0)["car0"]
    # the object moves towards y = 0 from negative y, so vy is positive and the range is shrinking
    assert o["vy"] > 0.2
    assert o["speed_mps"] > 0.2


def test_crossing_goes_parallel_then_across_then_stops():
    """Scenario 3: the point is that the movement becomes genuinely ambiguous, not that it is predictable."""
    par = at("crossing", 4.0)["pedestrian0"]
    assert par["y"] > 2.0 and par["vx"] > 0.5 and abs(par["vy"]) < 0.2, "walking parallel on the left"

    cross = at("crossing", 14.0)["pedestrian0"]
    assert cross["vy"] < -0.2, "then moving to its right, across the front"

    stopped = at("crossing", 20.0)["pedestrian0"]
    assert stopped["speed_mps"] < 0.05 and stopped["moving"] is False, "then stops"

    back = at("crossing", 24.0)["pedestrian0"]
    assert back["vy"] > 0.1, "then steps back, which is the ambiguous part"

    standing = at("crossing", 35.0)["pedestrian0"]
    assert standing["moving"] is False


def test_crossing_passes_in_front_of_the_vehicle_not_through_it():
    """A script that put a pedestrian inside the vehicle body would be nonsense, not a hard test case."""
    for t in [t / 2 for t in range(0, 80)]:
        o = at("crossing", t)["pedestrian0"]
        assert clearance_to(o) >= 0.0
        assert o["x"] > CFG["vehicle_length_m"] / 2 - 2.0 or abs(o["y"]) > CFG["vehicle_width_m"] / 2


def test_crossing_keeps_a_parked_car_so_the_scene_is_never_empty():
    for t in (0.0, 20.0, 39.0):
        car = at("crossing", t)["car1"]
        assert car["moving"] is False and car["y"] < 0


def test_every_scenario_has_an_object_within_sensor_range_at_the_start():
    """A scenario that begins with nothing visible wastes the first seconds of every run."""
    for sid in sc.ORDER:
        dists = [math.hypot(o["x"], o["y"]) for o in sc.objects_at(sid, 0.5)]
        assert min(dists) <= 8.0, sid
