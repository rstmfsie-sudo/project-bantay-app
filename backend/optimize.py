"""Optimization Mode: performance measurement and visualization budgets.

WHAT THIS MAY AND MAY NOT TOUCH
  May:  how often frames are published to the UI, how many points the UI draws, how long trails and
        history buffers are, whether decorative effects run, how often optional analytics refresh.
  Must not: the acquisition rate, the processing pipeline, object detection, tracking, the alert state
        machine, stored data, or calibration. Those run at full rate in their own threads whatever the
        profile says, so a slow laptop loses picture quality, never warnings.

`decimate` and `max_points` are DISPLAY-ONLY budgets: the full point set is still processed and recorded.
AUTO picks a profile from measured load (processing time per scan, dropped scans, CPU). If a measurement
is unavailable (no psutil), it is reported as None and never guessed.
"""
from __future__ import annotations

import os
import time

PROFILES = {
    # name:        frames/s to UI, display points, trail length, decorative effects, analytics refresh (s)
    "performance": {"fps": 10, "max_points": 900, "trail": 10, "effects": False, "analytics_s": 10.0},
    "balanced": {"fps": 20, "max_points": 2000, "trail": 25, "effects": True, "analytics_s": 5.0},
    "quality": {"fps": 25, "max_points": 100000, "trail": 40, "effects": True, "analytics_s": 2.0},
}
ORDER = ["performance", "balanced", "quality"]


def _psutil():
    try:
        import psutil
        return psutil
    except Exception:
        return None


class Metrics:
    """Process CPU and memory, sampled at most once a second. Real measurements only."""

    def __init__(self):
        self.ps = _psutil()
        self.proc = self.ps.Process(os.getpid()) if self.ps else None
        self._t = 0.0
        self._cache = {"cpu_percent": None, "rss_mb": None, "system_cpu_percent": None,
                       "cores": os.cpu_count(), "available": bool(self.ps),
                       "note": "psutil is not installed: CPU and memory are not measured"}
        if self.proc:
            self.proc.cpu_percent(None)        # prime the counter; the first call always returns 0.0

    def read(self) -> dict:
        if not self.proc:
            return self._cache
        now = time.time()
        if now - self._t < 1.0:
            return self._cache
        self._t = now
        try:
            self._cache = {"cpu_percent": self.proc.cpu_percent(None) / max(1, os.cpu_count() or 1),
                           "process_cpu_percent": self.proc.cpu_percent(None),
                           "rss_mb": self.proc.memory_info().rss / 1e6,
                           "system_cpu_percent": self.ps.cpu_percent(None),
                           "cores": os.cpu_count(), "available": True, "note": ""}
        except Exception as e:                  # a dead or inaccessible process must not break the status
            self._cache = dict(self._cache, available=False, note=f"{type(e).__name__}: {e}")
        return self._cache


class Optimizer:
    """Resolves the configured profile (including AUTO) into the visualization budget sent to the UI."""

    def __init__(self):
        self.metrics = Metrics()
        self.auto_choice = "balanced"
        self._last_change = 0.0
        self.reason = "starting"

    def _auto(self, proc_ms: float | None, dropped_rate: float, cpu: float | None, now: float) -> str:
        """Step one profile at a time, at most every 5 s, so the picture does not oscillate."""
        if now - self._last_change < 5.0:
            return self.auto_choice
        i = ORDER.index(self.auto_choice)
        heavy = (proc_ms or 0) > 60 or dropped_rate > 0.5 or (cpu is not None and cpu > 75)
        light = (proc_ms or 0) < 25 and dropped_rate == 0 and (cpu is None or cpu < 45)
        new = ORDER[max(0, i - 1)] if heavy else ORDER[min(len(ORDER) - 1, i + 1)] if light else self.auto_choice
        if new != self.auto_choice:
            self._last_change = now
            self.reason = ("load high: " if heavy else "load low: ") + \
                          f"proc {proc_ms or 0:.0f} ms, dropped {dropped_rate:.2f}/s" + \
                          (f", cpu {cpu:.0f}%" if cpu is not None else "")
            self.auto_choice = new
        return self.auto_choice

    def state(self, cfg: dict, proc_ms: float | None, dropped_rate: float, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        m = self.metrics.read()
        want = cfg["opt_profile"]
        name = self._auto(proc_ms, dropped_rate, m.get("cpu_percent"), now) if want == "auto" else want
        if name not in PROFILES:
            name = "balanced"
        budget = PROFILES[name]
        return {
            "profile": want, "effective": name, "auto": want == "auto",
            "auto_reason": self.reason if want == "auto" else "",
            "budget": budget,
            "metrics": {**m, "proc_ms": proc_ms, "dropped_per_s": dropped_rate},
            "note": "Optimization changes the picture and optional analytics only. Acquisition, detection, "
                    "tracking and alerts always run at full rate.",
            "analytics_reduced": budget["analytics_s"] > PROFILES["quality"]["analytics_s"],
        }
