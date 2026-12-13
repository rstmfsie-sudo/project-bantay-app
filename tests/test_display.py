"""The ILI9341 display: firmware page logic, radar geometry, host commands, and the app side of the feed.

SOFTWARE TESTS. No display is attached and no SPI byte is written: `main()` is never run, only the pure
functions beside it. The pins, the 40 MHz speed and the init sequence are checked against
`firmware/bench/bantay_tft_lamp_test.py`, the bench script the researcher ran successfully, so that an
integration can be shown not to have drifted from the hardware that actually worked.

**THE ORIENTATION AND THE COLOUR ORDER DELIBERATELY DIVERGE FROM THE BENCH SCRIPT.** The bench run and
firmware 3.0 were PORTRAIT, 240x320 with MADCTL 0x08. The researcher rotated the panel on the real unit on
2026-12-02, so firmware 3.1 is LANDSCAPE, 320x240. On 2026-12-12 a three-colour test on the panel showed
that the BGR bit those 0x08 and 0xA8 bytes both set was WRONG for this glass - it traded red and blue on
everything drawn - so the firmware now sends 0xA0, with that bit clear. Four tests below pin all of it: the
pins and the bus speed must still equal the bench script, the firmware must be landscape, it must be RGB,
and the bench script's own portrait BGR values must still be recorded, so the change stays visible instead
of silently drifting.

**THE 3.1 LANDSCAPE LAYOUT HAS NOT BEEN SEEN ON THE PANEL.** Firmware 3.0 passed a physical bench test on
2026-11-29, but that was the portrait layout. Nothing in this file is evidence that the landscape pages or
the opening mark draw correctly; it is evidence that the logic driving them is self-consistent, fits inside
320x240, and is honest about what it does not know.
"""
import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)          # there is no `machine` module on a PC: main() is never called
    return mod


@pytest.fixture(scope="module")
def fw():
    return _load(ROOT / "firmware" / "pico_rangefinders" / "main.py", "bantay_fw_display")


@pytest.fixture(scope="module")
def bench():
    return (ROOT / "firmware" / "bench" / "bantay_tft_lamp_test.py").read_text(encoding="utf-8")


def st(**kw):
    base = {"fw": "3.1", "readings": {"L": (120, 200, "OK"), "R": (-1, -1, "STALE"), "B": (300, 150, "OK")},
            "levels": {"L": 2, "R": 0, "B": 1}, "overall": 2, "host": None, "host_age_ms": None,
            "radar": None, "radar_age_ms": None, "uptime_ms": 12345, "frames": {"L": (10, 0), "R": (0, 3)},
            "lamp_enabled": True, "lcd_frames": 7, "lcd_errors": 0, "mem_free": 120 * 1024}
    base.update(kw)
    return base


def texts(fields):
    return [f[4] for f in fields]


# --------------------------------------------------------- it must not drift from the hardware that worked
def test_the_display_pins_match_the_bench_script_exactly(fw, bench):
    assert (fw.TFT_SCK, fw.TFT_MOSI, fw.TFT_RST, fw.TFT_DC, fw.TFT_CS, fw.TFT_BL) == (10, 11, 12, 13, 14, 15)
    assert "sck=Pin(10), mosi=Pin(11)" in bench
    for n, pin in (("rst", 12), ("dc", 13), ("cs", 14), ("bl", 15)):
        assert "%s = Pin(%d," % (n, pin) in bench


def test_the_bus_speed_matches_the_bench_script(fw, bench):
    """The bus is untouched by the rotation: only the MADCTL byte and the two extents differ."""
    assert fw.TFT_SPI_HZ == 40_000_000 and "baudrate=40_000_000" in bench


def test_the_firmware_is_landscape_as_the_researcher_rotated_it(fw):
    """2026-12-02: the panel was rotated on the real unit, so 3.1 is 320x240."""
    assert fw.TFT_MADCTL == 0xA0, "MY | MV = landscape, BGR bit clear"
    assert fw.TFT_MADCTL & 0x20, "MV must be set, or the controller is not in a landscape mode at all"
    assert (fw.TFT_W, fw.TFT_H) == (320, 240)
    assert fw.TFT_W > fw.TFT_H, "landscape means the wider extent is the width"


def test_the_panel_is_driven_rgb_because_the_glass_is_rgb_wired(fw):
    """2026-12-12, measured on the real panel with firmware/bench/lcd_colour_check.py.

    rgb565() packs RED into the top 5 bits. With MADCTL bit 3 set the controller reads those bits as
    BLUE, so every colour the firmware draws came out with red and blue traded. The panel showed
    blue-green-red at 0xA8 and red-green-blue at 0xA0. Green is symmetric under that swap, which is why
    the 2026-11-29 bench run was recorded as showing correct colours when it was not.
    """
    assert not fw.TFT_MADCTL & 0x08, "BGR bit must stay CLEAR: this glass is RGB-wired"
    assert fw.rgb565(255, 0, 0) == 0xF800, "red belongs in the top 5 bits"
    assert fw.rgb565(0, 0, 255) == 0x001F, "blue belongs in the bottom 5"
    assert fw.TFT_BENCH_MADCTL & 0x08, "the bench byte DID set BGR; that is the error being recorded"


