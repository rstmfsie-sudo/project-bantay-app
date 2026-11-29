# PROJECT B.A.N.T.A.Y. - Raspberry Pi Pico W firmware (MicroPython 1.22+)            version 3.0
# Reads THREE Benewake TF-Luna sensors (Left / Right / Rear), streams structured, checksummed readings
# to the PC app over USB serial, drives the two 22 mm indicator lamps and the warning LEDs from its OWN
# measurements, and shows four pages on a 2.4 inch ILI9341 SPI display.
#
# WIRING (pins confirmed from the firmware that was on the Pico on 2026-11-27, backed up in firmware/pico_backup/;
# all three sensors answered on these pins in a live test. THE PINS HAVE NEVER CHANGED.
#
# The LEFT/RIGHT labels have been set twice. A cover test on 2026-11-28 concluded UART0 = RIGHT, and the
# labels were swapped to match. A second cover test on 2026-11-29, run on firmware 3.0 with the display and
# both lamps working, contradicted it: covering the sensor PHYSICALLY ON THE RIGHT moved the L channel - the
# left reading changed, the left lamp lit and the left value on the display changed. The 2026-11-29 test is
# the one these labels follow, because it was observed on three independent outputs at once instead of one.
# UART0 (GP16/17) is the LEFT sensor; UART1 (GP8/9) is the RIGHT sensor:
#   SENSOR 1  TF-Luna LEFT   UART mode   Pico GP16 (UART0 TX) -> TF-Luna RX,  TF-Luna TX -> GP17 (UART0 RX)
#   SENSOR 2  TF-Luna RIGHT  UART mode   Pico GP8  (UART1 TX) -> TF-Luna RX,  TF-Luna TX -> GP9  (UART1 RX)
#   SENSOR 3  TF-Luna REAR   I2C mode    GP4 = SDA, GP5 = SCL (I2C0), address 0x10 (TF-Luna pin 5 grounded = I2C)
#   Each sensor has its own peripheral (UART0, UART1, I2C0), so there is no pin or address conflict.
#   All TF-Luna: 5 V + GND.
#
# OTHER PINS (firmware choice, change freely): LEDs GP18 left, GP19 right, GP20 status (through resistors;
#   12 V lamps need a transistor).
#
# 2.4 inch ILI9341 SPI DISPLAY, 240x320, red 14-pin module. Pins and settings are those PROVEN on the
# bench by firmware/bench/bantay_tft_lamp_test.py, which the researcher ran successfully:
#   SCK GP10 (pin 14)   MOSI/SDI GP11 (pin 15)   RESET GP12 (pin 16)   DC GP13 (pin 17)
#   CS GP14 (pin 19)    LED/backlight GP15 (pin 20, HIGH = on)   VCC 3V3(OUT) pin 36   GND pin 18
#   MISO/SDO is NOT connected. The touch pins (T_CLK, T_CS, T_DIN, T_DO, T_IRQ) are NOT connected, so
#   this firmware offers no touch controls; pages rotate on a timer and the app may select one.
#   SPI1 at 40 MHz, MADCTL (0x36) = 0x08: portrait, BGR, the orientation the researcher confirmed.
#   TWO ORDERING RULES, both load-bearing, both taken from the bench reference:
#     1. SPI(1, ...) is created with NO miso= and BEFORE UART1. SPI1 RX can land on GP8, which is
#        UART1 TX, so creating the display bus after the sensor UART would steal the LEFT TF-Luna.
#     2. rst/dc/cs/bl are constructed AFTER SPI(1, ...), because the SPI1 default RX pin is GP12, which
#        is the display RESET line. Constructing them first lets the SPI constructor claim RESET.
#   GP15 was the buzzer in firmware 2.x. The researcher confirmed on 2026-11-29 that no buzzer is wired,
#   so GP15 now belongs to the display and the buzzer is gone from this firmware. Audible warnings are
#   produced by the PC app, which is where they always came from in practice.
#   A DISPLAY FAULT NEVER STOPS MEASUREMENT: every draw is guarded, and after LCD_FAIL_LIMIT errors the
#   display is given up on and the sensor loop carries on untouched.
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
#   $LCD,<page>,<ok>,<frames>,<errors>,<err_text>*HH               once per second: display state
# WARNINGS ARE COMPUTED HERE: the Pico drives its own LEDs and indicator lamps from its own TF-Luna
# distances (below), so it keeps warning even when the PC is gone.
# COMMANDS FROM THE APP. The firmware DRAINS its USB input every cycle, which is why the app may write at
# all: unread bytes would fill the receive buffer, block the PC write and stop Ctrl-C from reaching the
# REPL (Thonny / mpremote). Anything not listed here is ignored.
#   $TEST,<channel>,<0|1>*HH     channel = left_red | left_yellow | left_green | right_* | all  (fw 2.2+)
#       It only works while OUTPUTS_ENABLED is True, it expires after TEST_HOLD_MS so a lamp is never
#       left on, and it never touches a sensor.
#   $PAGE,<0-3>*HH               select a display page, or -1 for automatic rotation          (fw 3.0+)
#   $ST,<lidar>,<objects>,<risk>,<source>*HH                                                 (fw 3.0+)
#       What only the PC knows: lidar 0 none / 1 scanning / 2 stale, object count, risk word, source
#       word. DISPLAY ONLY. It can never change a lamp, an LED or a measured level; those come from this
#       Pico own TF-Luna readings, so the warning outputs keep working with the PC unplugged.
#   $RAD,<step_deg_x10>,<dm0>,<dm1>,...*HH                                                   (fw 3.0+)
#       One nearest range per angular sector for the radar page, in DECIMETRES, 0 meaning no return.
#       The Pico has no LiDAR of its own, so without a fresh $RAD the radar page says NO HOST DATA and
#       draws nothing. It never invents a scan point.
#
# STATUS: protocol, page-layout and parsing logic are unit-tested on a PC. The display pins and settings
# come from a bench run the researcher performed; THIS COMBINED FIRMWARE HAS NOT YET RUN ON THE PICO,
# because the only unit is the researcher own and the flash is theirs to perform. firmware/pico_backup/
# keeps v2.2 and v2.1.
# Install: close the BANTAY app, open Thonny, File > Save as > Raspberry Pi Pico > main.py, reset the Pico.

