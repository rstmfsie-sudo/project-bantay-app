"""Clocks, timestamps, measurement freshness and temporal alignment.

THREE CLOCKS PRODUCE EVERY BANTAY MEASUREMENT, AND THEY ARE NOT THE SAME CLOCK

  1. The Pico's `time.ticks_ms()`, sent in every `$TFL` line. It is the closest thing we have to the moment a
     TF-Luna reading was taken, but it is a free-running counter that starts at an arbitrary value, wraps, and
     drifts against the host.
  2. The host's monotonic clock, read when the line arrives over USB. It is late by the serial and scheduling
     delay, which is unknown and variable.
  3. The host's wall clock, used for storage and display only. It can jump (NTP, daylight saving), so it is
     never used to measure an elapsed interval.

What this module does NOT do: it does not invent a sensor acquisition time. A TF-Luna reports no timestamp of
its own, so the Pico tick is the earliest time we know about, and the YDLIDAR's scan time is the host time its
frame completed. Both are recorded with their uncertainty rather than presented as exact.

WRAPAROUND. MicroPython's `time.ticks_ms()` is not a millisecond count since boot. It runs modulo
`ticks_period`, 2**30 ms on the RP2040 (about 12.4 days), and the firmware prints it raw. A host that
subtracted two raw values across the wrap would see a jump of about -12.4 days, so `ticks_diff` below uses
MicroPython's own signed-difference rule and `PicoClock` accumulates the differences instead of the values.
"""
from __future__ import annotations

import collections

TICKS_PERIOD = 1 << 30            # MicroPython time.ticks_ms() period on the RP2040

# ---------------------------------------------------------------- freshness
# Five states, in the order the brief names them. A measurement is only ever shown as live while it is
# CURRENT or DELAYED; see `usable`.
CURRENT = "CURRENT"
DELAYED = "DELAYED"
STALE = "STALE"
INVALID = "INVALID"
DISCONNECTED = "DISCONNECTED"
FRESHNESS = (CURRENT, DELAYED, STALE, INVALID, DISCONNECTED)

FRESHNESS_WHY = {
    CURRENT: "measured within the current-sample window",
    DELAYED: "a real measurement, but older than one sample interval",
    STALE: "too old to stand for the situation now",
    INVALID: "the line arrived but carried no usable distance",
    DISCONNECTED: "no link to the sensor",
}


def ticks_diff(new: int, old: int, period: int = TICKS_PERIOD) -> int:
    """Signed difference `new - old` in milliseconds, wraparound-safe.

    This is MicroPython's `time.ticks_diff` rule: the result is the difference nearest to zero, which is
    correct as long as the two readings are less than half a period apart (about 6.2 days here).
    """
    half = period >> 1
    return ((int(new) - int(old) + half) % period) - half


