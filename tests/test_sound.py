"""Sound cadence: useful without nagging (Phase 8), and what it must never do.

SOFTWARE TESTS. No sound is produced and no device is touched: the scheduler only decides WHEN the
interface should play a pattern, and these tests drive it with injected levels and an injected clock.
Nothing here says anything about how loud or audible the real thing is.

The rules that matter most are the negative ones, and they are tested first: a cooldown, a Traffic Mode
hold and a mute must never silence a CRITICAL, lower a measured level, or touch the lamps.
"""
import pytest

from backend.alerting import AlertState, AudioScheduler, CRITICAL, LEVELS
from backend.config import DEFAULTS

CFG = dict(DEFAULTS)


def sched():
    return AudioScheduler()


def monitor(**sides):
    """A vehicle.monitor()-shaped result from {side: distance_or_None}."""
    out = {}
    for s in ("front", "left", "right", "rear"):
        m = sides.get(s)
        out[s] = {"level": 0, "nearest_m": m, "valid": m is not None, "source": "test",
                  "lidar_m": None, "tfl_m": m, "label": "SAFE", "sensor": None}
    return {"sides": out, "overall": 0, "overall_label": "SAFE"}


def settle(st, dist, cfg, t0, cycles=6, step=0.5, **ctx):
    """Run enough cycles for the rise filter and the release delay to reach a steady level."""
    t = t0
    out = None
    for _ in range(cycles):
        out = st.update(monitor(left=dist), {}, cfg, t, {"left": ctx} if ctx else None)
        t += step
    return out, t


# ----------------------------------------------------------------- the negative rules
def test_a_cooldown_never_silences_a_critical():
    a, t = sched(), 1000.0
    for _ in range(400):                        # far longer than alert_cooldown_s
        v = a.update(CRITICAL, False, False, CFG, t, scene=["left"])
        t += 0.1
    assert a.cooldown is False, "CRITICAL must never enter the cooldown"
    assert v["used_interval_ms"] == CFG["alert_interval_critical_ms"]


def test_a_critical_still_repeats_after_a_long_unchanged_stretch():
    a, t = sched(), 1000.0
    a.update(CRITICAL, False, True, CFG, t, calm=True, scene=["left"])
    first = a.play_seq
    for _ in range(300):
        t += 0.1
        a.update(CRITICAL, False, True, CFG, t, calm=True, scene=["left"])
    assert a.play_seq > first + 10, "a CRITICAL must keep sounding, Traffic Mode or not"


def test_muting_changes_nothing_but_the_enabled_flag():
    """The interface stops playing; the measured level, the lamps and the history are untouched."""
    st, t = AlertState(), 1000.0
    loud, _ = settle(st, 0.2, CFG, t)
    quiet_cfg = dict(CFG, alert_sound=False)
    st2 = AlertState()
    quiet, _ = settle(st2, 0.2, quiet_cfg, t)
    assert quiet["audio"]["enabled"] is False and loud["audio"]["enabled"] is True
    assert quiet["level"] == loud["level"] == 3
    assert quiet["sides"]["left"]["level"] == loud["sides"]["left"]["level"]
    assert quiet["risk"]["overall"] == loud["risk"]["overall"]


def test_the_cooldown_cannot_lower_a_measured_level():
    st, t = AlertState(), 1000.0
    out = None
    for _ in range(300):
        out = st.update(monitor(left=0.8), {}, CFG, t)     # inside danger, outside critical
        t += 0.1
    assert out["sides"]["left"]["level"] == 2, "the level is measured; cadence must not touch it"


# ----------------------------------------------------------------- cooldown behaviour
def test_an_unchanged_scene_slows_the_repeats_but_never_stops_them():
    a, t = sched(), 1000.0
    a.update(1, False, False, CFG, t, scene=["left"])
    assert a.cooldown is False
    t += CFG["alert_cooldown_s"] + 0.1
    v = a.update(1, False, False, CFG, t, scene=["left"])
    assert a.cooldown is True
    assert v["used_interval_ms"] > CFG["alert_interval_warning_ms"]
    assert v["used_interval_ms"] > 0, "slower, never silent"


def test_the_slowed_interval_is_capped():
    cfg = dict(CFG, alert_cooldown_factor=1000.0, alert_cooldown_max_ms=5000)
    a = sched()
    assert a.effective_interval_ms(1, cfg, cooldown=True) == 5000


