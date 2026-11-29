"""Directional warning lamps: what the two 22 mm metal indicators SHOULD show, as pure logic.

HARDWARE STATUS. Nothing in this module proves that a lamp works. The outputs are soldered to the Pico and
have not been electrically verified or lit, so every channel starts at TEST_PENDING and the Pico firmware
ships with its lamp outputs DISABLED (`OUTPUTS_ENABLED = False` in firmware/pico_rangefinders/main.py).
A 22 mm indicator's current draw and internal circuit must be measured before an output is enabled: the
RP2040 datasheet recommends no more than about 12 mA per GPIO pin, and a lamp above that needs a transistor
or MOSFET, not a direct connection. This module computes intent only; it never claims a lamp is lit.

WIRING AS REPORTED BY THE RESEARCHER (soldered, not yet tested):
    LEFT lamp   RED GP0 (pin 1)   YELLOW GP1 (pin 2)   GREEN GP2 (pin 4)   GND pin 3
    RIGHT lamp  RED GP3 (pin 5)   YELLOW GP6 (pin 9)    GREEN GP7 (pin 10)  GND pin 8
None of these pins collides with a sensor interface (UART0 GP16/17, UART1 GP8/9, I2C0 GP4/5) or with the
provisional TFT map (GP10-GP15).

BEHAVIOUR
    GREEN   that side is clear AND its data is valid and fresh
    YELLOW  WARNING on that side
    RED     DANGER on that side
    RED, rapid blink   CRITICAL on that side
    OFF     no valid, fresh data for that side - never GREEN, because "safe" would be a claim the data
            does not support
The rear sensor has no lamp of its own, so a rear warning is shown on BOTH lamps in a configurable pattern.
A rear CRITICAL is always the rapid red pattern on both lamps, and no lower-priority event can overwrite it.
Exactly one colour per lamp is ever driven: `channels()` is the only way to reach the pins.
"""
from __future__ import annotations

OFF, GREEN, YELLOW, RED = "OFF", "GREEN", "YELLOW", "RED"
COLORS = (OFF, GREEN, YELLOW, RED)
LAMPS = ("left", "right")
CHANNELS = ("left_green", "left_yellow", "left_red", "right_green", "right_yellow", "right_red")

# channel -> (GPIO, physical pin). Must match the firmware's LAMP_PINS exactly.
PINS = {"left_red": ("GP0", 1), "left_yellow": ("GP1", 2), "left_green": ("GP2", 4),
        "right_red": ("GP3", 5), "right_yellow": ("GP6", 9), "right_green": ("GP7", 10)}
GROUNDS = {"left": "GND (pin 3)", "right": "GND (pin 8)"}

# How far an individual output has got. Nothing may be reported TESTED until a lamp has actually been lit.
WIRED, SOLDERED, TEST_PENDING, TESTED, FAULT, UNAVAILABLE = (
    "WIRED", "SOLDERED", "TEST_PENDING", "TESTED", "FAULT", "UNAVAILABLE")
OUTPUT_STATES = (WIRED, SOLDERED, TEST_PENDING, TESTED, FAULT, UNAVAILABLE)

# rear-warning patterns across the two lamps
# "off" means off at every level, CRITICAL included: see plan() for why that changed in 1.3.0.
REAR_MODES = ("both", "alternate", "off")
LEVEL_COLOR = {0: GREEN, 1: YELLOW, 2: RED, 3: RED}