def test_the_portrait_values_the_bench_proved_are_still_recorded(fw, bench):
    """The divergence from the bench script must stay visible, not quietly disappear.

    The bench byte differs from the firmware's in TWO ways now, rotation and colour order, and the script
    is never edited: it is the record of what physically ran, mistaken colours included.
    """
    assert fw.TFT_BENCH_MADCTL == 0x08 and "cmd(0x36, [0x08])" in bench
    assert "W, H = 240, 320" in bench, "the bench script itself is a record and is never edited"
    assert (fw.TFT_H, fw.TFT_W) == (240, 320), "landscape is the portrait pair swapped, not a new panel"


def test_the_bench_script_creates_spi_before_the_control_pins(bench):
    """SPI1's default RX pin is GP12, the display RESET, so the order is load-bearing."""
    assert bench.index("SPI(1,") < bench.index("rst = Pin(12")


def test_the_firmware_creates_spi_before_anything_else_claims_a_pin(fw):
    """SPI1's default RX pins can be taken from other peripherals, so the display bus is built first.

    GP8 was the original hazard, because it was UART1 TX for the right TF-Luna. Firmware 3.2 moved that
    sensor to PIO on GP9 and gave UART1 to the YDLIDAR on GP20/GP21, so GP8 is now unused and only the
    GP12 (RESET) half of the hazard remains. The ordering rule is unchanged and still load-bearing: every
    later claim on a pin has to come after SPI(1, ...).
    """
    src = (ROOT / "firmware" / "pico_rangefinders" / "main.py").read_text(encoding="utf-8")
    body = src[src.index("def main():"):]
    tft_at = body.index("tft = Tft()")
    for later in ("PioUart(9)", "LidarRelay()", "TFLunaI2C(4, 5)"):
        assert tft_at < body.index(later), later


def test_the_firmware_init_sequence_matches_the_bench_script(fw):
    src = (ROOT / "firmware" / "pico_rangefinders" / "main.py").read_text(encoding="utf-8")
    init = src[src.index("        def init(self):"):src.index("        def guard(self")]
    for cmd in ("0x01", "0x11", "0x3A, [0x55]", "0x36, [TFT_MADCTL]", "0x29"):
        assert cmd in init, cmd
    assert init.index("0x29") < init.index("self.bl(1)"), "backlight comes last, after display-on"


def test_the_backlight_is_low_until_the_panel_is_initialised(fw):
    src = (ROOT / "firmware" / "pico_rangefinders" / "main.py").read_text(encoding="utf-8")
    assert "self.bl = Pin(TFT_BL, Pin.OUT, value=0)" in src, "a half-drawn screen must never be shown"


def test_the_buzzer_is_gone_so_gp15_belongs_to_the_backlight(fw):
    src = (ROOT / "firmware" / "pico_rangefinders" / "main.py").read_text(encoding="utf-8")
    code = re.sub(r"^\s*#.*$", "", src, flags=re.M)
    assert "PWM" not in code and "buzzer" not in code
    assert not hasattr(fw, "buzzer_on")


def test_the_sensor_logic_is_untouched_by_the_display_work(fw):
    """The display must not have cost a single byte of the tested measurement path."""
    old = _load(ROOT / "firmware" / "pico_backup" / "main_v2.2_2026-11-29.py", "bantay_fw_v22")
    # THE PINS must be identical, and that is the guard that matters: a pin is physical solder.
    # The SIDE LABELS deliberately differ: the cover test of 2026-11-29 moved them, so id 1 (UART0) is now
    # LEFT and id 2 is RIGHT. The PERIPHERAL of id 2 deliberately differs too, since firmware 3.2 moved the
    # right sensor off UART1 onto PIO so the YDLIDAR could have UART1's GP20/GP21. Still GP9, still the
    # same solder joint. Anything beyond that one swap is a regression.
    pin_of = lambda mod: {i: pn for i, _n, _p, _if, pn in mod.SENSORS}
    iface_of = lambda mod: {i: iface for i, _n, _p, iface, _pn in mod.SENSORS}
    assert pin_of(fw) == pin_of(old), "no sensor pin may change"
    moved = {i for i in iface_of(fw) if iface_of(fw)[i] != iface_of(old)[i]}
    assert moved == {2}, "only the right sensor's peripheral may differ from v2.2"
    assert (iface_of(old)[2], iface_of(fw)[2]) == ("UART1", "PIO0")
    assert {p for _i, _n, p, _if, _pn in fw.SENSORS} == {"L", "R", "B"}
    assert fw.POS_ID == {"L": 1, "R": 2, "B": 3}
    assert (fw.LAMP_PINS, fw.IND_BLINK_MS) == (old.LAMP_PINS, old.IND_BLINK_MS)
    assert (fw.DANGER_CM, fw.WARNING_CM, fw.CAUTION_CM) == (old.DANGER_CM, old.WARNING_CM, old.CAUTION_CM)
    assert (fw.STALE_MS, fw.PERIOD_MS, fw.FRAME_LEN) == (old.STALE_MS, old.PERIOD_MS, old.FRAME_LEN)
    for lvl in range(4):
        for ms in (0, 60, 125, 260, 510, 1010):
            assert fw.lamp_plan(lvl, lvl, lvl, True, True, True, ms) == \
                   old.lamp_plan(lvl, lvl, lvl, True, True, True, ms)