def test_a_level_change_resets_the_cooldown_at_once():
    a, t = sched(), 1000.0
    a.update(1, False, False, CFG, t, scene=["left"])
    t += CFG["alert_cooldown_s"] + 1
    a.update(1, False, False, CFG, t, scene=["left"])
    assert a.cooldown is True
    a.update(2, False, False, CFG, t, scene=["left"])
    assert a.cooldown is False, "a worse level is a new situation"


def test_a_new_side_at_the_same_level_is_a_new_situation():
    a, t = sched(), 1000.0
    a.update(1, False, False, CFG, t, scene=["left"])
    t += CFG["alert_cooldown_s"] + 1
    a.update(1, False, False, CFG, t, scene=["left"])
    assert a.cooldown is True
    a.update(1, False, False, CFG, t, scene=["left", "right"])
    assert a.cooldown is False, "a second object must not inherit the first one's cooldown"


def test_an_escalation_resets_the_cooldown_and_plays_at_once():
    a, t = sched(), 1000.0
    a.update(1, False, False, CFG, t, scene=["left"])
    t += CFG["alert_cooldown_s"] + 1
    a.update(1, False, False, CFG, t, scene=["left"])
    assert a.cooldown is True
    before = a.play_seq
    t += 0.5
    a.update(1, True, False, CFG, t, scene=["left"])
    assert a.cooldown is False and a.play_seq == before + 1


def test_the_cooldown_applies_without_traffic_mode():
    """Traffic Mode is a manual switch; the cooldown is the part that always helps."""
    a, t = sched(), 1000.0
    a.update(1, False, False, CFG, t, scene=["left"])
    t += CFG["alert_cooldown_s"] + 0.1
    a.update(1, False, False, CFG, t, scene=["left"])
    assert a.cooldown is True


# ----------------------------------------------------------------- urgency from risk
def test_rising_risk_speeds_the_sound_up():
    a = sched()
    slow = a.effective_interval_ms(1, CFG, risk_level=1)
    fast = a.effective_interval_ms(1, CFG, risk_level=2)
    assert fast < slow
    assert fast == CFG["alert_interval_danger_ms"]


def test_risk_can_never_slow_the_sound_down():
    a = sched()
    assert a.effective_interval_ms(2, CFG, risk_level=0) == CFG["alert_interval_danger_ms"]
    assert a.effective_interval_ms(2, CFG, risk_level=1) == CFG["alert_interval_danger_ms"]


def test_urgency_can_be_switched_off():
    cfg = dict(CFG, alert_risk_urgency=False)
    a = sched()
    assert a.effective_interval_ms(1, cfg, risk_level=3) == CFG["alert_interval_warning_ms"]


def test_the_reason_says_why_the_cadence_changed():
    a, t = sched(), 1000.0
    a.update(1, False, False, CFG, t, risk_level=2, scene=["left"])
    assert "risk DANGER" in a.reason
    t += CFG["alert_cooldown_s"] + 1
    a.update(1, False, False, CFG, t, scene=["left"])
    t += 100
    a.update(1, False, False, CFG, t, scene=["left"])
    assert "scene unchanged" in a.reason


# ----------------------------------------------------------------- no overlapping beeps
def test_two_beeps_never_overlap():
    a, t = sched(), 1000.0
    a.update(2, False, False, CFG, t, scene=["left"])
    first = a.play_seq
    t += (CFG["alert_beep_ms"] - 10) / 1000.0        # still sounding
    v = a.update(3, False, False, CFG, t, scene=["left"])
    assert a.play_seq == first and v["suppressed"] is True
    assert "previous beep" in v["reason"]


def test_the_beep_plays_as_soon_as_the_previous_one_has_finished():
    a, t = sched(), 1000.0
    a.update(2, False, False, CFG, t, scene=["left"])
    first = a.play_seq
    t += (CFG["alert_beep_ms"] + CFG["alert_min_gap_ms"]) / 1000.0 + 0.001
    a.update(3, False, False, CFG, t, scene=["left"])
    assert a.play_seq == first + 1


def test_the_gap_is_short_enough_not_to_matter_for_an_escalation():
    assert CFG["alert_beep_ms"] + CFG["alert_min_gap_ms"] <= 250


