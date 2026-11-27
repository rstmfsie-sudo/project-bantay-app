"""Proximity alert state machine: four levels, hysteresis, temporal filtering, Traffic Mode.

LEVELS (0..3) SAFE / WARNING / DANGER / CRITICAL. The level of a side is decided ONLY by measured
distances (`vehicle.monitor`) and the configured thresholds. Nothing else is an input: Traffic Mode and
the optimization profiles cannot change a level, they only decide whether a repeat beep is played.
That separation is what guarantees the spec's rule "changing modes must never turn a genuine DANGER or
CRITICAL measurement into SAFE" - see tests/test_alerting.py.

THRESHOLDS are clearances from the vehicle body in metres, configurable, and are research values, NOT
certified vehicle-safety limits. Each side (front/left/right/rear) may override the global set; an
override of 0 means "inherit the global value".

TEMPORAL FILTERING
  rising  - a higher level must persist for `alert_confirm_n` cycles before it is reported, EXCEPT a rise
            to CRITICAL, which is reported on the first cycle (never delay the worst case).
  falling - a lower level must persist for `alert_release_s` seconds, and the distance must also clear the
            threshold by `alert_hysteresis_m`, before the level drops.

A side with no valid measurement (no fresh LiDAR foreground point, no fresh TF-Luna reading) is reported
with valid=False and level SAFE; the UI must show that as "no data", never as a confirmed clear road.
"""
from __future__ import annotations

import time

LEVELS = ["SAFE", "WARNING", "DANGER", "CRITICAL"]
SIDES = ("front", "left", "right", "rear")
CRITICAL = 3

# Which TF-Luna (if any) measures a side; the YDLIDAR can see all four.
SIDE_SENSOR = {"left": "L", "right": "R", "rear": "B", "front": None}


def thresholds(side: str, cfg: dict) -> tuple[float, float, float]:
    """(warning, danger, critical) clearance in metres for one side. 0 in a per-side key inherits global."""
    out = []
    for name in ("warning", "danger", "critical"):
        v = cfg.get(f"alert_{side}_{name}_m", 0.0) if cfg.get("alert_per_side") else 0.0
        out.append(float(v) if v and v > 0 else float(cfg[f"alert_{name}_m"]))
    return tuple(out)                                     # type: ignore[return-value]


def raw_level(dist_m: float | None, side: str, cfg: dict) -> int:
    """Instantaneous level from one distance, no hysteresis and no filtering."""
    if dist_m is None:
        return 0
    w, d, c = thresholds(side, cfg)
    if dist_m <= c:
        return 3
    if dist_m <= d:
        return 2
    if dist_m <= w:
        return 1
    return 0


def _level_floor_distance(level: int, side: str, cfg: dict) -> float | None:
    """The threshold a measurement must clear (plus hysteresis) to leave `level`."""
    w, d, c = thresholds(side, cfg)
    return {1: w, 2: d, 3: c}.get(level)


class SideFilter:
    """Hysteresis + temporal filter for one side. One instance per side, held by AlertState."""

    def __init__(self, side: str):
        self.side = side
        self.level = 0
        self.raw = 0
        self._pending: int | None = None      # candidate level waiting for confirmation
        self._pending_n = 0
        self._low_since: float | None = None  # when the raw level first dropped below self.level
        self.nearest_m: float | None = None
        self.valid = False
        self.changed_t = 0.0

    def update(self, nearest_m: float | None, valid: bool, floor_level: int, cfg: dict, now: float) -> int:
        """`floor_level` lets another source (e.g. a closing tracked object) raise, never lower, this side."""
        self.nearest_m, self.valid = nearest_m, valid
        self.raw = raw = max(raw_level(nearest_m, self.side, cfg), floor_level)
        if raw > self.level:
            # a rise to CRITICAL is never delayed; any other rise needs N consecutive cycles
            need = 1 if raw >= CRITICAL else max(1, int(cfg["alert_confirm_n"]))
            self._pending_n = self._pending_n + 1 if self._pending == raw else 1
            self._pending = raw
            self._low_since = None
            if self._pending_n >= need:
                self._set(raw, now)
            return self.level
        self._pending, self._pending_n = None, 0
        if raw < self.level:
            # hysteresis: the measurement must clear the threshold of the level we are leaving
            floor = _level_floor_distance(self.level, self.side, cfg)
            cleared = nearest_m is None or floor is None or nearest_m > floor + cfg["alert_hysteresis_m"]
            if not cleared:
                self._low_since = None
                return self.level
            if self._low_since is None:
                self._low_since = now
            if now - self._low_since >= cfg["alert_release_s"]:
                self._set(raw, now)
        else:
            self._low_since = None
        return self.level

    def _set(self, level: int, now: float):
        if level != self.level:
            self.changed_t = now
        self.level = level
        self._pending, self._pending_n, self._low_since = None, 0, None

    def view(self) -> dict:
        return {"side": self.side, "level": self.level, "label": LEVELS[self.level], "raw_level": self.raw,
                "nearest_m": self.nearest_m, "valid": self.valid, "changed_t": self.changed_t}


