"""The YDLIDAR relayed to the app inside the Pico's $LID lines.

The supported architecture gives the LiDAR its own USB adapter. On 2026-12-13 it was wired to the Pico at
GP20/GP21 instead and measured working there: 329 packets in 3 s with ZERO bad checksums, 13104 B/s,
which is 731 points per revolution at 6 Hz and exactly T-mini Plus spec. A USB relay benchmark forwarded
all 39301 bytes using 22% of the time.

MANUAL_PACKET is the worked example from the T-mini Plus manual section 3.1.6, the same fixture
tests/test_ydlidar.py uses. These are test fixtures and never reach the app's data.

The firmware does not send $LID lines yet. These tests pin the host side so that when it does, the
behaviour is already fixed: base64 in an ordinary checksummed line, the SAME parser as the direct-USB
driver, and nothing reaching the app until the Engine sets on_scan.
"""
import base64
import re

import pytest

from backend.rangefinders import RangefinderLink, parse_line
from tests.test_ydlidar import MANUAL_PACKET

import importlib.util
import pathlib

spec = importlib.util.spec_from_file_location(
    "pico_fw", pathlib.Path(__file__).resolve().parents[1] / "firmware" / "pico_rangefinders" / "main.py")
fw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fw)


def lid_line(payload: bytes, seq: int = 1) -> str:
    return fw.line("LID,%d,%s" % (seq, base64.b64encode(payload).decode("ascii")))


@pytest.fixture
def link():
    return RangefinderLink(lambda: {"rf_enabled": True, "source": "serial", "rf_port": "auto"})


def test_a_lid_line_decodes_back_to_the_exact_packet():
    msg = parse_line(lid_line(MANUAL_PACKET))
    assert msg["type"] == "LID" and msg["seq"] == 1 and msg["data"] == MANUAL_PACKET


def test_a_corrupt_payload_is_dropped_like_any_other_bad_line(link):
    """Base64 that cannot decode must not reach the YDLIDAR parser."""
    bad = fw.line("LID,1,this is not base64!!")
    assert parse_line(bad) is None
    assert not link.handle_line(bad)
    assert link.status.lines_bad == 1 and link.status.lidar_lines == 0


def test_an_empty_payload_is_refused():
    assert parse_line(fw.line("LID,1,")) is None


def test_a_tampered_line_fails_the_checksum_before_base64_is_even_tried():
    good = lid_line(MANUAL_PACKET)
    assert parse_line(good[:-3] + "*00") is None


def test_relayed_bytes_go_through_the_same_parser_and_are_counted(link):
    assert link.handle_line(lid_line(MANUAL_PACKET))
    st = link.status
    assert st.lidar_lines == 1 and st.lidar_packets_ok == 1 and st.lidar_packets_bad == 0
    assert st.lidar_last_t is not None


def test_a_corrupted_packet_inside_a_valid_line_is_rejected_by_the_checksum(link):
    """The line's own checksum can pass while the YDLIDAR packet inside it is broken. The packet-level
    checksum from the manual is what catches that, and it must still run on relayed data."""
    bad = bytearray(MANUAL_PACKET)
    bad[20] ^= 0xFF
    assert link.handle_line(lid_line(bytes(bad)))
    assert link.status.lidar_packets_ok == 0 and link.status.lidar_packets_bad >= 1


def test_a_packet_split_across_two_lines_still_assembles(link):
    """The relay has no reason to align lines to packet boundaries, so the parser must carry state."""
    half = len(MANUAL_PACKET) // 2
    assert link.handle_line(lid_line(MANUAL_PACKET[:half], 1))
    assert link.status.lidar_packets_ok == 0          # incomplete so far
    assert link.handle_line(lid_line(MANUAL_PACKET[half:], 2))
    assert link.status.lidar_packets_ok == 1


def test_nothing_reaches_the_app_until_the_engine_sets_on_scan(link):
    """Turning the relay on must not change what the app shows on its own."""
    assert link.on_scan is None
    for seq in range(3):
        link.handle_line(lid_line(MANUAL_PACKET, seq))
    assert link.status.lidar_packets_ok == 3


def test_a_complete_revolution_reaches_on_scan(link):
    """A zero packet closes a revolution, exactly as it does on the direct-USB path."""
    zero = bytearray(MANUAL_PACKET[:10]) + bytes.fromhex("00 00 00")
    zero[2], zero[3] = (60 << 1) | 1, 1               # CT marks the start, 6.0 Hz reported
    from backend.ydlidar import checksum
    zero[8], zero[9] = 0, 0
    cs = checksum(bytes(zero))
    zero[8], zero[9] = cs & 0xFF, cs >> 8
    got = []
    link.on_scan = got.append
    link.handle_line(lid_line(bytes(zero), 1))
    link.handle_line(lid_line(MANUAL_PACKET, 2))
    link.handle_line(lid_line(bytes(zero), 3))
    assert len(got) == 1 and link.status.lidar_scans == 1
    assert len(got[0].angles) == 20 and got[0].freq_hz == 6.0


def test_a_raising_consumer_cannot_kill_the_link_that_feeds_the_tf_lunas(link):
    def boom(_scan):
        raise RuntimeError("consumer exploded")

    link.on_scan = boom
    assert link.handle_line(lid_line(MANUAL_PACKET))      # still accepted
    assert link.handle_line(fw.line("TFL,1,100,1,L,120,900,OK"))


# ------------------------------------------------------- the firmware side of the relay
FW_PATH = (pathlib.Path(__file__).resolve().parents[1]
           / "firmware" / "pico_rangefinders" / "main.py")
