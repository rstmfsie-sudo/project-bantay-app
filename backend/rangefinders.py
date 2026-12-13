"""Three Benewake TF-Luna sensors on a Raspberry Pi Pico W (firmware: firmware/pico_rangefinders/main.py v2).

The Pico is a separate USB serial device from the YDLIDAR; this link is independent of the LiDAR driver.
Pico -> PC (ASCII lines, XOR checksum of the text between '$' and '*'):
    $TFL,<seq>,<ms>,<id>,<pos>,<dist_cm>,<amp>,<status>*HH    per sensor, ~20 Hz
    $DIAG,<seq>,<ms>,<id>,<frames_ok>,<frames_bad>,<bytes>*HH   per sensor, 1 Hz
    $BOOT,<fw>,<id>:<pos>:<iface>:<pins>|...*HH                 at start, every 10 s
    $LID,<seq>,<base64 of one YDLIDAR packet>*HH                when the LiDAR is wired to the Pico

THE LIDAR OVER THIS LINK. The supported architecture puts the YDLIDAR on its own USB adapter (see
docs/HARDWARE.md). On 2026-12-13 it was instead wired to the Pico at GP20/GP21 and proven to work there:
39311 bytes in 3 s, 329 packets, ZERO bad checksums, 13104 B/s, which is 731 points per revolution at
6 Hz and exactly T-mini Plus spec. A relay benchmark moved all 39301 bytes over USB CDC using 22% of the
time, so the Pico has the throughput to forward it.

The scan is carried as base64 inside an ordinary checksummed line, NOT as raw binary, because this
channel is newline-delimited ASCII and a raw 0x0A inside a packet would split a frame in two. Base64
costs 33% more bytes (13104 -> ~17500 B/s), which the measured headroom covers.

Nothing here changes unless `lidar_via_pico` is turned on AND the firmware sends $LID lines. The
firmware does not send them yet, so by default this code never runs.
PC -> Pico: only `$TEST,<channel>,<0|1>` for the indicator self-test, and only to firmware 2.2 or later.
Older firmware never reads its input, so writing to it would fill the USB buffer and block both sides; see
send_command, which refuses anything earlier.

TIMESTAMPS. Every `$TFL` line carries the Pico's own `ticks_ms` and a sequence number. The tick is the
earliest time we know of for a reading, so it is kept and mapped onto this host's clock by
backend/timing.PicoClock; the host receive time is kept separately rather than standing in for it.

FRESHNESS. Each reading reports one of the five states in backend/timing.py, and a distance is only ever
shown while that state is CURRENT or DELAYED and the sensor reported a usable value. A side with no usable
measurement is NOT a measured clear road: vehicle.monitor reports valid=False for it instead of SAFE.
"""
from __future__ import annotations

import base64
import binascii
import logging
import threading
import time
from dataclasses import dataclass, field

from .calibration import correct
from . import timing

log = logging.getLogger("bantay.rangefinders")
PICO_VID = 0x2E8A
STALE_S = 0.5
# Fixed identity. The id is bound to the Pico peripheral (1 = UART0 GP16/17, 2 = UART1 GP8/9, 3 = I2C0 GP4/5)
# and no pin has ever changed. The SIDE LABELS were set on 2026-11-29 by the researcher's cover test, run on
# firmware 3.0 with the display and both lamps working: covering the sensor PHYSICALLY ON THE RIGHT moved the
# L channel - the left reading changed, the left lamp lit, and the left value on the display changed. That
# makes UART0 the LEFT sensor and UART1 the RIGHT one. It reverses a 2026-11-28 cover test which had looked
# at one output only; the 2026-11-29 test agreed across three outputs at once.
# This must match firmware SENSORS exactly (a test asserts it), and parse_line rejects any line whose id and
# position disagree with this table.
SENSORS = {1: ("TF-Luna Left", "L"), 2: ("TF-Luna Right", "R"), 3: ("TF-Luna Rear", "B")}
POS_TO_ID = {pos: sid for sid, (_, pos) in SENSORS.items()}
PICO_STATUSES = {"OK", "WEAK", "STALE", "NODATA", "BADFRAMES"}
SEQ_PERIOD = 1000000        # firmware: seq = (seq + 1) % 1000000


