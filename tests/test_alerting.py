"""Four-level alerts, hysteresis, temporal filtering, Traffic Mode and the audio scheduler.

These are automated software tests on synthetic distance values. No sensor and no hardware is involved.
"""
import pytest

from backend.alerting import CRITICAL, LEVELS, AlertState, raw_level, thresholds
from backend.config import DEFAULTS, migrate

CFG = dict(DEFAULTS)


def mon(front=None, left=None, right=None, rear=None):
    """A minimal vehicle.monitor()-shaped result built from clearances per side."""
    vals = {"front": front, "left": left, "right": right, "rear": rear}
    return {"sides": {s: {"nearest_m": v, "valid": v is not None, "source": "test" if v is not None else None,
                          "lidar_m": v, "tfl_m": None, "level": raw_level(v, s, CFG), "label": ""}
                      for s, v in vals.items()},
            "overall": max(raw_level(v, s, CFG) for s, v in vals.items()), "overall_label": ""}


def run(state, cfg, t0=1000.0, steps=1, dt=0.1, **sides):
    out = None
    for i in range(steps):
        out = state.update(mon(**sides), {}, cfg, t0 + i * dt)
    return out


# ----------------------------------------------------------------------------- level mapping
def test_four_levels_and_thresholds():
    assert LEVELS == ["SAFE", "WARNING", "DANGER", "CRITICAL"]
    assert [raw_level(d, "left", CFG) for d in (0.2, 0.5, 0.9, 1.0, 1.5, 2.0, 3.0)] == [3, 3, 2, 2, 1, 1, 0]
    assert raw_level(None, "left", CFG) == 0                      # no measurement is not a level


def test_per_side_thresholds_override_only_when_enabled():
    cfg = dict(CFG, alert_rear_critical_m=1.2, alert_rear_danger_m=2.0, alert_rear_warning_m=3.0)
    assert raw_level(1.0, "rear", cfg) == 2                       # per-side off: global thresholds apply
    cfg["alert_per_side"] = True
    assert raw_level(1.0, "rear", cfg) == 3                       # now inside the rear's own CRITICAL band
    assert raw_level(1.0, "left", cfg) == 2                       # other sides still use the global set
    assert thresholds("rear", cfg) == (3.0, 2.0, 1.2)
    cfg["alert_rear_danger_m"] = 0.0                              # 0 inherits the global value
    assert thresholds("rear", cfg)[1] == CFG["alert_danger_m"]


def test_renamed_settings_keep_the_users_measured_values():
    old = {"prox_danger_m": 0.4, "prox_warning_m": 0.9, "prox_caution_m": 1.8}
    new = migrate(old)
    assert (new["alert_critical_m"], new["alert_danger_m"], new["alert_warning_m"]) == (0.4, 0.9, 1.8)


# ----------------------------------------------------------------------------- filtering
def test_rise_to_critical_is_immediate_but_lesser_rises_are_confirmed():
    s = AlertState()
    assert run(s, CFG, left=1.5)["L"] == 0                        # first cycle: WARNING not yet confirmed
    assert run(s, CFG, t0=1000.1, left=1.5)["L"] == 1
    s2 = AlertState()
    assert run(s2, CFG, left=0.2)["L"] == CRITICAL                # CRITICAL is never delayed


def test_single_noisy_frame_does_not_raise_the_level():
    s = AlertState()
    run(s, CFG, left=5.0)
    assert s.update(mon(left=1.2), {}, CFG, 1000.1)["L"] == 0     # one stray near frame
    assert s.update(mon(left=5.0), {}, CFG, 1000.2)["L"] == 0     # back to clear: never reported


def test_hysteresis_and_release_delay_before_a_level_drops():
    cfg = dict(CFG)
    s = AlertState()
    run(s, cfg, steps=3, left=0.8)                                # settle in DANGER
    assert s.sides["left"].level == 2
    # just outside the DANGER threshold but inside the hysteresis band: no drop, however long it lasts
    for i in range(30):
        s.update(mon(left=1.05), {}, cfg, 1001.0 + i * 0.1)
    assert s.sides["left"].level == 2
    # clear of threshold + hysteresis, but not yet for alert_release_s
    assert s.update(mon(left=1.5), {}, cfg, 1010.0)["L"] == 2
    assert s.update(mon(left=1.5), {}, cfg, 1010.5)["L"] == 2
    assert s.update(mon(left=1.5), {}, cfg, 1011.1)["L"] == 1     # released after 1 s
    assert s.sides["left"].raw == 1


def test_a_closing_tracked_object_can_raise_a_side_but_never_lower_it():
    s = AlertState()
    for i in range(3):
        s.update(mon(left=0.8), {"left": 1}, CFG, 1000.0 + i * 0.1)
    assert s.sides["left"].level == 2                             # the track's level 1 did not pull DANGER down
    s2 = AlertState()
    for i in range(3):
        s2.update(mon(left=9.0), {"rear": 2}, CFG, 1000.0 + i * 0.1)
    assert s2.sides["rear"].level == 2                            # ...and it can raise a clear side


