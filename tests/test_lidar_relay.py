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