# --------------------------------------------------------- page selection
def test_a_page_the_app_asked_for_wins(fw):
    assert fw.page_select(3, 0, 0) == 3


def test_pages_rotate_while_nothing_is_wrong(fw):
    seen = {fw.page_select(None, i, 0) for i in range(8)}
    assert seen == {0, 1, 2, 3}, "there is no touchscreen, so every page must come round on its own"


def test_a_warning_holds_the_numbers_on_screen_instead_of_rotating_away(fw):
    prox = fw.LCD_PAGES.index("PROXIMITY")
    for i in range(8):
        assert fw.page_select(None, i, 2) == prox
        assert fw.page_select(None, i, 3) == prox


def test_an_out_of_range_page_request_falls_back_to_rotation(fw):
    assert fw.page_select(9, 1, 0) == 1 and fw.page_select(-1, 1, 0) == 1


# --------------------------------------------------------- honest text
@pytest.mark.parametrize("status", ["STALE", "WEAK", "NODATA", "BADFRAMES"])
def test_a_distance_is_printed_only_when_the_sensor_reported_one(fw, status):
    assert fw.dist_text(120, status) == "--.--"


def test_a_negative_distance_is_never_printed_as_a_number(fw):
    assert fw.dist_text(-1, "OK") == "--.--" and fw.dist_text(None, "OK") == "--.--"


def test_a_good_reading_is_printed_in_metres(fw):
    assert fw.dist_text(123, "OK") == "1.23"


def test_an_age_that_never_arrived_is_absent_not_zero(fw):
    assert fw.age_text(None) == "ABSENT"
    assert fw.age_text(250) == "250ms" and fw.age_text(1500) == "1.5s"


def test_a_long_absence_coarsens_its_unit_instead_of_overflowing_its_column(fw):
    """The Pico's tick runs to about 12 days; "43200.0s" would run out of the STATUS column."""
    assert fw.age_text(150000) == "2m" and fw.age_text(7000000) == "1h"
    for ms in (0, 999, 1000, 99999, 100000, 5999999, 6000000, 2 ** 30):
        assert len(fw.age_text(ms)) <= 6, (ms, fw.age_text(ms))


def test_nothing_on_the_status_page_crosses_into_the_column_beside_it(fw):
    """Counters and ages grow for as long as the Pico is powered; the columns must still hold them."""
    s = st(uptime_ms=2 ** 30, host_age_ms=2 ** 30, radar_age_ms=2 ** 30,
           lcd_frames=99999999, lcd_errors=99999999,
           frames={p: (99999999, 99999999) for p in "LRB"},
           host={"lidar": 2, "objects": 999999, "risk": "CRITICALXX", "source": "simulation"})
    for key, x, y, scale, text, _c in fw.page_fields(fw.LCD_PAGES.index("STATUS"), s):
        right = x + len(text) * 8 * scale
        assert right <= fw.TFT_W, (key, text)
        if x == fw.STATUS_COL_L and y < 174:          # the left column, above the footer
            assert right <= fw.STATUS_COL_R, (key, text, right)


def test_without_the_pc_the_display_says_so_instead_of_guessing(fw):
    left, lidar, objs = fw.host_fields(None, None)
    assert left[0] == "HOST: ABSENT" and lidar[0] == "LIDAR: ?" and objs[0] == "OBJECTS: ?"


def test_a_stale_host_message_is_not_treated_as_live(fw):
    host = {"lidar": 1, "objects": 4, "risk": "SAFE", "source": "serial"}
    assert fw.host_fields(host, fw.HOST_STALE_MS + 1)[0][0] == "HOST: ABSENT"
    assert fw.host_fields(host, 100)[0][0] == "HOST: LIVE"


def test_the_main_page_shows_a_sensor_without_data_as_dashes_not_as_safe(fw):
    main = fw.LCD_PAGES.index("MAIN")
    f = {k: (t, c) for k, _x, _y, _s, t, c in fw.page_fields(main, st())}
    assert f["d_R"][0] == "--.--" and f["s_R"][0] == "STALE"
    assert f["d_R"][1] == fw.C_GREY, "no reading must not be drawn in the SAFE colour"
    assert f["d_L"][0] == "1.20" and f["d_L"][1] == fw.C_RED


def test_a_level_bar_for_a_sensor_without_data_is_not_the_safe_colour(fw):
    """The bars are the loudest thing on the page; a dead sensor must not read as a clear side."""
    for page in (fw.LCD_PAGES.index("MAIN"), fw.LCD_PAGES.index("PROXIMITY")):
        marks = {k: c for k, _x, _y, _w, _h, c in fw.page_marks(page, st())}
        assert marks["b_R"] == fw.C_DIM, "R is STALE in this state"
        assert marks["b_R"] != fw.C_GREEN
        assert marks["b_L"] == fw.C_RED and marks["b_B"] == fw.C_YELLOW


def test_the_level_bar_colours_are_the_level_colours_and_nothing_else(fw):
    for level in range(4):
        assert fw.level_mark_colour(level, "OK") == fw.LEVEL_COLOR_565[level]
    for status in ("STALE", "WEAK", "NODATA", "BADFRAMES"):
        assert fw.level_mark_colour(3, status) == fw.C_DIM