def checksum_ok(line: str) -> str | None:
    """Return the body of a '$body*HH' line if its XOR checksum matches, else None."""
    line = line.strip()
    if not line.startswith("$") or len(line) < 4 or line[-3] != "*":
        return None
    body, given = line[1:-3], line[-2:]
    cs = 0
    for ch in body:
        cs ^= ord(ch)
    try:
        return body if cs == int(given, 16) else None
    except ValueError:
        return None


def side_mismatch(line: str) -> tuple | None:
    """If `line` is a well-formed $TFL whose id and side disagree with SENSORS, return (id, sent, expected).

    This is the failure that has now cost two bench sessions. The firmware and the app each hold the
    id-to-side table, and parse_line rightly refuses a reading whose two halves disagree - but refusing it
    silently looks like a dead sensor, when the real cause is that the Pico is running a build from before
    the table was last corrected. Called only for lines parse_line already rejected, so it costs nothing on
    the normal path.
    """
    body = checksum_ok(line)
    if body is None:
        return None
    f = body.split(",")
    if len(f) != 8 or f[0] != "TFL":
        return None
    try:
        sid = int(f[3])
    except ValueError:
        return None
    sent = f[4]
    expected = SENSORS.get(sid, (None, None))[1]
    if expected is None or sent == expected or f[7] not in PICO_STATUSES:
        return None
    return sid, sent, expected


def parse_line(line: str) -> dict | None:
    """Validate and decode one Pico line. Returns None for anything malformed or inconsistent."""
    body = checksum_ok(line)
    if body is None:
        return None
    f = body.split(",")
    try:
        if f[0] == "TFL" and len(f) == 8:
            sid, pos, status = int(f[3]), f[4], f[7]
            if SENSORS.get(sid, (None, None))[1] != pos or status not in PICO_STATUSES:
                return None                                    # id/position mismatch or unknown status
            cm, amp = int(f[5]), int(f[6])
            return {"type": "TFL", "seq": int(f[1]), "ms": int(f[2]), "id": sid, "pos": pos,
                    "dist_m": cm / 100.0 if (status == "OK" and cm >= 0) else None,
                    "amp": amp if amp >= 0 else None, "status": status}
        if f[0] == "DIAG" and len(f) == 7:
            sid = int(f[3])
            if sid not in SENSORS:
                return None
            return {"type": "DIAG", "id": sid, "frames_ok": int(f[4]), "frames_bad": int(f[5]), "bytes": int(f[6])}
        if f[0] == "IND" and len(f) == 6:
            # the Pico's own lamp INTENT. "enabled" 0 means the firmware is not driving the pins at all,
            # so this is what it WOULD drive, never evidence that a lamp lit up.
            return {"type": "IND", "left": f[1], "left_on": f[2] == "1", "right": f[3],
                    "right_on": f[4] == "1", "enabled": f[5] == "1"}
        if f[0] == "CAL" and len(f) == 2:
            # the Pico reporting how many calibration points it is applying per sensor, so the app can see
            # that a pushed correction actually arrived
            out = {}
            for part in f[1].split("|"):
                if ":" in part:
                    a, b = part.split(":", 1)
                    try:
                        out[int(a)] = int(b)
                    except ValueError:
                        return None
            return {"type": "CAL", "points": out}
        if f[0] == "LCD" and len(f) == 6:
            # The firmware's own report on the display. `ok` 0 means it gave up drawing; measurement is
            # unaffected either way. This is what the Pico says, not proof that anything is visible.
            return {"type": "LCD", "page": f[1], "ok": f[2] == "1", "frames": int(f[3]),
                    "errors": int(f[4]), "error": f[5]}
        if f[0] == "BOOT" and len(f) == 3:
            return {"type": "BOOT", "fw": f[1], "sensors": f[2]}
        if f[0] == "LID" and len(f) == 3:
            # One YDLIDAR packet, base64-encoded. binascii raises on bad padding or bad characters, and a
            # corrupt payload must be dropped like any other malformed line rather than reaching the parser.
            try:
                data = base64.b64decode(f[2], validate=True)
            except (binascii.Error, ValueError):
                return None
            if not data:
                return None
            return {"type": "LID", "seq": int(f[1]), "data": data}
        if f[0] == "ERR":
            return {"type": "ERR", "text": ",".join(f[1:])}
    except (ValueError, IndexError):
        return None
    return None


