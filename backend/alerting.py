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

# RISK is a SEPARATE output from the measured level. It may draw more attention than the measured distance
# alone (an object closing fast at WARNING distance is reported as DANGER risk), and it may say UNKNOWN
# where there is no valid measurement, but it can NEVER report less than the measured level, and it never
# invents CRITICAL: only a measured distance inside the critical threshold does that.
RISK_UNKNOWN = "UNKNOWN"
RISK_STATES = (*LEVELS, RISK_UNKNOWN)
# motion states that mean "this is not getting worse", and so may keep a Traffic Mode hold
CALM_MOTION = ("STATIONARY", "RECEDING", "PASSING", "PARALLEL")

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


def risk_for(level: int, valid: bool, ctx: dict, cfg: dict) -> tuple[str, str]:
    """Risk state of one side, and why. `ctx` is the engine's context for that side (motion, class, track).

    Rules, in order:
      * a measured CRITICAL is CRITICAL, whatever anything else says;
      * no valid measurement and nothing seen -> UNKNOWN, never SAFE;
      * approaching at or above `alert_approach_mps` raises the risk ONE step, capped at DANGER;
      * an object whose measured path enters the vehicle corridor raises a SAFE side to WARNING;
      * STATIONARY, RECEDING, PASSING and PARALLEL never lower the risk below the measured level.
    """
    if level >= CRITICAL:
        return LEVELS[CRITICAL], "measured critical distance"
    motion = (ctx or {}).get("motion") or RISK_UNKNOWN
    closing = (ctx or {}).get("closing_mps")
    conflict = bool((ctx or {}).get("path_conflict"))
    approaching = motion == "APPROACHING" and closing is not None and closing >= cfg["alert_approach_mps"]
    if level == 0:
        if not valid and not (ctx or {}).get("track_id"):
            return RISK_UNKNOWN, "no valid measurement for this side"
        if approaching or conflict:
            why = "approaching" if approaching else "path enters the vehicle corridor"
            return LEVELS[1], f"clear distance but {why}"
        if motion == "UNCERTAIN" and valid:
            return LEVELS[0], "clear distance, movement not yet determined"
        return LEVELS[0], "clear distance"
    if approaching:
        return LEVELS[min(level + 1, 2)], f"{LEVELS[level]} distance and closing at {closing:.2f} m/s"
    if conflict:
        return LEVELS[max(level, 1)], f"{LEVELS[level]} distance, path enters the vehicle corridor"
    if motion in CALM_MOTION:
        return LEVELS[level], f"{LEVELS[level]} distance, {motion.lower()}"
    return LEVELS[level], f"{LEVELS[level]} distance, movement not yet determined"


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

    The UI is told `play_seq`; it plays one pattern each time that number changes. Four things shape the
    cadence, and none of them can silence a CRITICAL:

      LEVEL      each level has its own repeat interval.
      COOLDOWN   a scene that has not changed for `alert_cooldown_s` stops earning the same repeat rate.
                 The interval is multiplied by `alert_cooldown_factor`, capped by `alert_cooldown_max_ms`,
                 so repeats become RARER but never stop: a standing hazard stays audible. This is the
                 answer to "stop nagging about the wall I have been parked next to for a minute", and it
                 applies whether or not Traffic Mode is on.
      URGENCY    when RISK is higher than the measured level - an object closing at a WARNING distance -
                 the faster of the two cadences is used. Risk can only speed the sound up.
      TRAFFIC    Traffic Mode, which the researcher switches on by hand, additionally holds back repeats of
                 non-critical levels while the scene is calm.

    A level change, an escalation or CRITICAL resets the cooldown at once. Two beeps never overlap: the
    next one waits for the current beep plus `alert_min_gap_ms`.

    Muting (`alert_sound` False) changes `enabled` in this view and nothing else. It does not touch a
    measured level, the lamps, the display or the alert history; a test asserts that.
    """

    def __init__(self):
        self.play_seq = 0
        self.level = 0
        self.last_play_t = 0.0
        self.reason = "silent"
        self.suppressed = False
        self.scene = None             # (level, the sides that are warning) - what "unchanged" means
        self.stable_since = None
        self.cooldown = False
        self.used_interval_ms = 0

    @staticmethod
    def interval_ms(level: int, cfg: dict) -> int:
        return int(cfg[f"alert_interval_{LEVELS[level].lower()}_ms"]) if level else 0

    def effective_interval_ms(self, level: int, cfg: dict, risk_level: int | None = None,
                              cooldown: bool = False) -> int:
        """The repeat interval actually used, after urgency and cooldown.

        Urgency only ever shortens it and cooldown only ever lengthens it, and cooldown never applies to
        CRITICAL. Pure, so the cadence can be tested without a clock.
        """
        base = self.interval_ms(level, cfg)
        if base <= 0:
            return 0
        if cfg.get("alert_risk_urgency", True) and risk_level is not None and risk_level > level:
            base = min(base, self.interval_ms(min(risk_level, CRITICAL), cfg) or base)
        if cooldown and level < CRITICAL:
            base = min(int(base * float(cfg["alert_cooldown_factor"])), int(cfg["alert_cooldown_max_ms"]))
        return base

    def update(self, level: int, escalation: bool, traffic: bool, cfg: dict, now: float,
               calm: bool = True, risk_level: int | None = None, scene=None) -> dict:
        rising = level > self.level
        changed = level != self.level
        if changed:
            self.level = level
        # "Unchanged" means the same level on the same set of sides. A new side at the same level is a new
        # situation and must not inherit the old one's cooldown.
        key = (level, tuple(sorted(scene)) if scene else ())
        if key != self.scene or changed or escalation:
            self.scene, self.stable_since, self.cooldown = key, now, False
        if level == 0:
            self.reason, self.suppressed, self.cooldown = "silent (SAFE)", False, False
            self.used_interval_ms = 0
            return self.view(cfg)
        if level < CRITICAL and self.stable_since is not None \
                and now - self.stable_since >= float(cfg["alert_cooldown_s"]):
            self.cooldown = True
        # Traffic Mode holds back only REPEATS of non-critical levels, and only while nothing escalated and
        # nothing is approaching. `calm` is False as soon as any warning side is closing or in conflict.
        hold = traffic and not rising and not escalation and level < CRITICAL and calm
        interval = self.effective_interval_ms(level, cfg, risk_level, self.cooldown) / 1000.0
        self.used_interval_ms = int(interval * 1000)
        # Never let two beeps overlap, not even on an escalation. The gap is a few tens of milliseconds.
        gap = (int(cfg["alert_beep_ms"]) + int(cfg["alert_min_gap_ms"])) / 1000.0
        free = now - self.last_play_t >= gap
        due = rising or escalation or (interval > 0 and now - self.last_play_t >= interval)
        if hold:
            self.reason, self.suppressed = "held by Traffic Mode (stable, not critical)", True
        elif due and not free:
            self.reason, self.suppressed = "waiting for the previous beep to finish", True
        elif due:
            self.play_seq += 1
            self.last_play_t = now
            why = [LEVELS[level]]
            if escalation and not rising:
                why.append("escalation")
            if risk_level is not None and risk_level > level:
                why.append(f"risk {LEVELS[min(risk_level, CRITICAL)]}")
            if self.cooldown:
                why.append("slowed: scene unchanged")
            self.reason = " · ".join(why)
            self.suppressed = False
        return self.view(cfg)

    def view(self, cfg: dict) -> dict:
        return {"play_seq": self.play_seq, "level": self.level, "label": LEVELS[self.level],
                # the configured interval for this level, and the one actually used after urgency/cooldown
                "interval_ms": self.interval_ms(self.level, cfg), "used_interval_ms": self.used_interval_ms,
                "beep_ms": int(cfg["alert_beep_ms"]), "min_gap_ms": int(cfg["alert_min_gap_ms"]),
                "cooldown": self.cooldown, "stable_s": None if self.stable_since is None else self.stable_since,
                "enabled": bool(cfg["alert_sound"]), "volume": float(cfg["alert_volume"]),
                "reason": self.reason, "suppressed": self.suppressed}


class AlertState:
    """Holds the per-side filters, the audio scheduler and the Traffic Mode escalation detector."""

    def __init__(self):
        self.sides = {s: SideFilter(s) for s in SIDES}
        self.audio = AudioScheduler()
        self._prev_nearest: dict[str, tuple[float, float]] = {}   # side -> (distance, time)
        self.escalation: list[str] = []

    def _escalations(self, cfg: dict, now: float, context: dict | None = None) -> list[str]:
        """Reasons a Traffic-Mode hold must be broken. Measured facts only, no speed source assumed."""
        out = []
        context = context or {}
        for s, f in self.sides.items():
            ctx = context.get(s) or {}
            # the filtered range rate from backend/motion.py when it has one, else the two-sample difference
            filtered = ctx.get("closing_mps")
            if filtered is not None and filtered >= cfg["alert_approach_mps"] and f.level > 0:
                out.append(f"{s}: closing {filtered:.2f} m/s")
            if ctx.get("path_conflict") and f.level > 0:
                out.append(f"{s}: path enters the vehicle corridor")
            prev = self._prev_nearest.get(s)
            if filtered is None and f.nearest_m is not None and prev is not None:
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

    def update(self, monitor: dict, track_floor: dict, cfg: dict, now: float | None = None,
               context: dict | None = None) -> dict:
        """One 10 Hz cycle.

        monitor:     vehicle.monitor() result (measured distances per side).
        track_floor: {side: level} from closing tracked objects; raises a side, never lowers it.
        context:     {side: {motion, closing_mps, path_conflict, category, ...}} from the engine. It feeds
                     the SEPARATE risk and Traffic Mode outputs; it is never an input to a measured level.
        """
        now = time.time() if now is None else now
        context = context or {}
        for s, f in self.sides.items():
            m = monitor["sides"][s]
            f.update(m["nearest_m"], bool(m.get("valid", m["nearest_m"] is not None)),
                     int(track_floor.get(s, 0)), cfg, now)
        overall = max(f.level for f in self.sides.values())
        self.escalation = self._escalations(cfg, now, context)
        traffic = bool(cfg["traffic_mode"])
        # a side that matters (level > 0) and is approaching or in conflict means the scene is not calm
        calm = True
        for s, f in self.sides.items():
            ctx = context.get(s) or {}
            if f.level > 0 and ((ctx.get("motion") == "APPROACHING") or ctx.get("path_conflict")):
                calm = False
        risks = {}
        for s, f in self.sides.items():
            state, why = risk_for(f.level, f.valid, context.get(s) or {}, cfg)
            risks[s] = {"side": s, "risk": state, "why": why,
                        "motion": (context.get(s) or {}).get("motion") or RISK_UNKNOWN,
                        "closing_mps": (context.get(s) or {}).get("closing_mps"),
                        "ttc_s": (context.get(s) or {}).get("ttc_s"),
                        "path_conflict": bool((context.get(s) or {}).get("path_conflict")),
                        "category": (context.get(s) or {}).get("category"),
                        "class_method": (context.get(s) or {}).get("class_method"),
                        "confidence": (context.get(s) or {}).get("confidence"),
                        "track_id": (context.get(s) or {}).get("track_id")}
        # The sound may take its urgency from RISK, which can be higher than the measured level. It can
        # only ever shorten the interval; the measured level and everything else are untouched.
        risk_level = max((LEVELS.index(r["risk"]) for r in risks.values() if r["risk"] in LEVELS), default=0)
        warning_sides = [s for s, f in self.sides.items() if f.level > 0]
        audio = self.audio.update(overall, bool(self.escalation), traffic, cfg, now, calm,
                                  risk_level=risk_level, scene=warning_sides)
        reasons = [f"{f.side} {f.nearest_m:.2f} m · {LEVELS[f.level]}"
                   for f in self.sides.values() if f.level and f.nearest_m is not None]
        worst = max(risks.values(), key=lambda r: (RISK_STATES.index(r["risk"]) if r["risk"] in LEVELS else -1))
        return {
            "risk": {"sides": risks, "overall": worst["risk"], "worst_side": worst["side"],
                     "note": "Risk is a separate output: it may be higher than the measured level when an "
                             "object is closing, is UNKNOWN where there is no valid measurement, and is "
                             "never lower than the measured level."},
            # legacy keys the UI already uses: left / right / overall numeric level
            "L": self.sides["left"].level, "R": self.sides["right"].level, "S": overall,
            "reasons": reasons[:4], "monitor": monitor,
            "level": overall, "label": LEVELS[overall],
            "sides": {s: f.view() for s, f in self.sides.items()},
            "audio": audio,
            "traffic": {"enabled": traffic, "escalation": self.escalation[:4], "calm": calm,
                        "holding": bool(audio.get("suppressed")),
                        "vehicle_motion": RISK_UNKNOWN,
                        "note": "Traffic Mode is manually enabled: the app has no speed, GPS, encoder or "
                                "IMU input, so the vehicle's own movement is UNKNOWN and never guessed. It "
                                "holds back repeats of stable non-critical SOUNDS only; detection, "
                                "tracking, the visual warnings and CRITICAL are untouched."},
            "thresholds": {s: dict(zip(("warning", "danger", "critical"), thresholds(s, cfg))) for s in SIDES},
        }