def test_the_chrome_carries_no_information(fw):
    """Decoration is drawn once per page change and never refreshed, so it must never show a value.

    Everything page_chrome returns is a plain rectangle in a fixed colour that does not depend on any
    reading, level or host field. If a level colour ever appeared here it would be frozen at whatever it
    was when the page was entered, which is exactly how a screen starts lying.
    """
    level_colours = set(fw.LEVEL_COLOR_565)
    for page in range(len(fw.LCD_PAGES)):
        a = fw.page_chrome(page)
        b = fw.page_chrome(page)
        assert a == b, "chrome must not depend on anything that changes"
        for _x, _y, _w, _h, colour in a:
            assert colour not in level_colours, (fw.LCD_PAGES[page], colour)


def test_every_page_keeps_the_title_strip(fw):
    for page in range(len(fw.LCD_PAGES)):
        f = {k: (t, c) for k, _x, _y, _s, t, c in fw.page_fields(page, st())}
        assert f["title"][0] == "BANTAY"
        assert f["fw"][0] == "v3.1", "the title strip states the firmware that drew it"
        assert f["page"][0] == fw.LCD_PAGES[page], "the page names itself, because pages rotate on a timer"


def test_the_page_name_is_right_aligned_and_never_collides_with_the_title(fw):
    for page in range(len(fw.LCD_PAGES)):
        f = {k: (x, s, t) for k, x, _y, s, t, _c in fw.page_fields(page, st())}
        px, ps, pt = f["page"]
        assert px + len(pt) * 8 * ps == fw.TFT_W - 8, "right-aligned against the panel edge"
        fx, fs, ft = f["fw"]
        assert fx + len(ft) * 8 * fs < px, "the version must not run into the page name"


def test_the_chrome_and_the_marks_stay_inside_the_panel(fw):
    for page in range(len(fw.LCD_PAGES)):
        for x, y, w, h, _c in fw.page_chrome(page):
            assert 0 <= x and 0 <= y and x + w <= fw.TFT_W and y + h <= fw.TFT_H, fw.LCD_PAGES[page]
            assert w > 0 and h > 0
        for key, x, y, w, h, _c in fw.page_marks(page, st()):
            assert 0 <= x and x + w <= fw.TFT_W and y + h <= fw.TFT_H, (fw.LCD_PAGES[page], key)


def test_mark_keys_are_unique_so_their_cache_cannot_collide(fw):
    for page in range(len(fw.LCD_PAGES)):
        keys = [mk[0] for mk in fw.page_marks(page, st())]
        assert len(keys) == len(set(keys)), fw.LCD_PAGES[page]


def test_the_proximity_page_names_the_sides_in_full(fw):
    t = texts(fw.page_fields(fw.LCD_PAGES.index("PROXIMITY"), st()))
    assert "LEFT" in t and "RIGHT" in t and "REAR" in t
    assert "STALE" in t, "the reason is shown, not hidden behind a dash"


def test_the_status_page_says_the_levels_are_the_picos_own_thresholds(fw):
    t = " ".join(texts(fw.page_fields(fw.LCD_PAGES.index("STATUS"), st())))
    assert "Pico thresholds 50/100/200 cm" in t and "not the app levels" in t


def test_the_status_page_reports_bad_frames_rather_than_only_good_ones(fw):
    f = {k: (t, c) for k, _x, _y, _s, t, c in fw.page_fields(fw.LCD_PAGES.index("STATUS"), st())}
    assert f["f_R"][0] == "R 0/3" and f["f_R"][1] == fw.C_YELLOW


def test_a_long_running_frame_counter_still_fits_the_panel(fw):
    """frames_ok reaches seven digits in under a day at 20 Hz."""
    assert fw.short_count(999) == "999"
    assert fw.short_count(45678) == "45k"
    assert fw.short_count(2500000) == "2.5M"


def test_the_radar_page_says_it_has_no_lidar_of_its_own_when_nothing_arrived(fw):
    t = texts(fw.page_fields(fw.LCD_PAGES.index("RADAR"), st()))
    assert "NO HOST DATA" in t and "the Pico has no LiDAR of its own" in t


def test_a_stale_radar_frame_is_not_drawn_as_current(fw):
    s = st(radar=(10.0, [10] * 36), radar_age_ms=fw.RAD_STALE_MS + 1)
    assert "NO HOST DATA" in texts(fw.page_fields(fw.LCD_PAGES.index("RADAR"), s))


def test_a_fresh_radar_frame_states_its_own_coarseness(fw):
    s = st(radar=(10.0, [10] * 36), radar_age_ms=100)
    assert "10 deg sectors" in texts(fw.page_fields(fw.LCD_PAGES.index("RADAR"), s))


def test_every_field_fits_the_panel_width(fw):
    for page in range(len(fw.LCD_PAGES)):
        s = st(host={"lidar": 2, "objects": 999, "risk": "CRITICAL", "source": "simulation"},
               host_age_ms=10, radar=(10.0, [60] * 36), radar_age_ms=10,
               frames={"L": (999999, 999999), "R": (999999, 999999), "B": (999999, 999999)})
        for key, x, _y, scale, text, _c in fw.page_fields(page, s):
            assert x + len(text) * 8 * scale <= fw.TFT_W, (fw.LCD_PAGES[page], key, text)


