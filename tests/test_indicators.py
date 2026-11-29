"""Directional indicator lamps (backend/indicators.py).

SOFTWARE TESTS of the lamp logic only. No lamp is lit here and no GPIO is driven: the two 22 mm indicators
are soldered but electrically unverified, so these tests check what the app WOULD drive, and that it drives
nothing at all while the outputs are disabled.
"""
import pytest

from backend import indicators as ind
from backend.config import DEFAULTS

CFG = dict(DEFAULTS)
ON = dict(CFG, ind_outputs_enabled=True)


def sides(left=0, right=0, rear=0, front=0, valid=True):
    return {s: {"level": lv, "valid": valid and lv >= 0}
            for s, lv in (("left", left), ("right", right), ("rear", rear), ("front", front))}


# ----------------------------------------------------------------- colour per level
@pytest.mark.parametrize("level,color", [(0, ind.GREEN), (1, ind.YELLOW), (2, ind.RED), (3, ind.RED)])
def test_each_level_has_its_own_colour(level, color):
    p = ind.plan(sides(left=level, rear=0), 0, CFG)
    assert p["left"]["color"] == color


def test_the_default_keeps_the_rear_off_the_side_lamps():
    """The two lamps answer "which side", so by default only their own sensor drives them."""
    from backend.config import DEFAULTS
    assert DEFAULTS["ind_rear_mode"] == "off"


def test_critical_is_a_rapid_red_blink_and_danger_is_steady_red():
    crit = [ind.plan(sides(left=3), ms, CFG)["left"]["on"] for ms in range(0, 400, 20)]
    assert any(crit) and not all(crit), "CRITICAL must blink"
    assert all(ind.plan(sides(left=2), ms, CFG)["left"]["on"] for ms in range(0, 400, 20)), "DANGER is steady"
    assert ind.plan(sides(left=3), 0, CFG)["left"]["blink"] is True


def test_warning_blinks_slower_than_critical():
    def period(level):
        seq = [ind.plan(sides(left=level), ms, CFG)["left"]["on"] for ms in range(0, 2000, 10)]
        return sum(1 for a, b in zip(seq, seq[1:]) if a != b)
    assert period(1) < period(3)


# ----------------------------------------------------------------- honesty: no green without data
def test_no_valid_data_is_off_not_green():
    p = ind.plan(sides(left=0, valid=False), 0, CFG)
    assert p["left"]["color"] == ind.OFF and p["left"]["on"] is False
    assert p["left"]["source"] == "no valid data", "a lamp must never claim SAFE from missing data"


def test_green_needs_valid_fresh_data():
    assert ind.plan(sides(left=0, valid=True), 0, CFG)["left"]["color"] == ind.GREEN


# ----------------------------------------------------------------- one colour at a time
def test_only_one_colour_per_lamp_is_ever_driven():
    for lv in (0, 1, 2, 3):
        ch = ind.channels(ind.plan(sides(left=lv, right=lv, rear=lv), 0, ON), ON)
        for lamp in ("left", "right"):
            lit = [c for c in ch if c.startswith(lamp) and ch[c]]
            assert len(lit) <= 1, f"contradictory colours on {lamp}: {lit}"


def test_disabled_outputs_drive_nothing():
    ch = ind.channels(ind.plan(sides(left=3, right=3, rear=3), 0, CFG), CFG)
    assert not any(ch.values()), "outputs must stay low until they are electrically verified"
    assert ind.safe_state() == {c: False for c in ind.CHANNELS}


def test_enabled_outputs_drive_the_expected_pin():
    ch = ind.channels(ind.plan(sides(left=2, right=1), 0, ON), ON)
    assert ch["left_red"] is True and ch["right_yellow"] is True
    assert ind.PINS["left_red"] == ("GP0", 1) and ind.PINS["right_yellow"] == ("GP6", 9)


# ----------------------------------------------------------------- rear behaviour and priority
def test_a_rear_warning_shows_on_both_lamps():
    """Only when the researcher asks for it: the default keeps the rear off the side lamps."""
    p = ind.plan(sides(left=0, right=0, rear=1), 0, dict(CFG, ind_rear_mode="both"))
    assert p["left"]["color"] == ind.YELLOW and p["right"]["color"] == ind.YELLOW
    assert p["left"]["source"] == "rear" and p["right"]["source"] == "rear"


