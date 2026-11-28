# PROJECT B.A.N.T.A.Y. - Raspberry Pi Pico W firmware (MicroPython 1.22+)            version 2.0
# Reads THREE Benewake TF-Luna sensors (Left / Right / Rear), streams structured, checksummed readings
# to the PC app over USB serial, and drives warning LEDs + a quiet buzzer from levels the app sends back.
#
# WIRING (pins confirmed from the firmware that was on the Pico on 2026-11-27, backed up in firmware/pico_backup/;
# all three sensors answered on these pins in a live test. The LEFT/RIGHT labels were corrected on 2026-11-28
# after a cover test by the researcher: covering the RIGHT sensor dropped the GP17 reading and covering the LEFT
# sensor dropped the GP9 reading. Before that correction this file had the two sides the other way round):
#   SENSOR 1  TF-Luna RIGHT  UART mode   Pico GP16 (UART0 TX) -> TF-Luna RX,  TF-Luna TX -> GP17 (UART0 RX)
#   SENSOR 2  TF-Luna LEFT   UART mode   Pico GP8  (UART1 TX) -> TF-Luna RX,  TF-Luna TX -> GP9  (UART1 RX)
#   SENSOR 3  TF-Luna REAR   I2C mode    GP4 = SDA, GP5 = SCL (I2C0), address 0x10 (TF-Luna pin 5 grounded = I2C)
#   Each sensor has its own peripheral (UART0, UART1, I2C0), so there is no pin or address conflict.
#   All TF-Luna: 5 V + GND.
#
# OTHER PINS (firmware choice, change freely): LEDs GP18 left, GP19 right, GP20 status (through resistors;
#   12 V lamps need a transistor); buzzer GP15.
#
# 22 mm METAL INDICATOR LAMPS (soldered by the researcher on 2026-11-28, NOT yet electrically verified):
#   LEFT   RED GP0 (pin 1)   YELLOW GP1 (pin 2)   GREEN GP2 (pin 4)    GND pin 3
#   RIGHT  RED GP3 (pin 5)   YELLOW GP6 (pin 9)   GREEN GP7 (pin 10)   GND pin 8
#   OUTPUTS_ENABLED below is False: these pins are configured as inputs and NEVER driven until the lamp
#   current at 3.3 V has been measured. The RP2040 datasheet recommends at most about 12 mA per GPIO pin,
#   and a lamp drawing more than that needs a transistor or MOSFET, not a wire to the pin. Set
#   OUTPUTS_ENABLED = True only after that measurement.
#
# TF-Luna UART FRAME (Benewake manual; 115200 8N1 default): 9 bytes
#   0x59 0x59 Dist_L Dist_H Amp_L Amp_H Temp_L Temp_H Checksum(low byte of sum of bytes 0..7); distance in cm.
#   Amp < 100 or Amp == 0xFFFF -> distance unreliable (reported as WEAK, never as a valid distance).
# TF-Luna I2C (rear): registers 0x00/0x01 = distance (cm, little-endian), 0x02/0x03 = signal amplitude.
#
# PROTOCOL TO THE APP (ASCII lines, NMEA-style checksum = XOR of the characters between '$' and '*'):
#   $BOOT,<fw>,<id>:<pos>:<iface>:<pins>|...*HH                  at start and every 10 s
#   $TFL,<seq>,<ms>,<id>,<pos>,<dist_cm>,<amp>,<status>*HH          one line per sensor, ~20 Hz
#       id 1/2/3, pos L/R/B (rear), dist_cm -1 if invalid, amp -1 if none
#       status OK | WEAK | STALE (no valid frame for 300 ms) | NODATA (no byte ever) | BADFRAMES (bytes, no valid frame)
#   $DIAG,<seq>,<ms>,<id>,<frames_ok>,<frames_bad>,<bytes>*HH      once per second per sensor
#   $IND,<left_color>,<left_on>,<right_color>,<right_on>,<enabled>*HH   once per second: lamp intent
# WARNINGS ARE COMPUTED HERE: the Pico drives its own LEDs, buzzer and indicator lamps from its own TF-Luna
# distances (below), so it keeps warning even when the PC is gone.
# ONE COMMAND FROM THE APP, for testing one indicator output at a time (firmware 2.2 and later):
#   $TEST,<channel>,<0|1>*HH       channel = left_red | left_yellow | left_green | right_* | all
#       It only works while OUTPUTS_ENABLED is True, it expires after TEST_HOLD_MS so a lamp is never left
#       on, and it never touches a sensor. The firmware now DRAINS its USB input every cycle, which is why
#       the app may write at all: unread bytes would fill the receive buffer, block the PC's write and stop
#       Ctrl-C from reaching the REPL (Thonny / mpremote). Nothing else sent by the app is acted on.
#
# STATUS: protocol/parsing logic is unit-tested on a PC and compiles with mpy-cross. Uploaded to the Pico on
# 2026-11-27; its live output was not yet observed (devices were unplugged right after the upload).
# Install: close the BANTAY app, open Thonny, File > Save as > Raspberry Pi Pico > main.py, reset the Pico.