def test_invalid_measurement_is_not_reported_as_safe():
    s = AlertState()
    a = run(s, CFG, left=None)
    assert a["sides"]["left"]["valid"] is False and a["sides"]["left"]["level"] == 0


# ----------------------------------------------------------------------------- traffic mode
def test_traffic_mode_holds_stable_repeats_but_never_the_first_beep():
    cfg = dict(CFG, traffic_mode=True)
    s = AlertState()
    a = run(s, cfg, steps=2, left=0.8)                            # rises to DANGER
    assert a["audio"]["play_seq"] == 1 and a["audio"]["suppressed"] is False
    seq = a["audio"]["play_seq"]
    for i in range(40):                                           # 4 s of an unchanged, stable obstacle
        a = s.update(mon(left=0.8), {}, cfg, 1001.0 + i * 0.1)
    assert a["audio"]["play_seq"] == seq and a["audio"]["suppressed"] is True
    assert a["S"] == 2 and a["label"] == "DANGER"                  # the LEVEL is untouched by Traffic Mode


def test_traffic_mode_escalates_on_a_rapidly_closing_object():
    cfg = dict(CFG, traffic_mode=True)
    s = AlertState()
    run(s, cfg, steps=3, left=0.9)
    seq = s.audio.play_seq
    for i in range(20):                                           # stable: held
        s.update(mon(left=0.9), {}, cfg, 1001.0 + i * 0.1)
    assert s.audio.play_seq == seq
    a = s.update(mon(left=0.7), {}, cfg, 1003.1)                  # 0.2 m closer in 0.1 s = 2 m/s
    assert a["audio"]["play_seq"] > seq and a["traffic"]["escalation"]


def test_traffic_mode_never_suppresses_critical():
    cfg = dict(CFG, traffic_mode=True)
    s = AlertState()
    run(s, cfg, left=0.2)
    seq = s.audio.play_seq
    for i in range(30):
        a = s.update(mon(left=0.2), {}, cfg, 1001.0 + i * 0.1)
    assert a["S"] == CRITICAL and a["audio"]["suppressed"] is False and s.audio.play_seq > seq


def test_no_mode_can_turn_a_measured_danger_into_safe():
    """The spec's hard rule: Traffic Mode and the optimization profile are not inputs to the level."""
    for extra in ({}, {"traffic_mode": True}, {"opt_profile": "performance"}, {"alert_sound": False},
                  {"traffic_mode": True, "opt_profile": "performance", "alert_sound": False}):
        cfg = dict(CFG, **extra)
        s = AlertState()
        a = run(s, cfg, steps=3, left=0.8, right=0.2)
        assert a["sides"]["left"]["level"] == 2, extra
        assert a["sides"]["right"]["level"] == CRITICAL, extra
        assert a["S"] == CRITICAL and a["label"] == "CRITICAL", extra


# ----------------------------------------------------------------------------- audio scheduling
def test_audio_repeats_at_the_configured_interval_not_per_packet():
    cfg = dict(CFG, alert_interval_danger_ms=600)
    s = AlertState()
    run(s, cfg, steps=2, left=0.8)
    first = s.audio.play_seq
    plays = 0
    for i in range(30):                                           # 3 s at 10 Hz = 30 packets
        before = s.audio.play_seq
        s.update(mon(left=0.8), {}, cfg, 1001.0 + i * 0.1)
        plays += s.audio.play_seq > before
    assert 4 <= plays <= 6                                        # ~every 600 ms, not 30 times
    assert s.audio.play_seq == first + plays


def test_audio_is_silent_when_safe_and_level_change_plays_at_once():
    cfg = dict(CFG)
    s = AlertState()
    a = run(s, cfg, left=9.0)
    assert a["audio"]["level"] == 0 and a["audio"]["play_seq"] == 0
    a = run(s, cfg, t0=1001.0, left=0.2)
    assert a["audio"]["level"] == CRITICAL and a["audio"]["play_seq"] == 1


def test_muting_changes_nothing_but_the_sound():
    s_on, s_off = AlertState(), AlertState()
    a_on = run(s_on, dict(CFG, alert_sound=True), steps=3, left=0.3)
    a_off = run(s_off, dict(CFG, alert_sound=False), steps=3, left=0.3)
    assert a_on["S"] == a_off["S"] == CRITICAL
    assert a_off["audio"]["enabled"] is False and a_on["audio"]["enabled"] is True
    assert a_off["audio"]["play_seq"] == a_on["audio"]["play_seq"]   # the scheduler still runs; the UI is silent


def test_thresholds_are_reported_so_the_ui_can_show_them():
    a = run(AlertState(), CFG, left=9.0)
    assert a["thresholds"]["left"] == {"warning": pytest.approx(2.0), "danger": pytest.approx(1.0),
                                       "critical": pytest.approx(0.5)}