@dataclass
class SensorState:
    id: int
    name: str
    pos: str
    dist_m: float | None = None       # last valid distance (shown only while fresh)
    amp: int | None = None
    status: str = "OFFLINE"           # Pico-reported status, or OFFLINE / SIMULATED
    last_rx_t: float | None = None    # last line received for this sensor
    last_ok_t: float | None = None    # last line with a valid distance
    seq: int | None = None
    pico_ms: int | None = None        # the Pico's own ticks_ms for the last line (raw, wraps)
    t_sensor: float | None = None     # that tick mapped onto the host monotonic clock (best known acq. time)
    t_rx: float | None = None         # host monotonic time the line was read off the serial port
    seq_gaps: int = 0                 # lines this sensor skipped: its own packets that never arrived
    frames_ok: int = 0
    frames_bad: int = 0
    bytes: int = 0
    source: str = "pico"              # pico | simulation

    def view(self, now: float, correction: dict | None = None, cfg: dict | None = None,
             link_up: bool = True) -> dict:
        """`m_raw` is exactly what the sensor reported; `m` is `m_raw` with the calibration correction
        applied (identical when no correction is active). The raw value is always kept and reported.

        `freshness` is one of the five states in backend/timing.py, and `m`/`m_raw` are None unless that
        state is usable. A side with no usable measurement is NOT a measured clear road: see
        vehicle.monitor, which reports valid=False for it rather than SAFE.
        """
        cfg = cfg or {"fresh_current_s": 0.15, "fresh_stale_s": STALE_S}
        age = None if self.last_rx_t is None else now - self.last_rx_t
        fv = timing.freshness(age, self.dist_m is not None, link_up and self.last_rx_t is not None, cfg)
        live = timing.usable(fv) and self.dist_m is not None
        # `fresh` is kept for the 1.0-1.2 interface and still means exactly what it did there: a line for
        # this sensor arrived recently. It is deliberately NOT the same as "carried a usable distance" - a
        # sensor that reports NODATA on time is present and must keep reporting its own status, so INVALID
        # counts as recent while STALE and DISCONNECTED do not.
        fresh = fv not in (timing.STALE, timing.DISCONNECTED)
        status = self.status if fresh else ("STALE" if self.last_rx_t else "OFFLINE")
        raw = self.dist_m if live else None
        corrected, extrapolated = correct(raw, correction)
        sd = (correction or {}).get("stdev_m")
        return {"id": self.id, "name": self.name, "pos": self.pos, "status": status, "fresh": fresh,
                "freshness": fv, "freshness_why": timing.FRESHNESS_WHY[fv],
                "m": corrected, "m_raw": raw, "amp": self.amp if fresh else None,
                "corrected": corrected is not None and raw is not None and abs(corrected - raw) > 1e-9,
                "extrapolated": extrapolated, "correction_mode": (correction or {}).get("mode", "none"),
                "age_s": None if age is None else round(age, 3),
                # Three times, deliberately kept apart. t_sensor is the Pico's own tick mapped onto this
                # host's clock and is the earliest time we know of; t_rx is when the line reached the host.
                "pico_ms": self.pico_ms, "t_sensor": self.t_sensor, "t_rx": self.t_rx,
                "latency_s": (None if (self.t_sensor is None or self.t_rx is None)
                              else round(self.t_rx - self.t_sensor, 4)),
                # Only a calibration run can say how much a reading scatters. Until one exists this is None,
                # never a figure copied out of a datasheet.
                "uncertainty_m": sd,
                "uncertainty_why": ("1 sigma of this sensor's calibration run" if sd is not None
                                    else "no calibration run recorded for this sensor"),
                "seq": self.seq, "seq_gaps": self.seq_gaps,
                "last_ok_t": self.last_ok_t, "frames_ok": self.frames_ok, "frames_bad": self.frames_bad,
                "bytes": self.bytes, "source": self.source}