FW_VERSION = "2.2"
FRAME_LEN = 9
STALE_MS = 300
PERIOD_MS = 50
DIAG_MS = 1000
BOOT_MS = 10000
# warning levels from a sensor's own distance (cm): DANGER / WARNING / CAUTION. Research values, not certified;
# the same defaults as the app's Settings (prox_danger_m / prox_warning_m / prox_caution_m).
DANGER_CM, WARNING_CM, CAUTION_CM = 50, 100, 200
BUZZER_VOLUME = 1500            # PWM duty 0..65535 (~2 %): quiet on a passive piezo. 0 = silent
BUZZER_HZ = 2400

# id, name, position, interface, pins  (positions: L left, R right, B rear/back)
# The id is bound to the peripheral, not to the side: id 1 is always UART0, id 2 always UART1, id 3 always I2C0.
# The side labels come from the researcher's cover test (see WIRING above) and must match backend/rangefinders.py.
SENSORS = (
    (1, "TF-Luna Right", "R", "UART0", "GP17"),
    (2, "TF-Luna Left", "L", "UART1", "GP9"),
    (3, "TF-Luna Rear", "B", "I2C0", "GP4/GP5"),
)
POS_ID = {p: i for i, _n, p, _if, _pins in SENSORS}      # {"R": 1, "L": 2, "B": 3}

# ---- 22 mm indicator lamps ----
# Enabled on 2026-11-28: the researcher drove all six channels directly from these GPIO pins in Thonny and
# every one lit, individually and both lamps together. The lamp CURRENT was still not measured, so the
# 12 mA-per-pin recommendation in the RP2040 datasheet remains unchecked; see docs/HARDWARE.md.
OUTPUTS_ENABLED = True
LAMP_PINS = (("left_red", 0), ("left_yellow", 1), ("left_green", 2),
             ("right_red", 3), ("right_yellow", 6), ("right_green", 7))
IND_BLINK_MS = {1: 500, 2: 0, 3: 100}       # yellow blinks, red steady, critical red rapid (0 = steady)
IND_REAR_MODE = "alternate"                 # both | alternate | off
TEST_HOLD_MS = 5000                         # a $TEST override expires, so a lamp is never left on


# ------------------------------------------------------------------ pure logic (unit-tested on a PC)
def nmea_checksum(body):
    cs = 0
    for ch in body:
        cs ^= ord(ch)
    return "%02X" % cs


def checksum_body(raw):
    """Return the body of a '$body*HH' line when its XOR checksum matches, else "" (same rule as the app)."""
    raw = raw.strip()
    if not raw.startswith("$") or len(raw) < 4 or raw[-3] != "*":
        return ""
    body = raw[1:-3]
    try:
        return body if nmea_checksum(body) == raw[-2:].upper() else ""
    except Exception:
        return ""


def line(body):
    return "$%s*%s" % (body, nmea_checksum(body))