FW_SRC = FW_PATH.read_text(encoding="utf-8")
# Comments and docstrings describe the pins at length, so a search for real code has to exclude them or
# every assertion below would pass on prose alone.
FW_CODE = re.sub(r'"""[\s\S]*?"""', "", re.sub(r"^\s*#.*$", "", FW_SRC, flags=re.M))


def test_the_firmware_declares_the_only_legal_uart1_mapping():
    """GP20 is UART1's TX-only pin and GP21 its RX-only pin. Swapping them raises ValueError."""
    assert (fw.LIDAR_TX, fw.LIDAR_RX, fw.LIDAR_BAUD) == (20, 21, 230400)


def test_the_firmware_version_records_the_lidar_change():
    assert fw.FW_VERSION == "3.2"


def test_the_right_sensor_moved_to_pio_but_kept_its_pin():
    """UART1 went to the LiDAR. The sensor's peripheral changed; its solder joint did not."""
    by_id = {i: (iface, pins) for i, _n, _p, iface, pins in fw.SENSORS}
    assert by_id[2] == ("PIO0", "GP9")
    assert by_id[1] == ("UART0", "GP17") and by_id[3] == ("I2C0", "GP4/GP5")


def test_the_status_led_gave_up_gp20_to_the_lidar():
    """Pin(20, Pin.OUT) and UART1 TX cannot share a pin. Driving both would fight over it."""
    assert "Pin(20, Pin.OUT)" not in FW_CODE
    assert 'leds = {"L": Pin(18, Pin.OUT), "R": Pin(19, Pin.OUT)}' in FW_CODE
    assert 'leds["S"]' not in FW_CODE


def test_the_pico_never_parses_the_scan_itself():
    """One parser in the project: backend/ydlidar.py. The Pico must not second-guess a packet, or two
    checksum implementations drift apart and the app starts trusting the wrong one."""
    relay = FW_CODE[FW_CODE.index("class LidarRelay:"):FW_CODE.index("class TFLunaI2C:")]
    for forbidden in ("0xaa", "0xAA", "checksum", "HEAD_SIZE", "LSN"):
        assert forbidden not in relay, forbidden


def test_the_relay_is_bounded_so_it_cannot_starve_the_sensors():
    """The TF-Lunas are the safety-critical sensors; a 13 kB/s scan must never crowd them out."""
    assert fw.LIDAR_MAX_PER_CYCLE == 4 and fw.LIDAR_CHUNK == 192
    relay = FW_CODE[FW_CODE.index("class LidarRelay:"):FW_CODE.index("class TFLunaI2C:")]
    assert "len(out) < LIDAR_MAX_PER_CYCLE" in relay
    assert "self.buf = b\"\"" in relay, "a backlog must be dropped, never grown without limit"


def test_a_lidar_that_cannot_be_opened_does_not_stop_the_sensors():
    body = FW_CODE[FW_CODE.index("def main():"):]
    block = body[body.index("    lidar = None"):body.index("    parsers = {s[0]")]
    assert "except Exception" in block and "ERR,lidar" in block


def test_base64_of_one_chunk_fits_a_sensible_line():
    """192 bytes -> 256 base64 characters. Raw binary is impossible here: this channel splits on 0x0A."""
    assert len(base64.b64encode(b"x" * fw.LIDAR_CHUNK)) == 256


def test_the_pio_program_is_defined_at_module_level():
    """Caught on the real board, not by reasoning:

        File "main.py", line 1052, in _pio_uart_rx
        NameError: local variable referenced before assignment

    `pin`, `pins` and `x` are assembler keywords that rp2.asm_pio resolves itself. main() has a local
    named `pin` (the lamp loop), so a nested PIO function captures THAT variable, which is unassigned
    when the decorator runs. Keep the program out of any function that shadows an assembler keyword.
    """
    body = FW_CODE[FW_CODE.index("def main():"):]
    assert "def _pio_uart_rx" not in body, "the PIO program must not live inside main()"
    assert "def _pio_uart_rx" in FW_CODE[:FW_CODE.index("def main():")]


def test_the_module_still_imports_without_rp2():
    """The unit tests run on CPython, which has no rp2. The guard must keep the pure logic reachable."""
    assert fw._rp2 is None
    assert "except ImportError" in FW_CODE


def test_the_pio_framing_error_irq_does_not_block():
    """Seen on the board 2026-12-13: the right sensor gave one frame after boot, then STALE forever.

    irq(block, 4) waits for something to clear IRQ 4 and nothing in this firmware ever does, so the first
    framing error deadlocks the state machine permanently. The 10 s bench run met no framing error, which
    is why it passed. Resynchronising is the `wait(1, pin, 0)` that follows, not the IRQ.
    """
    prog = FW_CODE[FW_CODE.index("def _pio_uart_rx"):FW_CODE.index("def main():")]
    assert "irq(block" not in prog, "a blocking IRQ with no handler stalls the sensor for good"
    assert "irq(4)" in prog and 'wait(1, pin, 0)' in prog


def test_the_scan_command_is_resent_not_sent_once():
    """The Pico usually boots before the LiDAR's rail is up, so the first A5 60 reaches a dead sensor."""
    assert fw.LIDAR_RESTART_MS == 2000
    relay = FW_CODE[FW_CODE.index("class LidarRelay:"):FW_CODE.index("class TFLunaI2C:")]
    assert "LIDAR_RESTART_MS" in relay and "self._start()" in relay
    assert relay.count("self._start()") >= 2, "once at construction, and again after silence"