def test_the_alternate_rear_pattern_lights_the_two_lamps_out_of_phase():
    cfg = dict(CFG, ind_rear_mode="alternate")
    pairs = [(ind.plan(sides(rear=1), ms, cfg)["left"]["on"], ind.plan(sides(rear=1), ms, cfg)["right"]["on"])
             for ms in range(0, 2000, 50)]
    assert any(a != b for a, b in pairs), "alternate mode must not light both lamps together"


def test_rear_mode_off_leaves_a_rear_warning_off_the_lamps():
    p = ind.plan(sides(left=0, rear=1, valid=True), 0, dict(CFG, ind_rear_mode="off"))
    assert p["left"]["source"] == "left" and p["left"]["color"] == ind.GREEN


def test_a_rear_critical_stays_off_the_side_lamps_while_the_rear_pattern_is_off():
    """Changed in 1.3.0. Through 1.2 a rear CRITICAL was forced onto both lamps so it could not be hidden.

    On the bench that was worse than hiding it: see test_the_bench_case_that_read_as_swapped_sides below.
    The rear is still reported in `rear_level`, on the display pages and on the Pico's status LED.
    """
    p = ind.plan(sides(left=0, right=0, rear=3), 0, dict(CFG, ind_rear_mode="off"))
    assert p["left"]["level"] == 0 and p["right"]["level"] == 0
    assert p["rear_mode"] == "off"
    assert p["rear_level"] == 3, "the rear level is still reported, just not on the side lamps"


def test_each_lamp_follows_its_own_side_even_during_a_rear_critical():
    p = ind.plan(sides(left=1, right=2, rear=3), 0, CFG)
    assert (p["left"]["level"], p["left"]["source"]) == (1, "left")
    assert (p["right"]["level"], p["right"]["source"]) == (2, "right")


def test_the_bench_case_that_read_as_swapped_sides():
    """The exact 2026-11-29 bench reading: right 0.13 m, left 2.80 m, rear 0.45 m.

    The rear raising the left lamp to red, beside a left side that was genuinely clear, made the pair look
    as though the sensors were wired to the wrong lamps. The left lamp must be GREEN here.
    """
    p = ind.plan(sides(left=0, right=3, rear=3), 0, CFG)
    assert p["left"]["color"] == ind.GREEN, "a clear left side must not be red because of the rear sensor"
    assert p["right"]["color"] == ind.RED
    assert p["left"]["source"] == "left" and p["right"]["source"] == "right"


def test_a_side_critical_outranks_a_rear_warning_on_that_lamp():
    """Still true wherever the rear is deliberately put back on the lamps."""
    cfg = dict(CFG, ind_rear_mode="both")
    p = ind.plan(sides(left=3, right=0, rear=1), 0, cfg)
    assert p["left"]["level"] == 3 and p["left"]["source"] == "left"
    assert p["right"]["level"] == 1 and p["right"]["source"] == "rear"


def test_the_rear_can_still_be_put_back_on_both_lamps_on_purpose():
    p = ind.plan(sides(left=0, right=0, rear=2), 0, dict(CFG, ind_rear_mode="both"))
    assert p["left"]["color"] == ind.RED and p["right"]["color"] == ind.RED
    assert p["left"]["source"] == "rear" and p["right"]["source"] == "rear"


def test_the_rear_pattern_can_only_raise_a_lamp():
    p = ind.plan(sides(left=2, rear=1), 0, CFG)
    assert p["left"]["level"] == 2 and p["left"]["source"] == "left"


# ----------------------------------------------------------------- honest hardware status
def test_every_channel_starts_test_pending_and_nothing_claims_to_be_tested():
    s = ind.summary(CFG)
    assert s["verified"] is False and s["tested_channels"] == []
    assert all(v["status"] == ind.TEST_PENDING for v in s["outputs"].values())
    assert s["outputs_enabled"] is False
    assert "has not been measured" in s["electrical_check"]
    assert "12 mA" in s["electrical_check"], "the per-pin current limit must be stated, not implied"