class AudioScheduler:
    """Decides WHEN a warning sound should start, so the UI never beeps per sensor packet.

    The UI is told `play_seq`; it plays one pattern each time that number changes. Repeats happen at the
    configured interval for the level. Traffic Mode suppresses repeats of non-critical levels while the
    situation is stable, but never the first beep of a level change, and never CRITICAL.
    """

    def __init__(self):
        self.play_seq = 0
        self.level = 0
        self.last_play_t = 0.0
        self.reason = "silent"
        self.suppressed = False

    @staticmethod
    def interval_ms(level: int, cfg: dict) -> int:
        return int(cfg[f"alert_interval_{LEVELS[level].lower()}_ms"]) if level else 0

    def update(self, level: int, escalation: bool, traffic: bool, cfg: dict, now: float) -> dict:
        rising = level > self.level
        if level != self.level:
            self.level = level
        if level == 0:
            self.reason, self.suppressed = "silent (SAFE)", False
            return self.view(cfg)
        # Traffic Mode holds back only REPEATS of non-critical levels, and only while nothing escalated.
        hold = traffic and not rising and not escalation and level < CRITICAL
        interval = self.interval_ms(level, cfg) / 1000.0
        due = rising or escalation or (interval > 0 and now - self.last_play_t >= interval)
        if hold:
            self.reason, self.suppressed = "held by Traffic Mode (stable, not critical)", True
        elif due:
            self.play_seq += 1
            self.last_play_t = now
            self.reason = f"{LEVELS[level]}" + (" (escalation)" if escalation and not rising else "")
            self.suppressed = False
        return self.view(cfg)

    def view(self, cfg: dict) -> dict:
        return {"play_seq": self.play_seq, "level": self.level, "label": LEVELS[self.level],
                "interval_ms": self.interval_ms(self.level, cfg), "beep_ms": int(cfg["alert_beep_ms"]),
                "enabled": bool(cfg["alert_sound"]), "volume": float(cfg["alert_volume"]),
                "reason": self.reason, "suppressed": self.suppressed}


class AlertState:
    """Holds the per-side filters, the audio scheduler and the Traffic Mode escalation detector."""

    def __init__(self):
        self.sides = {s: SideFilter(s) for s in SIDES}
        self.audio = AudioScheduler()
        self._prev_nearest: dict[str, tuple[float, float]] = {}   # side -> (distance, time)
        self.escalation: list[str] = []

    def _escalations(self, cfg: dict, now: float) -> list[str]:
        """Reasons a Traffic-Mode hold must be broken. Measured facts only, no speed source assumed."""
        out = []
        for s, f in self.sides.items():
            prev = self._prev_nearest.get(s)
            if f.nearest_m is not None and prev is not None:
                dt = now - prev[1]
                if dt > 0.05:
                    closing = (prev[0] - f.nearest_m) / dt            # m/s, positive = getting closer
                    if closing >= cfg["alert_approach_mps"] and f.level > 0:
                        out.append(f"{s}: closing {closing:.2f} m/s")
            if f.nearest_m is not None and prev is None and f.level > 0:
                out.append(f"{s}: new obstacle")                      # first valid reading on this side
            if f.level >= 2 and f.raw > f.level - 1 and f.changed_t == now:
                out.append(f"{s}: {LEVELS[f.level]}")
            if f.nearest_m is None:
                self._prev_nearest.pop(s, None)
            else:
                self._prev_nearest[s] = (f.nearest_m, now)
        return out

    def update(self, monitor: dict, track_floor: dict, cfg: dict, now: float | None = None) -> dict:
        """One 10 Hz cycle.

        monitor:     vehicle.monitor() result (measured distances per side).
        track_floor: {side: level} from closing tracked objects; raises a side, never lowers it.
        """
        now = time.time() if now is None else now
        for s, f in self.sides.items():
            m = monitor["sides"][s]
            f.update(m["nearest_m"], bool(m.get("valid", m["nearest_m"] is not None)),
                     int(track_floor.get(s, 0)), cfg, now)
        overall = max(f.level for f in self.sides.values())
        self.escalation = self._escalations(cfg, now)
        traffic = bool(cfg["traffic_mode"])
        audio = self.audio.update(overall, bool(self.escalation), traffic, cfg, now)
        reasons = [f"{f.side} {f.nearest_m:.2f} m · {LEVELS[f.level]}"
                   for f in self.sides.values() if f.level and f.nearest_m is not None]
        return {
            # legacy keys the UI already uses: left / right / overall numeric level
            "L": self.sides["left"].level, "R": self.sides["right"].level, "S": overall,
            "reasons": reasons[:4], "monitor": monitor,
            "level": overall, "label": LEVELS[overall],
            "sides": {s: f.view() for s, f in self.sides.items()},
            "audio": audio,
            "traffic": {"enabled": traffic, "escalation": self.escalation[:4],
                        "note": "Traffic Mode is manually enabled: the app has no speed or movement sensor."},
            "thresholds": {s: dict(zip(("warning", "danger", "critical"), thresholds(s, cfg))) for s in SIDES},
        }