def test_every_field_fits_the_panel_height(fw):
    for page in range(len(fw.LCD_PAGES)):
        for key, _x, y, scale, _t, _c in fw.page_fields(page, st()):
            assert y + 8 * scale <= fw.TFT_H, (fw.LCD_PAGES[page], key)


def test_field_keys_are_unique_so_the_dirty_region_cache_cannot_collide(fw):
    for page in range(len(fw.LCD_PAGES)):
        keys = [f[0] for f in fw.page_fields(page, st())]
        assert len(keys) == len(set(keys)), fw.LCD_PAGES[page]


def test_the_colours_agree_with_the_apps_indicator_colours(fw):
    """A lamp and the screen must never disagree about what a level looks like."""
    from backend import indicators as ind
    names = {fw.C_GREEN: ind.GREEN, fw.C_YELLOW: ind.YELLOW, fw.C_RED: ind.RED}
    for level in range(4):
        assert names[fw.LEVEL_COLOR_565[level]] == ind.LEVEL_COLOR[level]


# --------------------------------------------------------- radar geometry
def test_forward_points_up_the_screen(fw):
    pts = fw.radar_points(90.0, [20, 0, 0, 0], 120, 160, 20.0)
    assert pts == [(120, 120)]


def test_vehicle_left_is_screen_left_and_right_is_screen_right(fw):
    left = fw.radar_points(90.0, [0, 10, 0, 0], 120, 160, 20.0)
    right = fw.radar_points(90.0, [0, 0, 0, 10], 120, 160, 20.0)
    assert left[0][0] < 120 and right[0][0] > 120
    assert left[0][1] == right[0][1] == 160


def test_the_rear_sector_is_drawn_below_the_centre(fw):
    assert fw.radar_points(90.0, [0, 0, 10, 0], 120, 160, 20.0)[0][1] > 160


def test_a_sector_with_no_return_is_dropped_not_drawn_at_the_origin(fw):
    assert fw.radar_points(10.0, [0] * 36, 120, 160, 20.0) == []


def test_a_point_beyond_the_pages_outer_edge_is_not_squashed_onto_it(fw):
    far = int(round((fw.RADAR_MAX_M + 1) * 10))
    assert fw.radar_points(90.0, [far, 0, 0, 0], 120, 160, 20.0) == []


def test_the_number_of_points_never_exceeds_the_sectors_sent(fw):
    pts = fw.radar_points(10.0, [15] * 36, 120, 160, 20.0)
    assert len(pts) == 36


# --------------------------------------------------------- commands from the app
def test_a_page_command_is_decoded_and_minus_one_means_rotate(fw):
    assert fw.parse_command("PAGE,2") == ("page", 2)
    assert fw.parse_command("PAGE,-1") == ("page", -1)


def test_a_page_out_of_range_is_rejected(fw):
    assert fw.parse_command("PAGE,4") is None and fw.parse_command("PAGE,x") is None
    assert fw.parse_command("PAGE") is None


def test_a_state_command_is_decoded(fw):
    assert fw.parse_command("ST,1,3,DANGER,serial") == \
        ("state", {"lidar": 1, "objects": 3, "risk": "DANGER", "source": "serial"})


def test_a_malformed_state_command_is_ignored(fw):
    assert fw.parse_command("ST,9,3,DANGER,serial") is None       # lidar must be 0, 1 or 2
    assert fw.parse_command("ST,1,-2,DANGER,serial") is None      # a negative object count is nonsense
    assert fw.parse_command("ST,1,3,DANGER") is None


def test_a_radar_command_is_decoded_into_metres_worth_of_decimetres(fw):
    assert fw.parse_command("RAD,100,0,12,25") == ("radar", 10.0, [0, 12, 25])


def test_a_radar_command_longer_than_the_limit_is_rejected_not_truncated(fw):
    body = "RAD,10," + ",".join(["5"] * (fw.RAD_MAX_SECTORS + 1))
    assert fw.parse_command(body) is None


def test_a_radar_command_with_a_negative_range_is_rejected(fw):
    assert fw.parse_command("RAD,100,5,-3") is None
    assert fw.parse_command("RAD,0,5,5") is None


def test_the_test_command_still_works_exactly_as_in_2_2(fw):
    assert fw.parse_command("TEST,left_red,1") == ("test", "left_red", True)
    assert fw.parse_command("TEST,all,0") == ("test", "all", False)
    assert fw.parse_command("TEST,left_blue,1") is None


def test_anything_else_the_app_sends_is_ignored(fw):
    for body in ("", "HELLO", "TFL,1,2,3", "PAGEX,1", "RESET"):
        assert fw.parse_command(body) is None


def test_a_command_still_needs_a_valid_checksum(fw):
    assert fw.checksum_body(fw.line("PAGE,2")) == "PAGE,2"
    assert fw.checksum_body("$PAGE,2*00") == ""


def test_the_input_buffer_is_long_enough_for_the_longest_radar_line(fw):
    body = "RAD,100," + ",".join(["55"] * 36)
    assert len(fw.line(body)) <= fw.STDIN_MAX