# ----------------------------------------------------------------- Phase 9 scenarios, end to end
def test_scenario_a_a_pedestrian_walking_past_a_stopped_vehicle():
    """Beside the vehicle at a steady distance: keep measuring, stop repeating, never call it CRITICAL."""
    cfg = dict(CFG, traffic_mode=True)
    st, t = AlertState(), 1000.0
    out = None
    for _ in range(40):
        out = st.update(monitor(left=1.6), {}, cfg, t,
                        {"left": {"motion": "PASSING", "closing_mps": 0.0}})
        t += 0.5
    assert out["sides"]["left"]["level"] == 1, "a measured WARNING stays a WARNING"
    assert out["level"] < CRITICAL, "ordinary walking is never CRITICAL"
    assert out["audio"]["suppressed"] or out["audio"]["cooldown"], "it must stop nagging"
    assert out["monitor"]["sides"]["left"]["nearest_m"] == 1.6, "the distance is still reported"


def test_scenario_b_a_stopped_vehicle_at_a_stable_distance():
    cfg = dict(CFG, traffic_mode=True)
    st, t = AlertState(), 1000.0
    out, _ = settle(st, 0.9, cfg, t, cycles=40, step=0.5, motion="STATIONARY", closing_mps=0.0)
    assert out["sides"]["left"]["level"] == 2
    assert out["audio"]["suppressed"] or out["audio"]["cooldown"]
    assert out["risk"]["sides"]["left"]["risk"] in LEVELS


def test_scenario_c_an_approaching_vehicle_breaks_the_hold_and_sounds_faster():
    cfg = dict(CFG, traffic_mode=True)
    st, t = AlertState(), 1000.0
    for _ in range(30):                               # settle into a held, stable WARNING
        st.update(monitor(right=1.8), {}, cfg, t, {"right": {"motion": "STATIONARY", "closing_mps": 0.0}})
        t += 0.5
    held = st.audio.play_seq
    t += 0.5
    out = st.update(monitor(right=1.7), {}, cfg, t,
                    {"right": {"motion": "APPROACHING", "closing_mps": 1.2}})
    assert out["traffic"]["calm"] is False
    assert any("closing" in e for e in out["traffic"]["escalation"])
    assert st.audio.play_seq > held, "an approaching object must be heard immediately"


def test_scenario_d_passing_a_parked_car_does_not_nag():
    cfg = dict(CFG, traffic_mode=True)
    st, t = AlertState(), 1000.0
    out = None
    for _ in range(30):
        out = st.update(monitor(left=0.9), {}, cfg, t,
                        {"left": {"motion": "PASSING", "closing_mps": -0.1}})
        t += 0.5
    assert out["traffic"]["calm"] is True, "passing is not closing"
    assert out["audio"]["suppressed"] or out["audio"]["cooldown"]
    assert out["sides"]["left"]["level"] == 2, "the measurement is unchanged by the quiet"


def test_scenario_e_a_pedestrian_entering_the_path_is_escalated_not_predicted():
    cfg = dict(CFG, traffic_mode=True)
    st, t = AlertState(), 1000.0
    for _ in range(20):
        st.update(monitor(left=1.9), {}, cfg, t, {"left": {"motion": "PARALLEL", "closing_mps": 0.0}})
        t += 0.5
    before = st.audio.play_seq
    t += 0.5
    out = st.update(monitor(left=1.9), {}, cfg, t,
                    {"left": {"motion": "CROSSING", "closing_mps": None, "path_conflict": True}})
    assert any("corridor" in e for e in out["traffic"]["escalation"])
    assert st.audio.play_seq > before
    # uncertainty is shown, not resolved: no closing speed means no time to collision
    assert out["risk"]["sides"]["left"]["ttc_s"] is None


def test_a_critical_is_never_held_in_any_scenario():
    cfg = dict(CFG, traffic_mode=True)
    for motion in ("STATIONARY", "RECEDING", "PASSING", "PARALLEL", "APPROACHING", "UNCERTAIN"):
        st, t = AlertState(), 1000.0
        out = None
        for _ in range(30):
            out = st.update(monitor(left=0.2), {}, cfg, t, {"left": {"motion": motion, "closing_mps": 0.0}})
            t += 0.5
        assert out["level"] == CRITICAL
        assert out["audio"]["suppressed"] is False, motion
        assert out["audio"]["cooldown"] is False, motion
