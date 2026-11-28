"""Closing speed (radial range rate) and motion state from distance measurements over time.

WHAT THIS MEASURES AND WHAT IT CANNOT
A TF-Luna returns ONE distance along ONE fixed beam. From a series of those distances this module can
measure how fast the range is changing and nothing else:

    closing_speed = (previous_distance - current_distance) / elapsed_time       [m/s]
    positive = the range is shrinking (approaching), negative = growing (receding)

That is a RADIAL RANGE RATE, not a velocity vector. A single beam cannot tell a car driving straight at the
sensor from a car crossing the beam at an angle, and it has no idea whether two readings a moment apart came
from the same object: a TF-Luna reports a distance, never an object identity. So this module reports only
STATIONARY / APPROACHING / RECEDING / UNCERTAIN for a range finder, and never invents a track id.

PASSING, PARALLEL and CROSSING need a position, which only the 2-D YDLIDAR gives. `track_motion()` below
classifies those from a tracked cluster's own velocity vector; `path_conflict()` tests whether that velocity
carries the object into the vehicle's own corridor. Both are labelled as estimates by the UI.

EVERY estimate here can come back UNAVAILABLE, and does so whenever the data does not support one: too few
samples, samples too far apart, a timestamp that did not advance, a reading gap, a distance jump that means
the beam found a different target, or data older than the staleness limit. An honest "unavailable" is the
point of this module; a number that looks precise because it was computed from two noisy readings is not.
"""
from __future__ import annotations

from collections import deque

# motion states for a single range finder beam (radial information only)
MOTION_STATIONARY = "STATIONARY"
MOTION_APPROACHING = "APPROACHING"
MOTION_RECEDING = "RECEDING"
MOTION_UNCERTAIN = "UNCERTAIN"
# extra states a 2-D track can support
MOTION_PASSING = "PASSING"
MOTION_PARALLEL = "PARALLEL"
MOTION_CROSSING = "CROSSING"
MOTION_STATES = (MOTION_STATIONARY, MOTION_APPROACHING, MOTION_RECEDING, MOTION_PASSING,
                 MOTION_PARALLEL, MOTION_CROSSING, MOTION_UNCERTAIN)

# why an estimate is unavailable (shown to the researcher instead of a number)
NO_DATA = "no valid reading"
TOO_FEW = "not enough samples yet"
STALE = "data too old"
GAP = "a gap in the readings"
TARGET_CHANGED = "the beam found a different target"
BAD_TIME = "timestamps did not advance"
NOISY = "readings too noisy"


def _median(xs):
    s = sorted(xs)
    n = len(s)
    return None if not n else (s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.0)


def _slope(ts, ms):
    """Least-squares slope of distance against time, in m/s. None if time does not advance."""
    n = len(ts)
    mt, mm = sum(ts) / n, sum(ms) / n
    sxx = sum((t - mt) ** 2 for t in ts)
    if sxx <= 1e-12:
        return None, None
    sxy = sum((t - mt) * (m - mm) for t, m in zip(ts, ms))
    slope = sxy / sxx
    resid = [m - (mm + slope * (t - mt)) for t, m in zip(ts, ms)]
    rms = (sum(r * r for r in resid) / n) ** 0.5
    return slope, rms


def motion_state(closing_mps, stationary_mps):
    """Name the radial motion. Never guesses: the caller passes None when there is no valid estimate."""
    if closing_mps is None:
        return MOTION_UNCERTAIN
    if abs(closing_mps) < stationary_mps:
        return MOTION_STATIONARY
    return MOTION_APPROACHING if closing_mps > 0 else MOTION_RECEDING


def ttc(distance_m, closing_mps, cfg):
    """Time to collision, only where it is physically meaningful. Otherwise None (shown as UNAVAILABLE)."""
    if distance_m is None or closing_mps is None:
        return None
    if closing_mps < cfg["ttc_min_closing_mps"]:          # not closing, or closing too slowly to mean anything
        return None
    t = distance_m / closing_mps
    return None if t > cfg["ttc_max_s"] else t