def test_channel_pin_map_covers_every_channel_and_matches_the_reported_wiring():
    assert set(ind.PINS) == set(ind.CHANNELS)
    assert [ind.PINS[c] for c in ("left_red", "left_yellow", "left_green")] == [("GP0", 1), ("GP1", 2), ("GP2", 4)]
    assert [ind.PINS[c] for c in ("right_red", "right_yellow", "right_green")] == [("GP3", 5), ("GP6", 9), ("GP7", 10)]
    used = {gpio for gpio, _pin in ind.PINS.values()}
    assert not used & {"GP4", "GP5", "GP8", "GP9", "GP16", "GP17"}, "must not collide with a sensor interface"
    assert not used & {"GP10", "GP11", "GP12", "GP13", "GP14", "GP15"}, "must not collide with the TFT map"


def test_a_recorded_test_result_is_reported_per_channel():
    cfg = dict(CFG, ind_status_left_red="TESTED", ind_status_right_green="FAULT")
    s = ind.summary(cfg)
    assert s["tested_channels"] == ["left_red"] and s["verified"] is False
    assert s["outputs"]["right_green"]["status"] == ind.FAULT


# ----------------------------------------------------------------- firmware agreement
def _firmware():
    import importlib.util
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("bantay_fw_ind", root / "firmware" / "pico_rangefinders" / "main.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)          # no machine module on a PC: main() is never run
    return mod


def test_firmware_pin_map_matches_the_app():
    fw = _firmware()
    assert {n: p for n, p in fw.LAMP_PINS} == {c: int(ind.PINS[c][0][2:]) for c in ind.CHANNELS}
    # OUTPUTS_ENABLED became True on 2026-11-28, after the researcher lit all six channels from Thonny.
    # What must hold whatever that flag says is that a disabled firmware drives nothing at all.
    plan = fw.lamp_plan(3, 3, 3, True, True, True, 0)
    assert not any(fw.lamp_channels(plan, enabled=False).values()), \
        "a disabled firmware must hold every lamp channel low"
    assert any(fw.lamp_channels(plan, enabled=True).values())


def test_firmware_and_app_agree_on_every_level_combination():
    """The Pico drives the pins and the app only mirrors the intent, so the two must not disagree."""
    fw = _firmware()
    cfg = dict(CFG, ind_rear_mode=fw.IND_REAR_MODE,
               ind_blink_warning_ms=fw.IND_BLINK_MS[1], ind_blink_danger_ms=fw.IND_BLINK_MS[2],
               ind_blink_critical_ms=fw.IND_BLINK_MS[3])
    for l in range(4):
        for r in range(4):
            for b in range(4):
                for ms in (0, 60, 120, 260, 510, 1010):
                    app_plan = ind.plan(sides(left=l, right=r, rear=b), ms, cfg)
                    fw_plan = fw.lamp_plan(l, r, b, True, True, True, ms)
                    for lamp in ("left", "right"):
                        assert (app_plan[lamp]["color"], app_plan[lamp]["on"]) == fw_plan[lamp][:2], \
                            f"disagree at l={l} r={r} b={b} ms={ms} on {lamp}"


def test_firmware_rejects_a_bad_test_command():
    fw = _firmware()
    assert fw.parse_test_command("TEST,left_red,1") == ("left_red", True)
    assert fw.parse_test_command("TEST,all,0") == ("all", False)
    assert fw.parse_test_command("TEST,left_blue,1") is None
    assert fw.parse_test_command("TEST,left_red,2") is None
    assert fw.parse_test_command("TEST,left_red") is None
    assert fw.parse_test_command("TFL,1,2,3") is None


def test_firmware_only_accepts_a_checksummed_command():
    fw = _firmware()
    assert fw.checksum_body(fw.line("TEST,left_red,1")) == "TEST,left_red,1"
    assert fw.checksum_body("$TEST,left_red,1*00") == ""
    assert fw.checksum_body("TEST,left_red,1") == ""
    assert fw.checksum_body("") == ""