@dataclass
class LinkStatus:
    state: str = "disconnected"        # disconnected | connected | stale | error | disabled | simulation
    port: str | None = None
    message: str = "Pico W not plugged in"
    firmware: str | None = None
    rate_hz: float = 0.0
    lines_ok: int = 0
    lines_bad: int = 0
    # Lines refused because the Pico's id-to-side table disagrees with this app's: {id: (sent, expected)}.
    # A non-empty value means the firmware needs re-uploading, not that a sensor has failed.
    side_mismatches: dict = field(default_factory=dict)
    errors: list = field(default_factory=list)
    last_t: float | None = None
    connects: int = 0
    lamps: dict | None = None          # last $IND line: the Pico's lamp intent, not proof a lamp is lit
    display: dict | None = None        # last $LCD line: what the firmware says about the ILI9341 panel
    # {sensor id: number of calibration points the Pico is applying}, from its own $CAL report. Proof the
    # push arrived, rather than an assumption that it did.
    calibration_applied: dict = field(default_factory=dict)
    sent: dict = field(default_factory=dict)   # {kind: (count, last_t)} of what the app wrote to the Pico
    # $LID relay counters. All zero unless the LiDAR is wired to the Pico AND the firmware forwards it.
    lidar_lines: int = 0               # $LID lines accepted off the wire
    lidar_packets_ok: int = 0          # packets whose YDLIDAR checksum verified
    lidar_packets_bad: int = 0         # packets the YDLIDAR parser rejected
    lidar_scans: int = 0               # complete revolutions handed on
    lidar_last_t: float | None = None  # host time of the last accepted $LID line