class RangeRate:
    """Range rate of one range finder beam, from its own timestamped distances.

    `update()` is called once per processing cycle with whatever the sensor currently reports. It keeps a
    short window of samples, drops outliers, and refuses to produce a number when the window does not
    support one. Raw samples are never modified; the correction-applied distance the caller passes in is
    stored as given.
    """

    def __init__(self, sensor: str):
        self.sensor = sensor
        self.samples: deque = deque(maxlen=64)       # (t, distance_m)
        self.closing_mps: float | None = None
        self.state = MOTION_UNCERTAIN
        self.unavailable: str | None = NO_DATA
        self.rms_m: float | None = None
        self.prev_m: float | None = None             # previous valid distance, as the UI shows it
        self.last_valid_t: float | None = None
        self.continuity = 0                          # consecutive valid samples of the same target
        self.target_changes = 0
        self.reset_why: str | None = None            # why the window was last thrown away, while it refills

    def reset(self, why: str):
        self.reset_why = why
        self.samples.clear()
        self.closing_mps, self.rms_m = None, None
        self.state, self.unavailable, self.continuity = MOTION_UNCERTAIN, why, 0

    def update(self, distance_m: float | None, now: float, cfg: dict) -> dict:
        win = cfg["motion_window_s"]
        if distance_m is None:
            # a dropout does not erase the history at once: a brief miss is normal at 20 Hz
            if self.last_valid_t is not None and now - self.last_valid_t > cfg["motion_stale_s"]:
                self.reset(STALE)
            elif not self.samples:
                self.unavailable = NO_DATA
            return self.view()

        if self.samples:
            last_t, last_m = self.samples[-1]
            dt = now - last_t
            if dt <= 0:                                             # clock did not advance: unusable
                self.unavailable = BAD_TIME
                return self.view()
            if dt > cfg["motion_max_gap_s"]:                         # too long a gap to link the two readings
                self.reset(GAP)
            elif abs(distance_m - last_m) > cfg["motion_jump_m"]:
                # a step this large in one cycle is a different target, not an object's movement
                self.target_changes += 1
                self.reset(TARGET_CHANGED)

        self.prev_m = self.samples[-1][1] if self.samples else None
        self.samples.append((now, distance_m))
        self.last_valid_t = now
        self.continuity += 1
        while self.samples and now - self.samples[0][0] > win:
            self.samples.popleft()

        if len(self.samples) < cfg["motion_min_samples"]:
            self.closing_mps, self.rms_m = None, None
            # while the window refills, say WHY it was emptied rather than the vaguer "not enough samples"
            self.state, self.unavailable = MOTION_UNCERTAIN, self.reset_why or TOO_FEW
            return self.view()

        ts = [t for t, _ in self.samples]
        ms = [m for _, m in self.samples]
        med = _median(ms)
        spread = _median([abs(m - med) for m in ms]) or 0.0
        if spread > 1e-9:                                            # drop points far outside the window's spread
            keep = [(t, m) for t, m in self.samples if abs(m - med) <= cfg["motion_outlier_k"] * spread]
            if len(keep) >= cfg["motion_min_samples"]:
                ts = [t for t, _ in keep]
                ms = [m for _, m in keep]
        slope, rms = _slope(ts, ms)
        if slope is None:
            self.closing_mps, self.rms_m = None, None
            self.state, self.unavailable = MOTION_UNCERTAIN, BAD_TIME
            return self.view()
        if rms is not None and rms > cfg["motion_max_rms_m"]:
            self.closing_mps, self.rms_m = None, rms
            self.state, self.unavailable = MOTION_UNCERTAIN, NOISY
            return self.view()
        self.closing_mps = -slope                 # distance shrinking (negative slope) = approaching = positive
        self.rms_m = rms
        self.state = motion_state(self.closing_mps, cfg["motion_stationary_mps"])
        self.unavailable, self.reset_why = None, None
        return self.view()

    def view(self) -> dict:
        return {"sensor": self.sensor, "closing_mps": self.closing_mps, "state": self.state,
                "unavailable": self.unavailable, "samples": len(self.samples), "rms_m": self.rms_m,
                "prev_m": self.prev_m, "continuity": self.continuity, "target_changes": self.target_changes,
                "last_valid_t": self.last_valid_t}


