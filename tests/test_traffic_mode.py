"""Traffic Mode: the ten scenarios of the version 1.2 specification.

SIMULATED TESTS. Every distance, closing speed and object class below is a value this file makes up to
drive the state machine. Nothing here is a sensor reading, a recorded scan or a physical road test, and
none of it says anything about how the system behaves on a real vehicle.

What each scenario checks is the same pair of promises:
  * Traffic Mode may only reduce repeated NON-CRITICAL sounds while the scene is stable.
  * Detection, the measured distance, the measured level, the visual warning and CRITICAL are untouched.
"""
import pytest

from backend.alerting import CRITICAL, LEVELS, RISK_UNKNOWN, AlertState, raw_level
from backend.config import DEFAULTS

CFG = dict(DEFAULTS, traffic_mode=True, alert_approach_mps=0.30)
CFG_OFF = dict(CFG, traffic_mode=False)


def mon(**sides):
    """vehicle.monitor()-shaped measurement from a clearance per side."""
    vals = {s: sides.get(s) for s in ("front", "left", "right", "rear")}
    return {"sides": {s: {"nearest_m": v, "valid": v is not None, "source": "test" if v is not None else None,
                          "lidar_m": v, "tfl_m": None, "level": raw_level(v, s, CFG), "label": ""}
                      for s, v in vals.items()},
            "overall": max(raw_level(v, s, CFG) for s, v in vals.items()), "overall_label": ""}


def ctx(side, motion="UNCERTAIN", closing=None, conflict=False, category=None, track=None):
    return {side: {"motion": motion, "closing_mps": closing, "path_conflict": conflict,
                   "category": category, "track_id": track, "class_method": "rule_based" if category else None}}


def drive(state, cfg, steps, dt=0.1, t0=1000.0, context=None, **sides):
    """Run `steps` cycles with the same measurement; returns the last alert record."""
    out = None
    for i in range(steps):
        out = state.update(mon(**sides), {}, cfg, t0 + i * dt, context)
    return out


def plays(state, cfg, steps, dt=0.1, t0=1000.0, context=None, **sides):
    """How many times the audio pattern would be played over `steps` cycles."""
    seq0 = state.audio.play_seq
    drive(state, cfg, steps, dt, t0, context, **sides)
    return state.audio.play_seq - seq0


# --------------------------------------------------------------- 1. pedestrian walking normally
def test_scenario_1_a_pedestrian_walking_normally_is_tracked_but_not_beeped_at_repeatedly():
    s = AlertState()
    c = ctx("left", motion="PASSING", closing=0.05, category="pedestrian", track=7)
    a = drive(s, CFG, 30, context=c, left=1.5)        # 1.5 m: inside WARNING, outside DANGER
    assert a["sides"]["left"]["level"] == 1, "the measurement is unchanged and still warns"
    assert a["sides"]["left"]["nearest_m"] == 1.5
    assert a["risk"]["sides"]["left"]["category"] == "pedestrian"
    assert a["risk"]["sides"]["left"]["risk"] == LEVELS[1], "normal walking must not become DANGER"
    assert a["audio"]["suppressed"] is True and a["traffic"]["holding"] is True

    n = plays(AlertState(), CFG, 60, context=c, left=1.5)
    n_off = plays(AlertState(), CFG_OFF, 60, context=c, left=1.5)
    assert n < n_off, "Traffic Mode must reduce the repeats"
    assert n >= 1, "the first warning of a level change is always played"


def test_scenario_1_an_unclassifiable_pedestrian_is_not_declared_safe():
    s = AlertState()
    a = drive(s, CFG, 5, context=ctx("left", motion="UNCERTAIN"), left=None)
    assert a["sides"]["left"]["valid"] is False
    assert a["risk"]["sides"]["left"]["risk"] == RISK_UNKNOWN, "no data is UNKNOWN, never SAFE"


# --------------------------------------------------------------- 2. stopped in traffic
def test_scenario_2_a_vehicle_holding_a_steady_distance_keeps_its_measurement_and_loses_only_repeats():
    s = AlertState()
    c = ctx("rear", motion="STATIONARY", closing=0.0, category="car", track=3)
    a = drive(s, CFG, 40, context=c, rear=0.9)
    assert a["sides"]["rear"]["level"] == 2 and a["sides"]["rear"]["nearest_m"] == 0.9
    assert a["label"] == "DANGER", "the visual warning stays at the measured level"
    assert a["audio"]["suppressed"] is True
    assert a["risk"]["sides"]["rear"]["risk"] == "DANGER"