class RangefinderLink(threading.Thread):
    """Independent USB-serial connection to the Pico W. Reconnects by itself; never touches the LiDAR port."""

    def __init__(self, get_cfg):
        super().__init__(daemon=True, name="rangefinders")
        self.get_cfg = get_cfg
        self.status = LinkStatus()
        self.sensors = {sid: SensorState(sid, name, pos) for sid, (name, pos) in SENSORS.items()}
        self._halt = threading.Event()
        self._ser = None
        # Maps the Pico's free-running ticks_ms onto this host's monotonic clock; see backend/timing.py.
        self.clock = timing.PicoClock()
        self.lock = threading.Lock()
        # {pos: correction record from the calibration store}; the Engine keeps this up to date.
        self.corrections: dict[str, dict] = {}
        # Set by the Engine to receive complete revolutions relayed through the Pico as $LID lines. While
        # it is None the LiDAR branch still counts packets but hands nothing on, so turning the relay on
        # cannot change what the app displays until the Engine opts in.
        self.on_scan = None
        self._lidar_parser = None       # built on the first $LID line, so the import costs nothing otherwise
        self._lidar_assembler = None

    # ------------------------------------------------------------------ public
    def stop(self):
        self._halt.set()

    def views(self, now=None) -> list[dict]:
        now = time.time() if now is None else now
        try:
            cfg = self.get_cfg()
        except Exception:                       # a view must never fail because settings could not be read
            cfg = None
        up = self.status.state in ("connected", "stale", "simulation")
        with self.lock:
            return [s.view(now, self.corrections.get(s.pos), cfg, up) for s in self.sensors.values()]

    def readings(self, now=None) -> dict:
        """{pos: metres or None} for fresh, valid readings only, with any calibration correction applied."""
        return {v["pos"]: v["m"] for v in self.views(now)}

    def raw_readings(self, now=None) -> dict:
        """{pos: metres or None} as reported by the sensor. Calibration collection MUST use these."""
        return {v["pos"]: v["m_raw"] for v in self.views(now)}

    def times(self, now=None) -> dict:
        """{pos: best known acquisition time, in host seconds} for fresh readings only, else None.

        This is the Pico's own tick mapped onto the host clock, not the time the line arrived. Fusion uses it
        to refuse a comparison between readings taken too far apart; see backend/timing.py.
        """
        return {v["pos"]: (v["t_sensor"] if v["m"] is not None else None) for v in self.views(now)}

    def firmware_tuple(self) -> tuple:
        """The Pico's reported firmware as (major, minor), or (0, 0) when it has not said."""
        try:
            return tuple(int(x) for x in (self.status.firmware or "").split(".")[:2])
        except ValueError:
            return (0, 0)

    def send_command(self, body: str, min_fw=(2, 2), kind: str = "cmd", quiet: bool = False) -> bool:
        """Write ONE '$body*HH' line to the Pico.

        Firmware 2.2 and later drains its USB input every cycle; older firmware never reads, so writing to
        it would fill the receive buffer and block both sides. Each command states the firmware it needs:
        2.2 for $TEST, 3.0 for $PAGE, $ST and $RAD.

        `quiet` is for the display feed, which runs continuously: a missing Pico or an old firmware returns
        False instead of raising, so a display update can never interrupt measurement or fill the log.
        """
        fw = self.firmware_tuple()
        if fw < tuple(min_fw):
            if quiet:
                return False
            need = ".".join(str(x) for x in min_fw)
            raise RuntimeError(f"Pico firmware {self.status.firmware or 'unknown'} does not accept this "
                               f"command: upload v{need} or later")
        ser = self._ser
        if ser is None:
            if quiet:
                return False
            raise RuntimeError("Pico is not connected")
        cs = 0
        for ch in body:
            cs ^= ord(ch)
        try:
            with self.lock:
                ser.write(("$%s*%02X\n" % (body, cs)).encode())
        except Exception as e:                  # unplugged mid-write: the reader thread will reconnect
            if quiet:
                return False
            raise RuntimeError(f"Could not write to the Pico: {type(e).__name__}: {e}")
        n, _t = self.status.sent.get(kind, (0, None))
        self.status.sent[kind] = (n + 1, time.time())
        return True

    def send_page(self, page: int) -> bool:
        """Ask the firmware to show one display page, or -1 for automatic rotation."""
        return self.send_command("PAGE,%d" % int(page), min_fw=(3, 0), kind="page")

    def send_state(self, lidar: int, objects: int, risk: str, source: str) -> bool:
        """Send the display-only facts that only the PC knows. It can never change a lamp or a level."""
        risk = (risk or "UNKNOWN").replace(",", "")[:10]
        source = (source or "?").replace(",", "")[:10]
        return self.send_command("ST,%d,%d,%s,%s" % (int(lidar), max(0, int(objects)), risk, source),
                                 min_fw=(3, 0), kind="state", quiet=True)

    def send_calibration(self, sid: int, points_cm) -> bool:
        """Push one sensor's calibration to the Pico as whole-centimetre (raw, reference) pairs.

        Without this the Pico would show and judge RAW centimetres on its display and lamps while the app
        showed corrected ones, so the two would disagree the moment a calibration existed. The app remains
        the owner of the correction; the Pico only applies what it is given, and reports back how many
        points it holds. Rounding to centimetres costs at most 0.5 cm, far inside the TF-Luna's +/-6 cm.
        """
        pts = []
        for raw_m, ref_m in (points_cm or [])[:6]:
            pts.append(int(round(float(raw_m) * 100)))
            pts.append(int(round(float(ref_m) * 100)))
        body = "CAL,%d%s" % (int(sid), ("," + ",".join(str(v) for v in pts)) if pts else "")
        return self.send_command(body, min_fw=(3, 0), kind="cal", quiet=True)

    def send_radar(self, step_deg: float, decimetres) -> bool:
        """Send one radar frame: nearest range per angular sector, in decimetres, 0 meaning no return.

        The Pico has no LiDAR, so this is the only way its radar page can show real points. Nothing is
        interpolated: a sector with no measured return is sent as 0 and the firmware draws nothing there.
        """
        body = "RAD,%d,%s" % (int(round(step_deg * 10)), ",".join(str(int(d)) for d in decimetres))
        return self.send_command(body, min_fw=(3, 0), kind="radar", quiet=True)

    def reconnect(self):
        """Drop the serial connection; the thread reopens it on its next cycle (no restart of the app)."""
        ser, self._ser = self._ser, None
        if ser is not None:
            try:
                ser.close()
            except Exception:
                pass
        return bool(ser)

    def inject_simulated(self, readings: dict, now=None):
        """Simulation source: digital-twin ray casts, marked SIMULATED (never reported as Pico data)."""
        now = time.time() if now is None else now
        with self.lock:
            for pos, m in readings.items():
                s = self.sensors[POS_TO_ID[pos]]
                s.dist_m, s.amp, s.status, s.source = m, None, "SIMULATED", "simulation"
                # A simulated reading has no sensor of its own, so its acquisition time IS the host time.
                # It is still filled in, so the freshness and alignment logic behaves the same way.
                s.pico_ms, s.t_sensor, s.t_rx = None, now, now
                s.last_rx_t = now
                if m is not None:
                    s.last_ok_t = now

    def handle_line(self, raw: str, now=None) -> bool:
        """Apply one received line. Returns True if it was valid. Public so the parser can be tested directly."""
        now = time.time() if now is None else now
        msg = parse_line(raw)
        st = self.status
        if msg is None:
            if raw.strip():
                st.lines_bad += 1
                mm = side_mismatch(raw)
                if mm:
                    sid, sent, expected = mm
                    if st.side_mismatches.get(sid) != (sent, expected):
                        log.warning("Pico sensor %d calls itself %s; this app expects %s. The firmware on "
                                    "the Pico predates the last side correction: re-upload "
                                    "firmware/pico_rangefinders/main.py.", sid, sent, expected)
                    st.side_mismatches[sid] = (sent, expected)
            return False
        st.lines_ok += 1
        st.last_t = now
        with self.lock:
            if msg["type"] == "TFL":
                s = self.sensors[msg["id"]]
                if s.seq is not None and msg["seq"] == s.seq:
                    return True                                     # duplicate line
                if s.seq is not None:
                    # The firmware's seq counts its own cycles, so a step of more than one means this
                    # sensor's packets went missing, not that the host fell behind.
                    gap = (msg["seq"] - s.seq) % SEQ_PERIOD
                    if gap > 1:
                        s.seq_gaps += gap - 1
                s.seq, s.status, s.amp, s.source = msg["seq"], msg["status"], msg["amp"], "pico"
                s.dist_m = msg["dist_m"]
                s.pico_ms = msg["ms"]
                s.t_sensor = self.clock.update(msg["ms"], now)
                s.t_rx = now
                s.last_rx_t = now
                if msg["dist_m"] is not None:
                    s.last_ok_t = now
            elif msg["type"] == "DIAG":
                s = self.sensors[msg["id"]]
                s.frames_ok, s.frames_bad, s.bytes = msg["frames_ok"], msg["frames_bad"], msg["bytes"]
            elif msg["type"] == "CAL":
                st.calibration_applied = dict(msg["points"])
            elif msg["type"] == "LCD":
                st.display = {k: msg[k] for k in ("page", "ok", "frames", "errors", "error")}
                st.display["t"] = now
            elif msg["type"] == "IND":
                st.lamps = {k: msg[k] for k in ("left", "left_on", "right", "right_on", "enabled")}
                st.lamps["t"] = now
            elif msg["type"] == "BOOT":
                if st.firmware is None or msg["fw"] != st.firmware:
                    # A reboot restarts ticks_ms from an arbitrary value, so the old mapping is worthless.
                    self.clock.reset("Pico reported BOOT")
                st.firmware = msg["fw"]
            elif msg["type"] == "ERR":
                st.errors = (st.errors + [msg["text"]])[-5:]
                log.warning("Pico reported: %s", msg["text"])
            elif msg["type"] == "LID":
                self._feed_lidar(msg["data"], now)
        return True

    def _feed_lidar(self, data: bytes, now: float):
        """Push relayed YDLIDAR bytes through the SAME parser the direct-USB driver uses.

        backend/ydlidar.py already validates checksums, resynchronises after corruption and splits
        revolutions on the zero packet. Reusing it means the relay cannot drift from the direct path, and
        a scan arriving this way is assembled by identical code.
        """
        if self._lidar_parser is None:
            from .ydlidar import PacketParser, ScanAssembler
            self._lidar_parser, self._lidar_assembler = PacketParser(), ScanAssembler()
        st = self.status
        st.lidar_lines += 1
        st.lidar_last_t = now
        before_ok, before_bad = self._lidar_parser.ok, self._lidar_parser.bad
        packets = self._lidar_parser.feed(data)
        st.lidar_packets_ok += self._lidar_parser.ok - before_ok
        st.lidar_packets_bad += self._lidar_parser.bad - before_bad
        for pkt in packets:
            scan = self._lidar_assembler.push(pkt)
            if scan is None:
                continue
            st.lidar_scans += 1
            if self.on_scan is not None:
                try:
                    self.on_scan(scan)
                except Exception:       # a consumer must never kill the link that feeds the TF-Lunas
                    log.exception("on_scan raised on a relayed LiDAR scan")

    @staticmethod
    def find_port(cfg_port: str) -> str | None:
        from serial.tools import list_ports
        if cfg_port and cfg_port != "auto":
            return cfg_port
        picos = [p.device for p in list_ports.comports() if p.vid == PICO_VID]
        return picos[0] if picos else None

    # ------------------------------------------------------------------ thread
    def run(self):
        import serial
        st = self.status
        while not self._halt.is_set():
            cfg = self.get_cfg()
            if cfg["source"] == "simulation":
                st.state, st.message = "simulation", "Simulation: TF-Luna readings come from the digital twin"
                time.sleep(0.5)
                continue
            if not cfg["rf_enabled"]:
                st.state, st.message = "disabled", "TF-Luna sensors turned off in Settings"
                time.sleep(1)
                continue
            port = self.find_port(cfg["rf_port"])
            if not port:
                st.state, st.port, st.message = "disconnected", None, "Pico W not plugged in"
                time.sleep(1)
                continue
            try:
                ser = serial.serial_for_url(port, baudrate=115200, timeout=0.1)
            except Exception as e:
                st.state, st.message = "error", f"Cannot open {port}: {e}"
                log.warning("pico: %s", st.message)
                time.sleep(2)
                continue
            st.connects += 1
            st.side_mismatches = {}        # a different Pico, or a re-uploaded one, deserves a fresh verdict
            self.clock.reset("serial port reopened")
            self._ser, st.port = ser, port
            st.state, st.message = "stale", "Connected; waiting for TF-Luna lines (is BANTAY firmware v2 on the Pico?)"
            buf, n, t0 = b"", 0, time.time()
            try:
                while not self._halt.is_set():
                    c = self.get_cfg()
                    if not c["rf_enabled"] or c["source"] == "simulation" or c["rf_port"] not in ("auto", port):
                        break
                    buf += ser.read(ser.in_waiting or 1)
                    *lines, buf = buf.split(b"\n")
                    if len(buf) > 4096:
                        buf = b""                                       # garbage without newlines
                    for raw in lines:
                        if self.handle_line(raw.decode("ascii", "replace")):
                            n += 1
                    now = time.time()
                    if now - t0 >= 1:
                        st.rate_hz, n, t0 = n / (now - t0), 0, now
                    fresh = st.last_t is not None and now - st.last_t < 1.0
                    st.state = "connected" if fresh else "stale"
                    if fresh:
                        if st.side_mismatches:
                            # Do not report this as healthy. Every reading from these sensors is being
                            # thrown away, and the lamps and display on the Pico are using the old sides.
                            bad = ", ".join(
                                f"sensor {sid} says {sent} but should say {exp}"
                                for sid, (sent, exp) in sorted(st.side_mismatches.items()))
                            st.message = (f"WRONG FIRMWARE: {bad}. The Pico is running a build from before "
                                          f"the last left/right correction, so its readings are refused and "
                                          f"its lamps and display show the old sides. Re-upload "
                                          f"firmware/pico_rangefinders/main.py with Thonny.")
                        else:
                            st.message = f"Receiving · firmware {st.firmware or '?'}"
            except Exception as e:                                       # unplugged mid-stream, etc.
                st.state, st.message = "error", f"Lost the Pico: {type(e).__name__}"
                log.warning("pico: %s", e)
            finally:
                self._ser = None
                try:
                    ser.close()
                except Exception:
                    pass
            time.sleep(0.5)