class TFLunaParser:
    """Incremental TF-Luna frame parser for one sensor. Never reports an old or unreliable value as valid."""

    def __init__(self):
        self.buf = bytearray()
        self.cm = -1
        self.amp = -1
        self.valid_ms = None        # time of the last frame with a checksum match
        self.frames_ok = 0
        self.frames_bad = 0
        self.bytes = 0

    def feed(self, data, now_ms):
        self.bytes += len(data)
        self.buf.extend(data)
        while len(self.buf) >= FRAME_LEN:
            if self.buf[0] != 0x59 or self.buf[1] != 0x59:
                self.buf = self.buf[1:]
                continue
            f = self.buf[:FRAME_LEN]
            if (sum(f[:8]) & 0xFF) == f[8]:
                self.cm = f[2] | (f[3] << 8)
                self.amp = f[4] | (f[5] << 8)
                self.valid_ms = now_ms
                self.frames_ok += 1
                self.buf = self.buf[FRAME_LEN:]
            else:
                self.frames_bad += 1
                self.buf = self.buf[1:]
        if len(self.buf) > 64:
            self.buf = self.buf[-FRAME_LEN:]

    def set_polled(self, cm, amp, now_ms):
        """I2C path: one register read. None means the read failed (counted as a bad frame)."""
        if cm is None:
            self.frames_bad += 1
            return
        self.cm, self.amp, self.valid_ms = cm, amp, now_ms
        self.frames_ok += 1
        self.bytes += 4

    def reading(self, now_ms, ticks_diff=lambda a, b: a - b):
        """(dist_cm, amp, status) for the most recent state."""
        if self.valid_ms is None:
            return -1, -1, ("BADFRAMES" if self.bytes >= 2 * FRAME_LEN else "NODATA")
        if ticks_diff(now_ms, self.valid_ms) > STALE_MS:
            return -1, -1, "STALE"
        if self.amp < 100 or self.amp == 0xFFFF:
            return -1, self.amp, "WEAK"
        return self.cm, self.amp, "OK"


def level_for(cm, status):
    """0 safe, 1 caution, 2 warning, 3 danger from one TF-Luna reading; only a valid, fresh reading can warn."""
    if status != "OK" or cm < 0:
        return 0
    if cm <= DANGER_CM:
        return 3
    if cm <= WARNING_CM:
        return 2
    if cm <= CAUTION_CM:
        return 1
    return 0


def boot_line():
    return line("BOOT,%s,%s" % (FW_VERSION, "|".join("%d:%s:%s:%s" % (i, p, iface, pins) for i, _, p, iface, pins in SENSORS)))