# --------------------------------------------------------- the host side of the feed
def test_the_app_refuses_to_write_display_commands_to_old_firmware():
    from backend.rangefinders import RangefinderLink
    from backend.config import DEFAULTS
    lk = RangefinderLink(lambda: dict(DEFAULTS))
    lk.status.firmware = "2.2"
    assert lk.send_state(1, 0, "SAFE", "serial") is False, "quiet feeds fail silently, never raise"
    assert lk.send_radar(10.0, [0] * 36) is False
    with pytest.raises(RuntimeError, match="3.0"):
        lk.send_page(1)


def test_the_app_still_writes_the_indicator_test_to_2_2():
    from backend.rangefinders import RangefinderLink
    from backend.config import DEFAULTS
    lk = RangefinderLink(lambda: dict(DEFAULTS))
    lk.status.firmware = "2.2"
    with pytest.raises(RuntimeError, match="not connected"):
        lk.send_command("TEST,left_red,1")       # version accepted; it is the missing port that stops it


def test_a_radar_line_the_app_builds_is_one_the_firmware_accepts(fw):
    """The two sides of the protocol are written in different languages; this pins them together."""
    import backend.rangefinders as rfmod
    sent = {}

    class FakeSer:
        def write(self, b):
            sent["raw"] = b.decode()

    from backend.config import DEFAULTS
    lk = rfmod.RangefinderLink(lambda: dict(DEFAULTS))
    lk.status.firmware = "3.0"
    lk._ser = FakeSer()
    assert lk.send_radar(10.0, [0, 12, 255]) is True
    body = fw.checksum_body(sent["raw"])
    assert body, "the firmware must accept the checksum the app wrote"
    assert fw.parse_command(body) == ("radar", 10.0, [0, 12, 255])


def test_a_state_line_the_app_builds_is_one_the_firmware_accepts(fw):
    import backend.rangefinders as rfmod
    from backend.config import DEFAULTS
    sent = {}

    class FakeSer:
        def write(self, b):
            sent["raw"] = b.decode()

    lk = rfmod.RangefinderLink(lambda: dict(DEFAULTS))
    lk.status.firmware = "3.0"
    lk._ser = FakeSer()
    assert lk.send_state(2, 5, "CRITICAL", "simulation") is True
    got = fw.parse_command(fw.checksum_body(sent["raw"]))
    assert got[0] == "state" and got[1]["lidar"] == 2 and got[1]["objects"] == 5
    assert got[1]["risk"] == "CRITICAL" and got[1]["source"] == "simulation"


def test_a_comma_in_a_risk_word_cannot_break_the_protocol(fw):
    import backend.rangefinders as rfmod
    from backend.config import DEFAULTS
    sent = {}

    class FakeSer:
        def write(self, b):
            sent["raw"] = b.decode()

    lk = rfmod.RangefinderLink(lambda: dict(DEFAULTS))
    lk.status.firmware = "3.0"
    lk._ser = FakeSer()
    lk.send_state(1, 0, "A,B", "x,y")
    assert fw.parse_command(fw.checksum_body(sent["raw"]))[0] == "state"


def test_the_app_decodes_the_firmwares_display_report():
    from backend.rangefinders import parse_line
    import importlib.util
    m = _load(ROOT / "firmware" / "pico_rangefinders" / "main.py", "bantay_fw_lcdline")
    raw = m.line("LCD,RADAR,1,42,0,-")
    got = parse_line(raw)
    assert got == {"type": "LCD", "page": "RADAR", "ok": True, "frames": 42, "errors": 0, "error": "-"}


# --------------------------------------------------------- the opening message
def test_the_opening_message_says_what_the_project_is(fw):
    rows = {t for t, _x, _y, _s in fw.splash_lines()}
    assert "PROJECT BANTAY" in rows
    assert "Never Ride Blind" in rows
    assert "v" + fw.FW_VERSION in rows