def test_scenario_2_the_same_vehicle_starting_to_close_breaks_the_hold():
    s = AlertState()
    drive(s, CFG, 20, context=ctx("rear", motion="STATIONARY", closing=0.0), rear=0.9)
    before = s.audio.play_seq
    a = drive(s, CFG, 3, t0=1002.0, context=ctx("rear", motion="APPROACHING", closing=0.8), rear=0.9)
    assert s.audio.play_seq > before, "an approaching object must be heard again"
    assert a["audio"]["suppressed"] is False
    assert any("closing" in r for r in a["traffic"]["escalation"])


# --------------------------------------------------------------- 3. passing a parked vehicle
def test_scenario_3_passing_a_parked_vehicle_does_not_repeat_danger_alerts():
    s = AlertState()
    c = ctx("right", motion="PASSING", closing=0.1, category="car", track=11)
    n = plays(s, CFG, 50, context=c, right=0.8)
    assert n <= 2, f"passing a parked car should not keep beeping, got {n} plays"
    a = s.update(mon(right=0.8), {}, CFG, 1010.0, c)
    assert a["sides"]["right"]["level"] == 2, "the real clearance is still reported"
    assert a["risk"]["sides"]["right"]["motion"] == "PASSING"


def test_scenario_3_a_validated_risk_while_passing_still_escalates():
    s = AlertState()
    drive(s, CFG, 20, context=ctx("right", motion="PASSING", closing=0.1), right=0.8)
    before = s.audio.play_seq
    a = drive(s, CFG, 3, t0=1002.0, context=ctx("right", motion="PASSING", closing=0.1, conflict=True), right=0.8)
    assert s.audio.play_seq > before
    assert any("corridor" in r for r in a["traffic"]["escalation"])


# --------------------------------------------------------------- 4-6. approaching vehicle, per side
@pytest.mark.parametrize("side", ["left", "right", "rear"])
def test_scenarios_4_to_6_an_approaching_vehicle_raises_the_risk_and_is_heard(side):
    s = AlertState()
    c = ctx(side, motion="APPROACHING", closing=1.4, category="car", track=5)
    a = drive(s, CFG, 10, context=c, **{side: 1.5})
    assert a["sides"][side]["level"] == 1, "measured level comes from the distance alone"
    assert a["risk"]["sides"][side]["risk"] == "DANGER", "closing fast raises the RISK one step"
    assert a["risk"]["sides"][side]["closing_mps"] == 1.4
    assert a["audio"]["suppressed"] is False, "an approaching vehicle is never held back"
    assert a["traffic"]["calm"] is False
    assert plays(AlertState(), CFG, 40, context=c, **{side: 1.5}) >= 2


def test_an_approaching_object_never_reaches_critical_risk_on_speed_alone():
    s = AlertState()
    a = drive(s, CFG, 10, context=ctx("left", motion="APPROACHING", closing=9.0), left=1.1)
    assert a["sides"]["left"]["level"] == 1
    assert a["risk"]["sides"]["left"]["risk"] == "DANGER", "risk is capped: only a measured distance is CRITICAL"


# --------------------------------------------------------------- 7. pedestrian entering the path
def test_scenario_7_a_pedestrian_entering_the_vehicle_path_is_warned_about_before_it_is_close():
    s = AlertState()
    c = ctx("front", motion="CROSSING", closing=0.2, conflict=True, category="pedestrian", track=9)
    a = drive(s, CFG, 10, context=c, front=4.0)          # 4 m: outside every threshold
    assert a["sides"]["front"]["level"] == 0, "the measured level is honest: 4 m is clear"
    assert a["risk"]["sides"]["front"]["risk"] == "WARNING", "but the path conflict is reported as risk"
    assert "corridor" in a["risk"]["sides"]["front"]["why"]
    assert a["risk"]["sides"]["front"]["category"] == "pedestrian"


def test_scenario_7_an_uncertain_trajectory_is_not_called_safe():
    s = AlertState()
    a = drive(s, CFG, 10, context=ctx("front", motion="UNCERTAIN", closing=None), front=1.6)
    assert a["sides"]["front"]["level"] == 1
    assert "not yet determined" in a["risk"]["sides"]["front"]["why"]