FW_VERSION = "3.0"
FRAME_LEN = 9
STALE_MS = 300
PERIOD_MS = 50
DIAG_MS = 1000
BOOT_MS = 10000
# warning levels from a sensor's own distance (cm): DANGER / WARNING / CAUTION. Research values, not certified;
# the same defaults as the app's Settings (prox_danger_m / prox_warning_m / prox_caution_m).
DANGER_CM, WARNING_CM, CAUTION_CM = 50, 100, 200
# ---- 2.4 inch ILI9341 display (pins and settings from firmware/bench/bantay_tft_lamp_test.py) ----
TFT_W, TFT_H = 240, 320
TFT_SPI_HZ = 40000000           # the speed the bench run used successfully; diagnose before lowering it
TFT_MADCTL = 0x08               # portrait, BGR, the confirmed orientation
TFT_SCK, TFT_MOSI, TFT_RST, TFT_DC, TFT_CS, TFT_BL = 10, 11, 12, 13, 14, 15
LCD_PERIOD_MS = 200             # at most 5 redraws a second, and only of the fields that changed
LCD_ROTATE_MS = 6000            # automatic page rotation; there is no touchscreen to change pages with
LCD_FAIL_LIMIT = 5              # consecutive draw errors after which the display is given up on
LCD_PAGES = ("MAIN", "RADAR", "PROXIMITY", "STATUS")
RAD_STALE_MS = 2000             # no $RAD for this long: the radar page says NO HOST DATA
HOST_STALE_MS = 3000            # no $ST for this long: the PC is reported absent, measurement continues
RAD_MAX_SECTORS = 180           # a longer $RAD line is rejected rather than truncated
STDIN_MAX = 640                 # $RAD is the longest line the app may send
RADAR_RINGS_M = (1.0, 2.0, 4.0)
RADAR_MAX_M = 6.0               # the radar page outer edge
SPLASH_MS = 2500                # how long the opening message stays before the first page is drawn
SPLASH_TITLE = "PROJECT BANTAY"
SPLASH_TAGLINE = "Never Ride Blind"
# A TF-Luna frame arrives every ~50 ms and the raw value jitters by a few centimetres. The Pico shows and
# judges the MEDIAN of this many recent valid frames, which removes single bad frames without inventing a
# value: every number in the window is a real measurement. 5 frames is about 250 ms of history.
# The $TFL line still carries the RAW reading, because calibration must be done on raw data.
MEDIAN_N = 5
# Calibration the app pushes down with $CAL, as (raw_cm, reference_cm) pairs. Without it the Pico would show
# and judge RAW centimetres while the app showed corrected ones, and the two would disagree the moment a
# calibration existed. Empty means no correction, which is the honest default: there is nothing to apply
# until the researcher has measured against a reference.
CAL_MAX_POINTS = 6

# id, name, position, interface, pins  (positions: L left, R right, B rear/back)
# The id is bound to the peripheral, not to the side: id 1 is always UART0, id 2 always UART1, id 3 always I2C0.
# Only the SIDE LABELS moved on 2026-11-29; no pin changed. They must match backend/rangefinders.py exactly,
# and a test asserts it. See the WIRING note above for the cover test these follow.
SENSORS = (
    (1, "TF-Luna Left", "L", "UART0", "GP17"),
    (2, "TF-Luna Right", "R", "UART1", "GP9"),
    (3, "TF-Luna Rear", "B", "I2C0", "GP4/GP5"),
)
POS_ID = {p: i for i, _n, p, _if, _pins in SENSORS}      # {"L": 1, "R": 2, "B": 3}

# ---- 22 mm indicator lamps ----
# Enabled on 2026-11-28: the researcher drove all six channels directly from these GPIO pins in Thonny and
# every one lit, individually and both lamps together. The lamp CURRENT was still not measured, so the
# 12 mA-per-pin recommendation in the RP2040 datasheet remains unchecked; see docs/HARDWARE.md.
OUTPUTS_ENABLED = True
LAMP_PINS = (("left_red", 0), ("left_yellow", 1), ("left_green", 2),
             ("right_red", 3), ("right_yellow", 6), ("right_green", 7))