class MotionTracker:
    """One RangeRate per range finder, fed from the link's readings each cycle."""

    def __init__(self, sensors=("L", "R", "B")):
        self.rates = {s: RangeRate(s) for s in sensors}

    def update(self, readings: dict, now: float, cfg: dict) -> dict:
        """`readings` maps sensor position to its current distance in metres, or None."""
        return {s: r.update(readings.get(s), now, cfg) for s, r in self.rates.items()}

    def view(self) -> dict:
        return {s: r.view() for s, r in self.rates.items()}


# ------------------------------------------------------------------ 2-D tracks (YDLIDAR)
def track_motion(x, y, vx, vy, speed_known: bool, cfg: dict) -> dict:
    """Motion of a tracked cluster from its own velocity vector.

    Splits the velocity into a radial part (towards or away from the sensor) and a tangential part (across
    the beam). This is where PASSING, PARALLEL and CROSSING can honestly come from, because a position and
    a velocity are known. `speed_known` is the tracker's own rule that enough frames have been seen; when it
    is False everything here is UNCERTAIN rather than a guess at rest.
    """
    r = (x * x + y * y) ** 0.5
    if not speed_known or r <= 1e-9:
        return {"state": MOTION_UNCERTAIN, "closing_mps": None, "tangential_mps": None,
                "unavailable": TOO_FEW if not speed_known else NO_DATA, "ttc_s": None}
    closing = -(x * vx + y * vy) / r                      # positive = range shrinking
    tangential = abs(x * vy - y * vx) / r
    speed = (vx * vx + vy * vy) ** 0.5
    stat = cfg["motion_stationary_mps"]
    if speed < stat:
        state = MOTION_STATIONARY
    elif closing >= stat and closing >= tangential:
        state = MOTION_APPROACHING
    elif closing <= -stat and -closing >= tangential:
        state = MOTION_RECEDING
    elif tangential > stat:
        # mostly sideways movement: close by it reads as passing, further out as travelling parallel
        state = MOTION_PASSING if r <= cfg["motion_passing_m"] else MOTION_PARALLEL
    else:
        state = MOTION_UNCERTAIN
    out = {"state": state, "closing_mps": closing, "tangential_mps": tangential, "unavailable": None,
           "ttc_s": ttc(r, closing, cfg)}
    if state in (MOTION_PASSING, MOTION_PARALLEL) and path_conflict(x, y, vx, vy, cfg):
        out["state"] = MOTION_CROSSING                     # sideways, but the path enters the vehicle corridor
    return out


def path_conflict(x, y, vx, vy, cfg: dict) -> bool:
    """Does this object's straight-line path enter the vehicle's own corridor within the lookahead time?

    A deliberately simple, checkable test in the plot frame: step the position forward and see whether it
    comes inside the vehicle body plus a margin. It is a geometric projection of the measured velocity,
    nothing more: it assumes the object keeps its heading and it says nothing about intent.
    """
    speed = (vx * vx + vy * vy) ** 0.5
    if speed < cfg["motion_stationary_mps"]:
        return False
    half_l = cfg["vehicle_length_m"] / 2.0 + cfg["motion_corridor_m"]
    half_w = cfg["vehicle_width_m"] / 2.0 + cfg["motion_corridor_m"]
    horizon, step = cfg["motion_lookahead_s"], 0.1
    t = 0.0
    while t <= horizon:
        px, py = x + vx * t, y + vy * t
        if abs(px) <= half_l and abs(py) <= half_w:
            return True
        t += step
    return False