class PicoClock:
    """Maps the Pico's `ticks_ms` counter onto the host's monotonic clock.

    Each line gives one equation: `host_t = pico_s + offset + delay`, where `delay` is the USB and scheduling
    latency. The delay is unknown but never negative, so `host_t - pico_s` is always at least the true offset
    and the smallest value seen in a recent window is the best estimate of it. That is the standard one-way
    minimum filter; it needs no round trip, which this link cannot do anyway, since the Pico only speaks when
    it has a reading.

    The window is bounded so that drift between the two oscillators does not pin the estimate to a sample
    taken minutes ago.
    """

    def __init__(self, window: int = 256):
        self.window = window
        self._offsets: collections.deque[float] = collections.deque(maxlen=window)
        self._last_raw: int | None = None
        self.elapsed_ms: int = 0          # unwrapped milliseconds since the first line we saw
        self.wraps: int = 0               # times the counter went past its period
        self.backwards: int = 0           # lines whose tick went backwards (reordered, or the Pico rebooted)
        self.offset: float | None = None  # host monotonic seconds minus Pico seconds

    def reset(self, why: str = "") -> None:
        """Forget the mapping. Used when the Pico reboots, because its counter restarts."""
        self._offsets.clear()
        self._last_raw = None
        self.elapsed_ms = 0
        self.offset = None
        self.why_reset = why

    def update(self, raw_ms: int, host_t: float) -> float | None:
        """Record one line and return its Pico timestamp expressed in host monotonic seconds.

        Returns None only for the very first line, where no offset estimate exists yet.
        """
        raw_ms = int(raw_ms)
        if self._last_raw is None:
            self.elapsed_ms = 0
        else:
            d = ticks_diff(raw_ms, self._last_raw)
            if d < 0:
                self.backwards += 1       # keep it: a reordered line is still evidence, just not progress
            if raw_ms < self._last_raw and d > 0:
                self.wraps += 1           # the raw value fell but real time moved on: the counter wrapped
            self.elapsed_ms += d
        self._last_raw = raw_ms
        pico_s = self.elapsed_ms / 1000.0
        self._offsets.append(host_t - pico_s)
        self.offset = min(self._offsets)
        return pico_s + self.offset

    def view(self) -> dict:
        """What the app may honestly say about this mapping."""
        n = len(self._offsets)
        jitter = (max(self._offsets) - min(self._offsets)) if n > 1 else None
        return {
            "samples": n,
            "offset_s": self.offset,
            # The spread of (host - pico) over the window. It bounds the one-way delay we cannot see, so it is
            # the uncertainty of every Pico timestamp, not a measurement error.
            "jitter_s": jitter,
            "elapsed_ms": self.elapsed_ms,
            "wraps": self.wraps,
            "backwards": self.backwards,
            "window": self.window,
            "method": "one-way minimum filter over host_t - pico_ticks; no round trip is possible on this link",
        }


def freshness(age_s: float | None, has_value: bool, link_up: bool, cfg: dict) -> str:
    """One of the five freshness states for a single measurement.

    `age_s` is how long ago the line carrying it arrived, `has_value` whether it carried a usable distance,
    and `link_up` whether the sensor's link is connected at all. The order matters: a dead link is reported as
    DISCONNECTED rather than STALE, and an old line is STALE even if it was itself invalid, because the newer
    truth is that we have not heard anything recently.
    """
    if not link_up or age_s is None:
        return DISCONNECTED
    if age_s > cfg["fresh_stale_s"]:
        return STALE
    if not has_value:
        return INVALID
    if age_s > cfg["fresh_current_s"]:
        return DELAYED
    return CURRENT


def usable(state: str) -> bool:
    """Whether a measurement in this state may be shown as the situation now.

    CURRENT and DELAYED are both real recent measurements. STALE, INVALID and DISCONNECTED are not, and must
    never be drawn as a clear road: see `vehicle.monitor`, where a side with no measurement reports
    `valid=False` instead of SAFE.
    """
    return state in (CURRENT, DELAYED)


def align(t_ref: float | None, t_other: float | None, max_dt_s: float) -> dict:
    """Whether two measurements are close enough in time to be compared, and by how much they differ.

    Nothing here moves a measurement. If two sensors looked at the world too far apart in time, the honest
    answer is that they cannot be compared, not an interpolated value for one of them.
    """
    if t_ref is None or t_other is None:
        return {"dt_s": None, "aligned": False, "why": "one of the two has no timestamp"}
    dt = t_other - t_ref
    if abs(dt) <= max_dt_s:
        return {"dt_s": dt, "aligned": True, "why": ""}
    return {"dt_s": dt, "aligned": False,
            "why": f"{abs(dt) * 1000:.0f} ms apart, limit {max_dt_s * 1000:.0f} ms"}


def nearest(t_ref: float | None, samples, max_dt_s: float):
    """The sample nearest in time to `t_ref`, or None if none is within `max_dt_s`.

    `samples` is an iterable of `(t, value)`. Used where a stream has to be read at another stream's instant;
    it selects, it never interpolates, because interpolating a distance across a gap would invent a reading.
    """
    best, best_dt = None, None
    if t_ref is None:
        return None
    for t, value in samples:
        if t is None:
            continue
        dt = abs(t - t_ref)
        if dt <= max_dt_s and (best_dt is None or dt < best_dt):
            best, best_dt = (t, value), dt
    return best