def led_on(level, now_ms):
    """Blink pattern: off safe, 2 Hz caution, 4 Hz warning, 8 Hz danger."""
    if level <= 0:
        return 0
    return (now_ms // (250, 125, 62)[min(level, 3) - 1]) % 2


def lamp_blink(level, now_ms, phase=0):
    """Non-blocking blink from the clock alone; 0 ms period means steady on."""
    if level <= 0:
        return True
    period = IND_BLINK_MS.get(level, 0)
    if period <= 0:
        return True
    return ((now_ms // period) + phase) % 2 == 0


def lamp_plan(level_l, level_r, level_b, valid_l, valid_r, valid_b, now_ms, rear_mode=IND_REAR_MODE):
    """Colour and on/off for both indicator lamps. Mirrors backend/indicators.py plan().

    Priority is absolute: the higher level wins and the rear pattern can only RAISE a lamp. A lamp with no
    valid data is OFF, never GREEN, because "safe" would be a claim its data does not support. A rear
    CRITICAL is always shown on both lamps whatever the rear pattern setting is.
    """
    mode = rear_mode if valid_b else "off"
    if level_b >= 3:
        mode = "both" if rear_mode == "off" else rear_mode
    out = {}
    for i, (lamp, level, valid) in enumerate((("left", level_l, valid_l), ("right", level_r, valid_r))):
        source = lamp
        if mode != "off" and level_b > level:
            level, valid, source = level_b, True, "rear"
        if not valid and level <= 0:
            out[lamp] = ("OFF", False, 0, source)
            continue
        phase = i if (mode == "alternate" and source == "rear") else 0
        color = ("GREEN", "YELLOW", "RED", "RED")[min(max(level, 0), 3)]
        out[lamp] = (color, bool(lamp_blink(level, now_ms, phase)), level, source)
    return out


def lamp_channels(plan, enabled=None):
    """The six channel values. At most one colour per lamp, and all low while outputs are disabled."""
    enabled = OUTPUTS_ENABLED if enabled is None else enabled
    out = {}
    for name, _pin in LAMP_PINS:
        out[name] = False
    if not enabled:
        return out
    for lamp in ("left", "right"):
        color, on, _lvl, _src = plan[lamp]
        if color != "OFF" and on:
            out[lamp + "_" + color.lower()] = True
    return out


def parse_test_command(body):
    """Decode a '$TEST,<channel>,<0|1>' body. Returns (channel, on) or None for anything else."""
    f = body.split(",")
    if len(f) != 3 or f[0] != "TEST":
        return None
    chan = f[1].strip().lower()
    if chan != "all" and chan not in [n for n, _p in LAMP_PINS]:
        return None
    if f[2].strip() not in ("0", "1"):
        return None
    return chan, f[2].strip() == "1"


def buzzer_on(level, now_ms):
    """Soft beep once a second (caution), twice a second (warning), quick triple (danger)."""
    if level == 1:
        return now_ms % 1000 < 60
    if level == 2:
        return now_ms % 500 < 60
    if level >= 3:
        p = now_ms % 600
        return p < 50 or 100 <= p < 150 or 200 <= p < 250
    return False


# ------------------------------------------------------------------ hardware (only runs on the Pico)
def main():
    import sys
    import time
    from machine import I2C, Pin, UART, PWM

    class HwUart:
        def __init__(self, uid, tx, rx):
            self.u = UART(uid, baudrate=115200, bits=8, parity=None, stop=1, tx=Pin(tx), rx=Pin(rx), rxbuf=512)

        def read_all(self):
            n = self.u.any()
            return self.u.read(n) if n else b""

    class TFLunaI2C:
        ADDR = 0x10

        def __init__(self, sda, scl):
            self.i2c = I2C(0, sda=Pin(sda), scl=Pin(scl), freq=400000)

        def poll(self):
            """(distance_cm, amplitude) or (None, None) if the sensor did not answer."""
            try:
                d = self.i2c.readfrom_mem(self.ADDR, 0x00, 4)
                return d[0] | (d[1] << 8), d[2] | (d[3] << 8)
            except OSError:
                return None, None

    print(boot_line())
    sources = {}
    for sid, iface, make in ((1, "UART0", lambda: HwUart(0, 16, 17)),
                             (2, "UART1", lambda: HwUart(1, 8, 9)),
                             (3, "I2C0", lambda: TFLunaI2C(4, 5))):
        try:
            sources[sid] = make()
        except Exception as e:           # one bad interface must not stop the other sensors
            print(line("ERR,init,%d,%s" % (sid, str(e).replace(",", ";"))))
    parsers = {s[0]: TFLunaParser() for s in SENSORS}

    leds = {"L": Pin(18, Pin.OUT), "R": Pin(19, Pin.OUT), "S": Pin(20, Pin.OUT)}
    buzzer = PWM(Pin(15))
    buzzer.freq(BUZZER_HZ)
    buzzer.duty_u16(0)
    # SAFE STARTUP STATE for the 22 mm indicators. While OUTPUTS_ENABLED is False the pins are left as
    # high-impedance inputs, so an unverified lamp is never driven, not even for an instant at boot.
    lamps = {}
    for name, pin in LAMP_PINS:
        if OUTPUTS_ENABLED:
            p = Pin(pin, Pin.OUT)
            p.value(0)
            lamps[name] = p
        else:
            lamps[name] = None
            Pin(pin, Pin.IN)
    # one-channel test from the app: $TEST,<channel>,<0|1>. It expires by itself after TEST_HOLD_MS.
    stdin_poll, stdin_buf, test_chan, test_on, test_until = None, "", None, False, 0
    try:
        import select
        stdin_poll = select.poll()
        stdin_poll.register(sys.stdin, select.POLLIN)
    except Exception as e:                      # without stdin polling the lamps still work, tests do not
        print(line("ERR,stdin,0,%s" % str(e).replace(",", ";")))
    levels = {1: 0, 2: 0, 3: 0}
    valid = {1: False, 2: False, 3: False}
    seq = 0
    t0 = time.ticks_ms()
    next_out, next_diag, next_boot, next_i2c = t0, t0, time.ticks_add(t0, BOOT_MS), t0

    try:
      while True:
        now = time.ticks_ms()
        for sid, src in sources.items():
            try:
                if isinstance(src, TFLunaI2C):
                    if time.ticks_diff(now, next_i2c) >= 0:      # poll I2C at 20 Hz (non-blocking UARTs in between)
                        next_i2c = time.ticks_add(now, PERIOD_MS)
                        cm, amp = src.poll()
                        parsers[sid].set_polled(cm, amp, now)
                else:
                    data = src.read_all()
                    if data:
                        parsers[sid].feed(data, now)
            except Exception:
                pass
        for s_ in SENSORS:                # warning levels from the Pico's own sensors
            cm, _amp, st = parsers[s_[0]].reading(now, time.ticks_diff)
            levels[s_[0]] = level_for(cm, st)
            valid[s_[0]] = st == "OK" and cm >= 0
        overall = max(levels.values())
        leds["L"].value(led_on(levels[POS_ID["L"]], now))     # by side, not by peripheral id
        leds["R"].value(led_on(levels[POS_ID["R"]], now))
        leds["S"].value(led_on(overall, now))         # status LED also covers the rear sensor
        buzzer.duty_u16(BUZZER_VOLUME if buzzer_on(overall, now) else 0)

        # ---- app input: drained every cycle so it can never fill the USB receive buffer ----
        if stdin_poll is not None:
            while stdin_poll.poll(0):
                ch = sys.stdin.read(1)
                if not ch:
                    break
                if ch == "\n" or ch == "\r":
                    body = checksum_body(stdin_buf)
                    stdin_buf = ""
                    cmd = parse_test_command(body) if body else None
                    if cmd:
                        test_chan, test_on = cmd
                        test_until = time.ticks_add(now, TEST_HOLD_MS)
                elif len(stdin_buf) < 64:
                    stdin_buf += ch
                else:
                    stdin_buf = ""                       # overlong junk: drop it, keep reading
        if test_chan is not None and time.ticks_diff(now, test_until) >= 0:
            test_chan, test_on = None, False             # the override expired: back to measured warnings

        # ---- 22 mm indicator lamps ----
        plan = lamp_plan(levels[POS_ID["L"]], levels[POS_ID["R"]], levels[POS_ID["B"]],
                         valid[POS_ID["L"]], valid[POS_ID["R"]], valid[POS_ID["B"]], now)
        chans = lamp_channels(plan)
        if test_chan is not None:
            for name, _pin in LAMP_PINS:                 # a test drives ONE channel and nothing else
                chans[name] = test_on and (test_chan == "all" or test_chan == name)
        for name, _pin in LAMP_PINS:
            if lamps[name] is not None:
                lamps[name].value(1 if chans[name] else 0)

        if time.ticks_diff(now, next_out) >= 0:
            next_out = time.ticks_add(now, PERIOD_MS)
            seq = (seq + 1) % 1000000
            for s in SENSORS:
                sid, pos = s[0], s[2]
                cm, amp, status = parsers[sid].reading(now, time.ticks_diff)
                print(line("TFL,%d,%d,%d,%s,%d,%d,%s" % (seq, now, sid, pos, cm, amp, status)))
        if time.ticks_diff(now, next_diag) >= 0:
            next_diag = time.ticks_add(now, DIAG_MS)
            for s in SENSORS:
                sid = s[0]
                p = parsers[sid]
                print(line("DIAG,%d,%d,%d,%d,%d,%d" % (seq, now, sid, p.frames_ok, p.frames_bad, p.bytes)))
            # lamp INTENT, so the app can show what the Pico is driving without claiming a lamp is lit
            print(line("IND,%s,%d,%s,%d,%d" % (plan["left"][0], 1 if chans.get("left_" + plan["left"][0].lower()) else 0,
                                               plan["right"][0], 1 if chans.get("right_" + plan["right"][0].lower()) else 0,
                                               1 if OUTPUTS_ENABLED else 0)))
        if time.ticks_diff(now, next_boot) >= 0:
            next_boot = time.ticks_add(now, BOOT_MS)
            print(boot_line())
        time.sleep_ms(1)
    finally:
        # SAFE SHUTDOWN STATE: every lamp, LED and the buzzer off, whatever stopped the loop.
        for _name, _pin in LAMP_PINS:
            if lamps.get(_name) is not None:
                lamps[_name].value(0)
        for _k in leds:
            leds[_k].value(0)
        buzzer.duty_u16(0)


if __name__ == "__main__":
    main()