IND_BLINK_MS = {1: 500, 2: 0, 3: 100}       # yellow blinks, red steady, critical red rapid (0 = steady)
IND_REAR_MODE = "off"                       # both | alternate | off ("off" = off at every level)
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

    STRICT SIDE CORRESPONDENCE: the left lamp follows the LEFT TF-Luna (UART1, GP8/9) and the right lamp
    follows the RIGHT TF-Luna (UART0, GP16/17). Within a side the higher level wins, and a lamp with no
    valid data is OFF, never GREEN, because "safe" would be a claim its data does not support.

    THE REAR SENSOR IS OFF THE SIDE LAMPS by default, and "off" means off at every level including
    CRITICAL. Until 1.3.0 a rear CRITICAL was forced onto both lamps; on the bench that lit the LEFT lamp
    red from a rear wall 0.45 m away while the left side was genuinely clear, which read as the two sides
    being wired the wrong way round. The rear still reaches the display pages and the GP20 status LED,
    which uses the overall level.
    """
    mode = rear_mode if valid_b else "off"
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


# ------------------------------------------------------------------ display logic (unit-tested on a PC)
# Everything here is pure: it takes numbers and returns text, colours or coordinates. The SPI writes live in
# main(). That is what lets the four pages be tested on a PC without a display attached.

def rgb565(r, g, b):
    """16-bit colour, the format MADCTL 0x08 expects (BGR order is handled by the panel, not here)."""
    return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)


C_BLACK = 0x0000
C_WHITE = 0xFFFF
C_GREY = rgb565(120, 125, 135)
C_RED = rgb565(255, 40, 30)
C_YELLOW = rgb565(255, 210, 0)
C_GREEN = rgb565(0, 200, 70)
C_BLUE = rgb565(70, 150, 255)
# Level 0..3 as this firmware measures them in level_for(): safe, caution, warning, danger. These are the
# PICO own thresholds (DANGER_CM / WARNING_CM / CAUTION_CM), not the app four alert levels, and the STATUS
# page says so. The colours match backend/indicators.py LEVEL_COLOR so a lamp and the screen cannot disagree.
LEVEL_COLOR_565 = (C_GREEN, C_YELLOW, C_RED, C_RED)
LEVEL_WORD = ("SAFE", "CAUTION", "WARNING", "DANGER")
LEVEL_SHORT = ("SAFE", "CAUT", "WARN", "DANG")
SIDE_NAME = {"L": "LEFT", "R": "RIGHT", "B": "REAR"}
# Why a sensor is not giving a distance, short enough to fit beside the reading at scale 2.
STATUS_SHORT = {"OK": "", "WEAK": "WEAK SIGNAL", "STALE": "STALE", "NODATA": "NO DATA",
                "BADFRAMES": "BAD FRAMES"}


def dist_text(cm, status, unit=False):
    """A distance is printed only when the sensor actually reported one. Never a stale or weak value.

    Two decimals is what the sensor reports (it sends whole centimetres). It is NOT the accuracy: Benewake
    give the TF-Luna as plus or minus 6 cm from 0.2 to 3 m, so the last digit is resolution, not precision.
    """
    if status != "OK" or cm is None or cm < 0:
        return "--.-- m" if unit else "--.--"
    return ("%.2f m" if unit else "%.2f") % (cm / 100.0)


def age_text(age_ms):
    """How old something is, or ABSENT when it never arrived. No age is ever shown as zero by default."""
    if age_ms is None:
        return "ABSENT"
    if age_ms < 1000:
        return "%dms" % age_ms
    return "%.1fs" % (age_ms / 1000.0)


def cal_correct(cm, points):
    """Apply a piecewise-linear calibration to one distance in cm. Same rule as backend/calibration.correct.

    `points` is a sorted list of (raw_cm, reference_cm). Between two points the correction is interpolated;
    outside the calibrated span the nearest point's offset is held, because extrapolating a correction the
    researcher never measured would be inventing accuracy. No points means the value is returned unchanged.
    """
    if cm is None or cm < 0 or not points:
        return cm
    if len(points) == 1:
        return cm + (points[0][1] - points[0][0])
    if cm <= points[0][0]:
        return cm + (points[0][1] - points[0][0])
    if cm >= points[-1][0]:
        return cm + (points[-1][1] - points[-1][0])
    for i in range(len(points) - 1):
        r0, f0 = points[i]
        r1, f1 = points[i + 1]
        if r0 <= cm <= r1:
            if r1 == r0:
                return f0
            return int(round(f0 + (cm - r0) * (f1 - f0) / float(r1 - r0)))
    return cm


class MedianRing:
    """Median of the last N valid readings of one sensor, for the display and the lamp levels.

    A median is not a smoothed or predicted value: it is one of the samples, so the number on screen was
    actually measured. It is the standard answer to a single corrupt frame, and it is why the figure on the
    display stops flickering by several centimetres between refreshes.
    """

    def __init__(self, n=MEDIAN_N):
        self.n = n
        self.vals = []

    def push(self, cm):
        """Add one valid reading. A reading that is not valid clears nothing: see `drop`."""
        self.vals.append(cm)
        if len(self.vals) > self.n:
            self.vals.pop(0)

    def drop(self):
        """The sensor stopped reporting: forget the window rather than keep showing an old distance."""
        self.vals = []

    def value(self):
        """The median, or None while nothing valid has arrived."""
        if not self.vals:
            return None
        v = sorted(self.vals)
        return v[len(v) // 2]


def short_count(n):
    """A frame counter that still fits the panel after hours of running.

    frames_ok grows at about 20 a second per sensor, so it reaches seven digits in under a day. Printing it
    in full pushed the row off a 240 px screen, which is worse than rounding it.
    """
    n = int(n)
    if n < 10000:
        return "%d" % n
    if n < 1000000:
        return "%dk" % (n // 1000)
    return "%.1fM" % (n / 1000000.0)


def page_select(forced_page, auto_index, overall_level):
    """Which page to show. A page the app asked for wins; otherwise a WARNING or worse pins PROXIMITY.

    There is no touchscreen, so pages rotate on a timer. Rotating away from a live warning would be the one
    moment the screen is useless, which is why a level of 2 or more holds the numbers on screen.
    """
    n = len(LCD_PAGES)
    if forced_page is not None and 0 <= forced_page < n:
        return forced_page
    if overall_level >= 2:
        return LCD_PAGES.index("PROXIMITY")
    return auto_index % n


def host_fields(host, host_age_ms):
    """The three things only the PC can tell us, or honest placeholders when it is not talking to us."""
    live = host is not None and host_age_ms is not None and host_age_ms <= HOST_STALE_MS
    if not live:
        return ("HOST: ABSENT", C_GREY), ("LIDAR: ?", C_GREY), ("OBJECTS: ?", C_GREY)
    lidar = ("NONE", "SCAN", "STALE")[min(max(host.get("lidar", 0), 0), 2)]
    lidar_col = (C_GREY, C_GREEN, C_YELLOW)[min(max(host.get("lidar", 0), 0), 2)]
    return (("HOST: LIVE", C_GREEN), ("LIDAR: " + lidar, lidar_col),
            ("OBJECTS: %d" % host.get("objects", 0), C_WHITE))


def page_fields(page, st):
    """Fields for one page as (key, x, y, scale, text, colour).

    The renderer draws a field only when its text or colour changed since the last time, which is what keeps
    a 240x320 panel readable at 5 Hz without ever blocking the sensor loop. `key` identifies the slot.
    """
    name = LCD_PAGES[page % len(LCD_PAGES)]
    host, lidar, objects = host_fields(st.get("host"), st.get("host_age_ms"))
    lv = st.get("levels", {})
    rd = st.get("readings", {})
    overall = st.get("overall", 0)
    out = [("title", 8, 6, 2, "BANTAY " + st.get("fw", FW_VERSION), C_WHITE),
           ("page", 8, 28, 2, name, C_BLUE)]
    if name == "MAIN":
        out.append(("state", 8, 58, 3, LEVEL_WORD[min(max(overall, 0), 3)], LEVEL_COLOR_565[min(max(overall, 0), 3)]))
        out.append(("host", 8, 96, 2, host[0], host[1]))
        out.append(("lidar", 8, 118, 2, lidar[0], lidar[1]))
        out.append(("objects", 8, 140, 2, objects[0], objects[1]))
        y = 176
        for pos in ("L", "R", "B"):
            cm, _amp, status = rd.get(pos, (-1, -1, "NODATA"))
            level = min(max(lv.get(pos, 0), 0), 3)
            col = LEVEL_COLOR_565[level] if status == "OK" else C_GREY
            out.append(("m_" + pos, 8, y, 2, "%s %s" % (pos, dist_text(cm, status, unit=True)), col))
            out.append(("w_" + pos, 136, y, 2, LEVEL_SHORT[level] if status == "OK" else "----", col))
            y += 26
    elif name == "RADAR":
        fresh = st.get("radar") is not None and (st.get("radar_age_ms") or 0) <= RAD_STALE_MS
        step = st["radar"][0] if st.get("radar") else None
        out.append(("note", 8, 288, 2, ("%.0f deg sectors" % step) if (fresh and step) else "NO HOST DATA",
                    C_GREY if fresh else C_YELLOW))
        # The Pico has no LiDAR. Without a fresh $RAD nothing is drawn, and the page says why.
        out.append(("src", 8, 308, 1, "sent by the app" if fresh else "the Pico has no LiDAR of its own",
                    C_GREY))
    elif name == "PROXIMITY":
        y = 58
        for pos in ("L", "R", "B"):
            cm, _amp, status = rd.get(pos, (-1, -1, "NODATA"))
            level = min(max(lv.get(pos, 0), 0), 3)
            col = LEVEL_COLOR_565[level] if status == "OK" else C_GREY
            out.append(("n_" + pos, 8, y, 2, SIDE_NAME[pos], C_WHITE))
            out.append(("d_" + pos, 8, y + 22, 3, dist_text(cm, status, unit=True), col))
            out.append(("s_" + pos, 8, y + 52, 2,
                        LEVEL_WORD[level] if status == "OK" else STATUS_SHORT.get(status, status), col))
            y += 84
    else:                                   # STATUS
        fr = st.get("frames", {})
        out.append(("up", 8, 58, 2, "UP %ds" % int((st.get("uptime_ms") or 0) / 1000), C_WHITE))
        out.append(("lamps", 8, 80, 2, "LAMPS " + ("ON" if st.get("lamp_enabled") else "OFF"),
                    C_GREEN if st.get("lamp_enabled") else C_GREY))
        out.append(("host2", 8, 102, 2, host[0], host[1]))
        out.append(("hage", 8, 124, 2, "AGE " + age_text(st.get("host_age_ms")), C_GREY))
        out.append(("rage", 8, 146, 2, "RADAR " + age_text(st.get("radar_age_ms")), C_GREY))
        out.append(("lcd", 8, 168, 2, "LCD %d/%de" % (st.get("lcd_frames", 0), st.get("lcd_errors", 0)), C_GREY))
        out.append(("mem", 8, 190, 2, "MEM %s" % (("%dk" % (st["mem_free"] // 1024)) if st.get("mem_free") else "?"), C_GREY))
        out.append(("fhdr", 8, 218, 2, "FRAMES OK/BAD", C_WHITE))
        y = 240
        for pos in ("L", "R", "B"):
            ok, bad = fr.get(pos, (0, 0))
            out.append(("f_" + pos, 8, y, 2, "%s %s/%s" % (pos, short_count(ok), short_count(bad)),
                        C_GREY if bad == 0 else C_YELLOW))
            y += 22
        # These are the PICO's own thresholds, not the app's four alert levels. Saying so on the screen
        # stops the two vocabularies being read as one.
        out.append(("thr", 8, 292, 1, "Pico thresholds %d/%d/%d cm"
                    % (DANGER_CM, WARNING_CM, CAUTION_CM), C_GREY))
        out.append(("thr2", 8, 304, 1, "its own, not the app levels", C_GREY))
    return out


def splash_lines():
    """The opening message, as (text, y, scale) rows centred on a 240 px panel.

    Centring is computed from the text length rather than hard-coded, so changing the wording cannot push
    it off the edge; a test checks every row still fits.
    """
    # At scale 2 the 8x8 font fits 15 characters across 240 px. SPLASH_TAGLINE is 16, so it takes scale 1;
    # shorten it to 15 characters or fewer if it should be large.
    rows = []
    for text, y, scale in ((SPLASH_TITLE, 118, 2), (SPLASH_TAGLINE, 150, 1), ("v" + FW_VERSION, 190, 1)):
        x = max(0, (TFT_W - len(text) * 8 * scale) // 2)
        rows.append((text, x, y, scale))
    return rows


def radar_points(step_deg, dms, cx, cy, px_per_m, max_m=RADAR_MAX_M):
    """Screen coordinates for one $RAD frame. Forward points UP, vehicle left is screen left.

    Bearings follow the project convention: forward 0, left +90, right -90, rear 180, measured
    counter-clockwise. A sector with 0 decimetres means NO RETURN and is dropped, never drawn at the origin
    and never filled in from a neighbour.
    """
    import math
    out = []
    for i, dm in enumerate(dms):
        if dm <= 0:
            continue
        r = dm / 10.0
        if r > max_m:
            continue
        a = math.radians(i * step_deg)
        xv, yv = r * math.cos(a), r * math.sin(a)
        out.append((int(round(cx - yv * px_per_m)), int(round(cy - xv * px_per_m))))
    return out


def parse_command(body):
    """Decode one command body from the app. Returns a tuple or None; None means ignore it.

    ("test", channel, on) | ("page", n) | ("state", dict) | ("radar", step_deg, [dm, ...])
    Nothing here can change a measured level: "state" and "radar" are display data only.
    """
    f = body.split(",")
    k = f[0] if f else ""
    if k == "TEST":
        c = parse_test_command(body)
        return ("test", c[0], c[1]) if c else None
    if k == "PAGE" and len(f) == 2:
        try:
            n = int(f[1])
        except ValueError:
            return None
        return ("page", n) if (n == -1 or 0 <= n < len(LCD_PAGES)) else None
    if k == "ST" and len(f) == 5:
        try:
            lidar, objects = int(f[1]), int(f[2])
        except ValueError:
            return None
        if lidar not in (0, 1, 2) or objects < 0:
            return None
        return ("state", {"lidar": lidar, "objects": objects, "risk": f[3][:10], "source": f[4][:10]})
    if k == "CAL" and len(f) >= 2:
        # $CAL,<id>                       clear this sensor's correction
        # $CAL,<id>,<raw>,<ref>,...       up to CAL_MAX_POINTS pairs, in whole centimetres
        try:
            sid = int(f[1])
            nums = [int(x) for x in f[2:]]
        except ValueError:
            return None
        if sid not in POS_ID.values() or len(nums) % 2 or len(nums) > 2 * CAL_MAX_POINTS:
            return None
        pts = sorted(zip(nums[0::2], nums[1::2]))
        for raw, ref in pts:
            if raw < 0 or ref < 0:
                return None
        return ("cal", sid, pts)
    if k == "RAD" and len(f) >= 3:
        try:
            step10 = int(f[1])
            dms = [int(x) for x in f[2:]]
        except ValueError:
            return None
        if step10 <= 0 or len(dms) > RAD_MAX_SECTORS:
            return None
        for d in dms:
            if d < 0:
                return None
        return ("radar", step10 / 10.0, dms)
    return None


# ------------------------------------------------------------------ hardware (only runs on the Pico)
def main():
    import gc
    import sys
    import time
    from machine import I2C, Pin, SPI, UART

    class Tft:
        """ILI9341 on SPI1, exactly as firmware/bench/bantay_tft_lamp_test.py proved it on this hardware.

        Every public method is guarded by the caller, and `ok` goes False after LCD_FAIL_LIMIT consecutive
        errors so that a dead display can never stall the sensor loop.
        """

        def __init__(self):
            # ORDER MATTERS. SPI1 first, with no miso=, then the control pins: SPI1 default RX is GP12,
            # which is this display RESET line, so constructing rst first lets SPI steal it back.
            self.spi = SPI(1, baudrate=TFT_SPI_HZ, polarity=0, phase=0,
                           sck=Pin(TFT_SCK), mosi=Pin(TFT_MOSI))
            self.rst = Pin(TFT_RST, Pin.OUT, value=1)
            self.dc = Pin(TFT_DC, Pin.OUT, value=0)
            self.cs = Pin(TFT_CS, Pin.OUT, value=1)
            self.bl = Pin(TFT_BL, Pin.OUT, value=0)
            self.ok = True
            self.errors = 0
            self.frames = 0
            self.last_error = ""
            self._fails = 0

        # -------------------------------------------------- primitives (from the bench reference)
        def cmd(self, c, data=None):
            self.cs(0)
            self.dc(0)
            self.spi.write(bytes([c]))
            if data:
                self.dc(1)
                self.spi.write(bytes(data))
            self.cs(1)

        def window(self, x0, y0, x1, y1):
            self.cmd(0x2A, [x0 >> 8, x0 & 0xFF, x1 >> 8, x1 & 0xFF])
            self.cmd(0x2B, [y0 >> 8, y0 & 0xFF, y1 >> 8, y1 & 0xFF])
            self.cmd(0x2C)

        def fill(self, x, y, w, h, c):
            if w <= 0 or h <= 0:
                return
            self.window(x, y, x + w - 1, y + h - 1)
            chunk = bytes([c >> 8, c & 0xFF]) * 256
            n = w * h
            self.cs(0)
            self.dc(1)
            while n >= 256:
                self.spi.write(chunk)
                n -= 256
            if n:
                self.spi.write(chunk[: n * 2])
            self.cs(1)

        def text(self, st, x, y, fg, bg=C_BLACK, scale=2):
            """Built-in 8x8 font, scaled up. Bytes are swapped for the ILI9341 (big-endian)."""
            import framebuf
            w = len(st) * 8
            if w == 0:
                return
            buf = bytearray(w * 8 * 2)
            fb = framebuf.FrameBuffer(buf, w, 8, framebuf.RGB565)
            sw = lambda c: ((c & 0xFF) << 8) | (c >> 8)
            fb.fill(sw(bg))
            fb.text(st, 0, 0, sw(fg))
            out = bytearray()
            for row in range(8):
                ln = bytearray()
                for col in range(w):
                    k = (row * w + col) * 2
                    ln += bytes(buf[k:k + 2]) * scale
                for _ in range(scale):
                    out += ln
            self.window(x, y, x + w * scale - 1, y + 8 * scale - 1)
            self.cs(0)
            self.dc(1)
            self.spi.write(out)
            self.cs(1)

        def init(self):
            self.rst(0)
            time.sleep_ms(50)
            self.rst(1)
            time.sleep_ms(150)
            self.cmd(0x01)                  # software reset
            time.sleep_ms(150)
            self.cmd(0x11)                  # sleep out
            time.sleep_ms(120)
            self.cmd(0x3A, [0x55])          # 16-bit colour
            self.cmd(0x36, [TFT_MADCTL])    # portrait, BGR
            self.cmd(0x29)                  # display on
            time.sleep_ms(20)
            self.fill(0, 0, TFT_W, TFT_H, C_BLACK)
            self.bl(1)                      # backlight last, so nothing half-drawn is ever shown

        def guard(self, fn, *a):
            """Run one drawing call. An error is counted and reported, never raised into the sensor loop."""
            if not self.ok:
                return False
            try:
                fn(*a)
                self._fails = 0
                return True
            except Exception as e:
                self.errors += 1
                self._fails += 1
                self.last_error = str(e).replace(",", ";")[:40]
                if self._fails >= LCD_FAIL_LIMIT:
                    self.ok = False
                    try:
                        self.bl(0)
                    except Exception:
                        pass
                return False

        def off(self):
            try:
                self.bl(0)
                self.cmd(0x28)              # display off
            except Exception:
                pass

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
    # THE DISPLAY IS BUILT FIRST, on purpose. SPI1 RX can land on GP8, which is UART1 TX for the LEFT
    # TF-Luna, so creating this bus after the sensor UART would take the left sensor away. A display that
    # cannot be built is reported and then ignored: the sensors matter more than the screen.
    tft = None
    try:
        tft = Tft()
        tft.init()
        for stext, sx, sy, sscale in splash_lines():
            tft.text(stext, sx, sy, C_WHITE if sscale > 1 else C_GREY, C_BLACK, sscale)
    except Exception as e:
        print(line("ERR,tft,0,%s" % str(e).replace(",", ";")))
        tft = None
    sources = {}
    for sid, iface, make in ((1, "UART0", lambda: HwUart(0, 16, 17)),
                             (2, "UART1", lambda: HwUart(1, 8, 9)),
                             (3, "I2C0", lambda: TFLunaI2C(4, 5))):
        try:
            sources[sid] = make()
        except Exception as e:           # one bad interface must not stop the other sensors
            print(line("ERR,init,%d,%s" % (sid, str(e).replace(",", ";"))))
    parsers = {s[0]: TFLunaParser() for s in SENSORS}
    # Median of the last MEDIAN_N valid frames per sensor. The Pico shows and judges this; the $TFL line
    # still carries the RAW reading, because a calibration must be built from raw data.
    rings = {s[0]: MedianRing() for s in SENSORS}
    cal = {s[0]: [] for s in SENSORS}      # (raw_cm, reference_cm) pairs the app pushed with $CAL

    leds = {"L": Pin(18, Pin.OUT), "R": Pin(19, Pin.OUT), "S": Pin(20, Pin.OUT)}
    # There is no buzzer any more. GP15 was a PWM piezo pin in firmware 2.x; the researcher confirmed on
    # 2026-11-29 that nothing is soldered to it, and the display backlight needs it. Audible warnings come
    # from the PC app.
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
    shown = {1: -1, 2: -1, 3: -1}      # the median distance the lamps and the display use
    med_status = {1: "NODATA", 2: "NODATA", 3: "NODATA"}
    seq = 0
    t0 = time.ticks_ms()
    next_out, next_diag, next_boot, next_i2c = t0, t0, time.ticks_add(t0, BOOT_MS), t0
    # display state. `drawn` is the dirty-region cache: a field is only redrawn when its text or colour
    # changed, so a full repaint happens on a page change and never on a routine refresh.
    # The opening message stays up for SPLASH_MS. Nothing blocks: the first page paint is simply deferred,
    # so the sensors, the lamps and the serial stream all run normally underneath it.
    next_lcd = time.ticks_add(t0, SPLASH_MS)
    next_rotate = time.ticks_add(t0, SPLASH_MS + LCD_ROTATE_MS)
    page, auto_index, forced_page = 0, 0, None
    drawn, widest, static_page, last_pts = {}, {}, None, []
    host, host_ms, radar, radar_ms = None, None, None, None

    def radar_static():
        """Rings, cross-hairs and the forward marker: drawn once when the radar page is entered."""
        import math
        cx, cy = TFT_W // 2, 150
        px = (TFT_W // 2 - 10) / RADAR_MAX_M
        tft.fill(0, 48, TFT_W, 220, C_BLACK)
        for m in RADAR_RINGS_M:
            r = m * px
            for k in range(48):
                a = math.radians(k * 360.0 / 48)
                tft.fill(int(cx + r * math.cos(a)), int(cy + r * math.sin(a)), 2, 2, C_GREY)
            tft.text("%dm" % int(m), int(cx + 3), int(cy - r - 8), C_GREY, C_BLACK, 1)
        tft.fill(cx - 1, cy - int(RADAR_MAX_M * px), 2, int(2 * RADAR_MAX_M * px), C_GREY)
        tft.fill(cx - int(RADAR_MAX_M * px), cy - 1, int(2 * RADAR_MAX_M * px), 2, C_GREY)
        tft.text("FWD", cx - 12, cy - int(RADAR_MAX_M * px) - 10, C_BLUE, C_BLACK, 1)
        tft.text("L", 2, cy - 4, C_BLUE, C_BLACK, 1)
        tft.text("R", TFT_W - 10, cy - 4, C_BLUE, C_BLACK, 1)
        tft.text("REAR", cx - 14, cy + int(RADAR_MAX_M * px) + 4, C_BLUE, C_BLACK, 1)
        tft.fill(cx - 3, cy - 3, 6, 6, C_WHITE)

    def radar_draw(pts):
        """Erase the previous points, draw the new ones. Only a few dozen 3x3 blocks, never a full repaint."""
        for x, y in last_pts:
            tft.fill(x - 1, y - 1, 3, 3, C_BLACK)
        for x, y in pts:
            tft.fill(x - 1, y - 1, 3, 3, C_RED)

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
            sid_ = s_[0]
            cm, _amp, st = parsers[sid_].reading(now, time.ticks_diff)
            if st == "OK" and cm >= 0:
                rings[sid_].push(cm)
            elif st in ("STALE", "NODATA", "BADFRAMES"):
                # Nothing recent at all: forget the window rather than keep judging an old distance.
                rings[sid_].drop()
            # A single WEAK frame is simply not pushed. Clearing the window on one weak frame would defeat
            # the whole point of a median, which is to survive exactly that.
            med = rings[sid_].value()
            # median of real frames first, then the researcher's measured correction
            shown[sid_] = cal_correct(med, cal[sid_]) if med is not None else -1
            # While the median holds real recent frames, this side HAS a measurement, whatever the newest
            # single frame did. The ring is emptied above as soon as that stops being true.
            med_status[sid_] = "OK" if med is not None else st
            levels[sid_] = level_for(shown[sid_], med_status[sid_])
            valid[sid_] = med is not None
        overall = max(levels.values())
        leds["L"].value(led_on(levels[POS_ID["L"]], now))     # by side, not by peripheral id
        leds["R"].value(led_on(levels[POS_ID["R"]], now))
        leds["S"].value(led_on(overall, now))         # status LED also covers the rear sensor

        # ---- app input: drained every cycle so it can never fill the USB receive buffer ----
        if stdin_poll is not None:
            while stdin_poll.poll(0):
                ch = sys.stdin.read(1)
                if not ch:
                    break
                if ch == "\n" or ch == "\r":
                    body = checksum_body(stdin_buf)
                    stdin_buf = ""
                    cmd = parse_command(body) if body else None
                    if cmd:
                        if cmd[0] == "test":
                            test_chan, test_on = cmd[1], cmd[2]
                            test_until = time.ticks_add(now, TEST_HOLD_MS)
                        elif cmd[0] == "page":
                            forced_page = None if cmd[1] < 0 else cmd[1]
                        elif cmd[0] == "state":
                            # DISPLAY ONLY. Nothing below ever reads `host` to decide a lamp, an LED or a
                            # level: those come from this Pico own TF-Luna readings.
                            host, host_ms = cmd[1], now
                        elif cmd[0] == "radar":
                            radar, radar_ms = (cmd[1], cmd[2]), now
                        elif cmd[0] == "cal":
                            # the app owns the calibration; the Pico only applies what it is given, so the
                            # screen and the lamps agree with the app instead of showing raw centimetres
                            cal[cmd[1]] = cmd[2]
                            rings[cmd[1]].drop()
                elif len(stdin_buf) < STDIN_MAX:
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

        # ---- display ----------------------------------------------------------------------------
        # Bounded work: at most one refresh every LCD_PERIOD_MS, and within that only the fields whose text
        # or colour changed. A page change repaints; a routine refresh touches a few short strings. The
        # sensor UARTs have a 512-byte receive buffer, about 560 ms of frames at 20 Hz, so a refresh cannot
        # cost a reading. Every call goes through tft.guard, which counts an error instead of raising.
        if tft is not None and tft.ok and time.ticks_diff(now, next_lcd) >= 0:
            next_lcd = time.ticks_add(now, LCD_PERIOD_MS)
            if forced_page is None and time.ticks_diff(now, next_rotate) >= 0:
                next_rotate = time.ticks_add(now, LCD_ROTATE_MS)
                auto_index += 1                      # there is no touchscreen: pages rotate on a timer
            page = page_select(forced_page, auto_index, overall)
            rd, fr = {}, {}
            for s_ in SENSORS:
                prs = parsers[s_[0]]
                _cm, amp_, _st_ = prs.reading(now, time.ticks_diff)
                # show the same median the lamps are judging, so the screen and the lamp can never disagree
                rd[s_[2]] = (shown[s_[0]], amp_, med_status[s_[0]])
                fr[s_[2]] = (prs.frames_ok, prs.frames_bad)
            lcd_state = {
                "fw": FW_VERSION, "readings": rd, "frames": fr, "overall": overall,
                "levels": {q: levels[POS_ID[q]] for q in ("L", "R", "B")},
                "host": host, "radar": radar,
                "host_age_ms": None if host_ms is None else time.ticks_diff(now, host_ms),
                "radar_age_ms": None if radar_ms is None else time.ticks_diff(now, radar_ms),
                "uptime_ms": time.ticks_diff(now, t0), "lamp_enabled": OUTPUTS_ENABLED,
                "lcd_frames": tft.frames, "lcd_errors": tft.errors, "mem_free": gc.mem_free(),
            }
            if page != static_page:
                tft.guard(tft.fill, 0, 0, TFT_W, TFT_H, C_BLACK)
                drawn, widest, last_pts = {}, {}, []
                if LCD_PAGES[page] == "RADAR":
                    tft.guard(radar_static)
                static_page = page
            for key, fx, fy, fscale, txt, col in page_fields(page, lcd_state):
                w = widest.get(key, 0)
                if len(txt) > w:
                    widest[key] = w = len(txt)
                padded = txt + " " * (w - len(txt))   # trailing spaces erase a value that got shorter
                if drawn.get(key) != (padded, col):
                    if tft.guard(tft.text, padded, fx, fy, col, C_BLACK, fscale):
                        drawn[key] = (padded, col)
            if LCD_PAGES[page] == "RADAR":
                rfresh = (radar is not None and radar_ms is not None
                          and time.ticks_diff(now, radar_ms) <= RAD_STALE_MS)
                pts = radar_points(radar[0], radar[1], TFT_W // 2, 150,
                                   (TFT_W // 2 - 10) / RADAR_MAX_M) if rfresh else []
                if tft.guard(radar_draw, pts):
                    last_pts = pts
            tft.frames += 1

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
            # display state, so the app can show whether the panel is actually being drawn
            print(line("CAL,%s" % "|".join(
                "%d:%d" % (s[0], len(cal[s[0]])) for s in SENSORS)))
            print(line("LCD,%s,%d,%d,%d,%s" % (
                LCD_PAGES[page] if tft is not None else "NONE",
                1 if (tft is not None and tft.ok) else 0,
                tft.frames if tft is not None else 0,
                tft.errors if tft is not None else 0,
                (tft.last_error if tft is not None else "no display") or "-")))
        if time.ticks_diff(now, next_boot) >= 0:
            next_boot = time.ticks_add(now, BOOT_MS)
            print(boot_line())
        time.sleep_ms(1)
    finally:
        # SAFE SHUTDOWN STATE: every lamp and LED off and the backlight down, whatever stopped the loop.
        for _name, _pin in LAMP_PINS:
            if lamps.get(_name) is not None:
                lamps[_name].value(0)
        for _k in leds:
            leds[_k].value(0)
        if tft is not None:
            tft.off()


if __name__ == "__main__":
    main()