def blink(level, now_ms, cfg, phase=0) -> bool:
    """Non-blocking blink: a pure function of the clock, so it never delays acquisition.

    Period 0 means steady on. `phase` shifts the pattern half a period, for the alternating rear pattern.
    """
    period = {1: cfg["ind_blink_warning_ms"], 2: cfg["ind_blink_danger_ms"],
              3: cfg["ind_blink_critical_ms"]}.get(level, 0)
    if level <= 0:
        return True                                   # GREEN is steady
    if period <= 0:
        return True
    return ((now_ms // period) + phase) % 2 == 0


def lamp_state(level: int, valid: bool, now_ms: int, cfg: dict, phase: int = 0, source: str = "side") -> dict:
    """One lamp's colour and on/off at this instant."""
    if not valid and level <= 0:
        return {"color": OFF, "on": False, "level": 0, "blink": False, "source": "no valid data"}
    level = max(0, min(3, int(level)))
    color = LEVEL_COLOR[level]
    on = blink(level, now_ms, cfg, phase)
    return {"color": color, "on": bool(on), "level": level,
            "blink": level > 0 and (
                {1: cfg["ind_blink_warning_ms"], 2: cfg["ind_blink_danger_ms"],
                 3: cfg["ind_blink_critical_ms"]}[level] > 0),
            "source": source}


def plan(sides: dict, now_ms: int, cfg: dict) -> dict:
    """Both lamps from the per-side alert levels. `sides` is alerting's {side: {level, valid, ...}}.

    STRICT SIDE CORRESPONDENCE. The left lamp follows the LEFT sensor and the right lamp follows the RIGHT
    sensor. Within a side, priority is absolute: the higher level wins, and nothing here can turn a measured
    DANGER or CRITICAL into a calmer colour.

    THE REAR SENSOR DOES NOT DRIVE THE SIDE LAMPS by default (`ind_rear_mode` = "off", and "off" means off
    at every level, including CRITICAL). Through 1.2 a rear CRITICAL was forced onto both lamps so that it
    could never be hidden. On the bench on 2026-11-29 that turned out to be actively misleading: the rear
    sensor sat 0.45 m from a wall, which lit the LEFT lamp red while the display correctly showed the left
    side clear at 2.80 m, and since the right sensor was the genuinely close one the pair read as though the
    sides were wired the wrong way round. The researcher asked for the rear to be taken off the lamps.

    A rear warning is NOT lost: it is still on the display's MAIN and PROXIMITY pages, on the Pico's own
    status LED (GP20, which uses the overall level), in the app's own alert level, and in the audible
    warning. It is only off the two side lamps, whose whole job is to say WHICH SIDE.

    Setting `ind_rear_mode` to "both" or "alternate" puts it back on both lamps for anyone who wants it.
    """
    rear = sides.get("rear") or {}
    rear_level = int(rear.get("level") or 0)
    rear_valid = bool(rear.get("valid"))
    mode = cfg["ind_rear_mode"] if rear_valid else "off"
    out = {}
    for i, lamp in enumerate(LAMPS):
        side = sides.get(lamp) or {}
        level = int(side.get("level") or 0)
        valid = bool(side.get("valid"))
        source = lamp
        if mode != "off" and rear_level > level:
            level, valid, source = rear_level, True, "rear"
        phase = i if (mode == "alternate" and source == "rear") else 0
        out[lamp] = lamp_state(level, valid or source == "rear", now_ms, cfg, phase, source)
    return {"left": out["left"], "right": out["right"], "rear_mode": mode, "rear_level": rear_level,
            "outputs_enabled": bool(cfg["ind_outputs_enabled"])}


def channels(p: dict, cfg: dict) -> dict:
    """The six GPIO values. At most one colour per lamp is ever true, so the lamps cannot contradict
    themselves, and everything is held low while the outputs are not enabled."""
    out = {c: False for c in CHANNELS}
    if not cfg["ind_outputs_enabled"]:
        return out
    for lamp in LAMPS:
        st = p[lamp]
        if st["color"] == OFF or not st["on"]:
            continue
        out[f"{lamp}_{st['color'].lower()}"] = True
    return out


def safe_state() -> dict:
    """Startup and shutdown state: every channel low. Used before the first reading and on exit."""
    return {c: False for c in CHANNELS}


def output_status(cfg: dict) -> dict:
    """Per-channel wiring/test state, exactly as recorded - never inferred from the code running."""
    out = {}
    for c in CHANNELS:
        gpio, pin = PINS[c]
        st = cfg.get(f"ind_status_{c}", TEST_PENDING)
        lamp = c.split("_")[0]
        out[c] = {"channel": c, "lamp": lamp, "color": c.split("_")[1].upper(), "gpio": gpio,
                  "pin": pin, "ground": GROUNDS[lamp], "status": st if st in OUTPUT_STATES else TEST_PENDING,
                  "tested": st == TESTED}
    return out


def summary(cfg: dict) -> dict:
    """What the app may honestly say about the indicator hardware."""
    st = output_status(cfg)
    tested = [c for c, v in st.items() if v["tested"]]
    return {
        "outputs": st,
        "outputs_enabled": bool(cfg["ind_outputs_enabled"]),
        "tested_channels": tested,
        "verified": len(tested) == len(CHANNELS),
        "electrical_check": ("PENDING: the lamp current at 3.3 V has not been measured. The RP2040 "
                             "datasheet recommends at most about 12 mA per GPIO pin; a lamp drawing more "
                             "needs a transistor or MOSFET driver, not a direct connection."
                             if not cfg["ind_electrical_verified"] else
                             "recorded as verified by the researcher"),
        "note": ("Lamp outputs are computed by the app and driven by the Pico firmware. They stay disabled "
                 "until the electrical interface is verified and each channel is lit once."),
    }