def test_every_opening_row_fits_the_panel_and_is_centred(fw):
    for text, x, y, scale in fw.splash_lines():
        assert x >= 0
        assert x + len(text) * 8 * scale <= fw.TFT_W, text
        assert y + 8 * scale <= fw.TFT_H, text
        # centred to within a character cell, computed from the length rather than hard-coded
        assert abs((fw.TFT_W - len(text) * 8 * scale) // 2 - x) <= 8, text


def test_the_opening_screen_draws_the_bantay_mark(fw):
    """The arch, its two legs and the centre dot, in the icon's own two colours and nothing else."""
    rects = fw.logo_rects(0, 0, 76)
    assert rects, "the mark must actually be drawn"
    colours = {r[4] for r in rects}
    assert colours == {fw.C_TERRA, fw.C_LOGO_DOT}
    assert rects[-1][4] == fw.C_LOGO_DOT, "the dot is drawn last, so it sits on top of the arch"


def test_the_mark_stays_inside_the_box_it_was_given(fw):
    size = 76
    h = fw.logo_height(size)
    for x, y, w, rh, _c in fw.logo_rects(40, 30, size):
        assert 40 <= x and x + w <= 40 + size, (x, w)
        assert 30 <= y and y + rh <= 30 + h, (y, rh)
        assert w > 0 and rh > 0


def test_the_mark_keeps_the_proportions_of_the_desktop_icon(fw):
    """Same shape as frontend/public/logo.svg and bantay.ico, so the two cannot drift apart."""
    lx0, ly0, lx1, ly1 = fw.LOGO_BOX
    assert (lx0, ly0, lx1, ly1) == (36, 52, 220, 204), "the SVG's own arch-plus-legs bounds"
    assert fw.LOGO_ARCH_R == (48, 92) and fw.LOGO_DOT_R == 26
    for size in (40, 76, 120):
        assert abs(fw.logo_height(size) / float(size) - (ly1 - ly0) / float(lx1 - lx0)) < 0.02


def test_the_mark_is_hollow_where_the_arch_is_hollow(fw):
    """An arch is a solid crown on top, two separate sides below it, and two legs at the bottom."""
    rects = [r for r in fw.logo_rects(0, 0, 184) if r[4] == fw.C_TERRA]
    rows = {}
    for r in rects:
        rows.setdefault(r[1], []).append(r)
    assert len(rows[0]) == 1, "the crown of the arch is one solid bar"
    assert len(rows[50]) == 2, "below the inner radius the ring is two separate sides"
    assert len(rows[fw.logo_height(184) - 1]) == 2, "the lowest row is the two legs the arch stands on"
    left, right = sorted(rows[50], key=lambda r: r[0])
    assert left[0] + left[2] < right[0], "the two sides must not touch, or the arch is not hollow"


def test_the_opening_mark_is_centred_above_the_wordmark(fw):
    rects = fw.splash_logo_rects()
    xs = [r[0] for r in rects] + [r[0] + r[2] for r in rects]
    assert abs((min(xs) + max(xs)) // 2 - fw.TFT_W // 2) <= 2
    title_y = min(y for _t, _x, y, _s in fw.splash_lines())
    assert max(r[1] + r[3] for r in rects) < title_y, "the mark sits above the text, never over it"


def test_the_opening_screen_decoration_fits_and_is_only_decoration(fw):
    for x, y, w, h, colour in fw.splash_chrome():
        assert 0 <= x and 0 <= y and x + w <= fw.TFT_W and y + h <= fw.TFT_H
        assert colour in (fw.C_CYAN, fw.C_DIM)


def test_the_opening_message_does_not_block_acquisition(fw):
    """It is held by deferring the first page paint, not by sleeping."""
    src = (ROOT / "firmware" / "pico_rangefinders" / "main.py").read_text(encoding="utf-8")
    body = src[src.index("def main():"):]
    assert "next_lcd = time.ticks_add(t0, SPLASH_MS)" in body
    assert "time.sleep_ms(SPLASH_MS)" not in body and "time.sleep(2" not in body


def test_the_radar_dial_fits_the_landscape_panel_and_clears_the_text_column(fw):
    cx, cy, r = fw.RADAR_CX, fw.RADAR_CY, fw.RADAR_R_PX
    assert cx - r >= 0 and cy - r >= fw.HEADER_H, "the dial must not run under the title strip"
    assert cy + r <= fw.TFT_H and cx + r <= fw.TFT_W
    # the radar page's text column is framed from x=194; the dial has to stay clear of it
    column_x = min(x for x, _y, _w, _h, _c in fw.page_chrome(fw.LCD_PAGES.index("RADAR")) if x > 100)
    assert cx + r < column_x, "the dial and the text column must not overlap"


def test_the_radar_page_still_shows_the_picos_own_distances(fw):
    """The dial is the app's data. The three numbers beside it are the Pico's, and stay when the PC goes."""
    f = {k: t for k, _x, _y, _s, t, _c in fw.page_fields(fw.LCD_PAGES.index("RADAR"), st())}
    assert f["rd_L"] == "L 1.20 m" and f["rd_R"] == "R --.-- m"


# --------------------------------------------------------- distances on screen
def test_a_distance_on_screen_carries_its_unit(fw):
    assert fw.dist_text(418, "OK", unit=True) == "4.18 m"
    assert fw.dist_text(-1, "STALE", unit=True) == "--.-- m"


def test_the_big_proximity_figure_has_a_unit(fw):
    f = {k: t for k, _x, _y, _s, t, _c in fw.page_fields(fw.LCD_PAGES.index("PROXIMITY"), st())}
    assert f["d_L"] == "1.20 m"


def test_a_single_corrupt_frame_cannot_move_the_number_on_screen(fw):
    """What the researcher saw as weird readings: one bad frame moving the figure by metres."""
    r = fw.MedianRing()
    for v in (410, 418, 417, 419, 412):
        r.push(v)
    steady = r.value()
    r.push(999)                                  # one corrupt frame
    assert abs(r.value() - steady) <= 5, "a median must not follow a single outlier"


def test_the_median_is_always_a_real_measurement(fw):
    r = fw.MedianRing()
    vals = (410, 418, 417)
    for v in vals:
        r.push(v)
    assert r.value() in vals, "the number shown must be one that was actually measured, never an average"


def test_a_sensor_that_stops_reporting_forgets_its_window(fw):
    r = fw.MedianRing()
    for v in (410, 418, 417):
        r.push(v)
    r.drop()
    assert r.value() is None, "an old distance must not keep being shown or judged"


def test_the_median_window_is_short_enough_not_to_delay_a_warning(fw):
    """MEDIAN_N frames at the firmware's own output period, in milliseconds."""
    assert fw.MEDIAN_N * fw.PERIOD_MS <= 300


def test_the_raw_reading_is_still_what_goes_on_the_wire(fw):
    """Calibration must be built from raw data, so $TFL must not carry the filtered value."""
    src = (ROOT / "firmware" / "pico_rangefinders" / "main.py").read_text(encoding="utf-8")
    emit = src[src.index('print(line("TFL,'):]
    assert "cm, amp, status" in src[src.index("if time.ticks_diff(now, next_out) >= 0:"):][:600]
    assert "shown[" not in emit[:200], "the TFL line must send the raw reading, not the median"


# --------------------------------------------------------- calibration reaches the Pico
def test_the_pico_applies_the_same_correction_rule_as_the_app(fw):
    """Otherwise the LCD and the lamps would show raw centimetres while the app showed corrected ones."""
    from backend.calibration import correct
    pts_cm = [(100, 105), (200, 208)]
    pts_m = {"mode": "piecewise", "points": [[r / 100.0, f / 100.0] for r, f in pts_cm]}
    for raw_cm in (50, 100, 150, 200, 300, 500):
        pico = fw.cal_correct(raw_cm, pts_cm)
        app, _extrapolated = correct(raw_cm / 100.0, pts_m)
        # whole centimetres on the Pico, so at most 0.5 cm apart - far inside the TF-Luna's +/-6 cm
        assert abs(pico - app * 100) <= 0.5, (raw_cm, pico, app)


def test_no_calibration_means_the_reading_is_untouched(fw):
    assert fw.cal_correct(418, []) == 418
    assert fw.cal_correct(418, None) == 418


def test_a_correction_is_held_outside_the_calibrated_span_not_extrapolated(fw):
    pts = [(100, 105), (200, 208)]
    assert fw.cal_correct(50, pts) == 55, "below the span: the nearest point's offset is held"
    assert fw.cal_correct(900, pts) == 908, "above the span: the nearest point's offset is held"


def test_an_invalid_distance_is_never_corrected_into_a_number(fw):
    assert fw.cal_correct(-1, [(100, 105)]) == -1
    assert fw.cal_correct(None, [(100, 105)]) is None


def test_a_calibration_command_is_decoded_and_validated(fw):
    assert fw.parse_command("CAL,1,100,105,200,208") == ("cal", 1, [(100, 105), (200, 208)])
    assert fw.parse_command("CAL,1") == ("cal", 1, [])
    assert fw.parse_command("CAL,9,100,105") is None          # no such sensor
    assert fw.parse_command("CAL,1,100,105,200") is None      # an unpaired number
    assert fw.parse_command("CAL,1,100,-5") is None           # a negative distance
    assert fw.parse_command("CAL,1," + ",".join(["10"] * 20)) is None   # beyond CAL_MAX_POINTS


def test_a_calibration_line_the_app_builds_is_one_the_firmware_accepts(fw):
    import backend.rangefinders as rfmod
    from backend.config import DEFAULTS
    sent = {}

    class FakeSer:
        def write(self, b):
            sent["raw"] = b.decode()

    lk = rfmod.RangefinderLink(lambda: dict(DEFAULTS))
    lk.status.firmware = "3.0"
    lk._ser = FakeSer()
    assert lk.send_calibration(1, [[1.00, 1.05], [2.00, 2.08]]) is True
    assert fw.parse_command(fw.checksum_body(sent["raw"])) == ("cal", 1, [(100, 105), (200, 208)])


def test_clearing_a_calibration_is_a_command_the_firmware_understands(fw):
    import backend.rangefinders as rfmod
    from backend.config import DEFAULTS
    sent = {}

    class FakeSer:
        def write(self, b):
            sent["raw"] = b.decode()

    lk = rfmod.RangefinderLink(lambda: dict(DEFAULTS))
    lk.status.firmware = "3.0"
    lk._ser = FakeSer()
    assert lk.send_calibration(2, []) is True
    assert fw.parse_command(fw.checksum_body(sent["raw"])) == ("cal", 2, [])


def test_the_app_decodes_the_picos_calibration_report(fw):
    from backend.rangefinders import parse_line
    got = parse_line(fw.line("CAL,1:2|2:0|3:0"))
    assert got == {"type": "CAL", "points": {1: 2, 2: 0, 3: 0}}


def test_one_weak_frame_does_not_empty_the_median_window(fw):
    """A weak frame is a missing sample, not evidence that the sensor has gone.

    Clearing the window on a single WEAK reading would defeat the median entirely, which is the bug this
    test exists to stop coming back.
    """
    src = (ROOT / "firmware" / "pico_rangefinders" / "main.py").read_text(encoding="utf-8")
    body = src[src.index("for s_ in SENSORS:                # warning levels"):]
    block = body[:body.index("overall = max")]
    assert 'elif st in ("STALE", "NODATA", "BADFRAMES")' in block, \
        "only a genuine loss of data may clear the window"
    assert "else:\n                rings[sid_].drop()" not in block


def test_a_side_keeps_its_reading_while_the_median_still_holds_real_frames(fw):
    src = (ROOT / "firmware" / "pico_rangefinders" / "main.py").read_text(encoding="utf-8")
    assert "valid[sid_] = med is not None" in src, \
        "validity follows the median window, not the newest single frame"