# --------------------------------------------------------------- 8. stable non-critical object
def test_scenario_8_a_stable_non_critical_object_is_held_but_still_shown():
    s = AlertState()
    c = ctx("left", motion="STATIONARY", closing=0.0, category="car", track=2)
    a = drive(s, CFG, 60, context=c, left=1.2)
    assert a["audio"]["suppressed"] is True and "Traffic Mode" in a["audio"]["reason"]
    assert a["L"] == 1 and a["label"] == "WARNING", "the visual warning is unaffected"
    assert a["monitor"]["sides"]["left"]["nearest_m"] == 1.2


# --------------------------------------------------------------- 9. rapidly approaching object
def test_scenario_9_a_rapidly_approaching_object_is_escalated_every_cycle_it_closes():
    s = AlertState()
    c = ctx("rear", motion="APPROACHING", closing=6.0, category="car", track=4)
    a = drive(s, CFG, 20, context=c, rear=1.8)
    assert a["audio"]["suppressed"] is False
    assert a["traffic"]["escalation"], "escalation must be reported, not silently handled"
    assert plays(AlertState(), CFG, 20, context=c, rear=1.8) >= 2


# --------------------------------------------------------------- 10. critical proximity
def test_scenario_10_critical_is_never_held_by_traffic_mode():
    s = AlertState()
    c = ctx("left", motion="STATIONARY", closing=0.0, category="car", track=1)
    a = drive(s, CFG, 40, context=c, left=0.3)
    assert a["sides"]["left"]["level"] == CRITICAL and a["label"] == "CRITICAL"
    assert a["audio"]["suppressed"] is False, "a CRITICAL sound must never be suppressed"
    assert a["risk"]["sides"]["left"]["risk"] == "CRITICAL"
    on = plays(AlertState(), CFG, 40, context=c, left=0.3)
    off = plays(AlertState(), CFG_OFF, 40, context=c, left=0.3)
    assert on == off, "Traffic Mode must not change how often CRITICAL is played"


def test_critical_is_immediate_even_with_a_calm_classification():
    s = AlertState()
    a = s.update(mon(left=0.2), {}, CFG, 1000.0, ctx("left", motion="RECEDING", closing=-2.0, category="car"))
    assert a["sides"]["left"]["level"] == CRITICAL, "no confirmation delay and no mode may postpone CRITICAL"
    assert a["audio"]["play_seq"] == 1


# --------------------------------------------------------------- separation guarantees
def test_risk_is_never_lower_than_the_measured_level():
    """The core safety rule: context may raise attention, never lower it."""
    for dist, lvl in ((0.3, 3), (0.9, 2), (1.5, 1), (5.0, 0)):
        for motion in ("STATIONARY", "RECEDING", "PASSING", "PARALLEL", "APPROACHING", "UNCERTAIN", "CROSSING"):
            for traffic in (True, False):
                s = AlertState()
                cfg = dict(CFG, traffic_mode=traffic)
                a = drive(s, cfg, 4, context=ctx("left", motion=motion, closing=-5.0), left=dist)
                assert a["sides"]["left"]["level"] == lvl
                risk = a["risk"]["sides"]["left"]["risk"]
                assert risk != RISK_UNKNOWN
                assert LEVELS.index(risk) >= lvl, f"{motion}/{traffic} lowered risk {risk} below {LEVELS[lvl]}"


def test_class_motion_and_risk_are_three_separate_outputs():
    s = AlertState()
    a = drive(s, CFG, 6, context=ctx("left", motion="APPROACHING", closing=1.0, category="bicycle", track=8),
              left=1.4)
    side = a["risk"]["sides"]["left"]
    assert side["category"] == "bicycle"                 # object class
    assert side["motion"] == "APPROACHING"               # motion state
    assert side["risk"] == "DANGER"                      # risk state
    assert a["sides"]["left"]["level"] == 1              # measured proximity, separate from all three


def test_the_app_never_claims_to_know_the_vehicles_own_movement():
    s = AlertState()
    a = drive(s, CFG, 3, context=ctx("left", motion="STATIONARY", closing=0.0), left=1.2)
    assert a["traffic"]["vehicle_motion"] == RISK_UNKNOWN
    assert "no speed, GPS, encoder or IMU" in a["traffic"]["note"]
