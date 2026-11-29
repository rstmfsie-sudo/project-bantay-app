"""Three scripted, repeatable simulation scenarios (Phase 15).

WHAT THIS IS
    Every object below is a script: its position is a closed-form function of the scenario's own clock, so
    the same scenario at the same time always produces the same scene. That is what makes a result
    reproducible, and it is the whole difference between these and the free-running random traffic in
    `twin.SimulationThread`, which is useful for looking at the app but useless for comparing two runs.

WHAT IT IS NOT
    **SIMULATION - NOT REAL HARDWARE DATA.** Nothing here touches a sensor. The engine marks every frame
    from this path as simulated, never records it, never puts it in the dataset or in Data History, and a
    scenario can only run while `source` is "simulation", which means no live measurement exists to overwrite.

COORDINATES
    Scripts are written in the VEHICLE frame: x forward, y to the LEFT, metres, angles counter-clockwise
    from forward. The simulation frame is the vehicle frame offset by the LiDAR mount, so a script is
    converted by subtracting that mount and nothing else.

TIMELINE
    Each scenario carries named events with the scenario time they happen at. The interface shows which have
    passed, so what the app did can be read against what the scenario was doing at that moment. The events
    describe the SCRIPT; they are not claims about what the app detected.
"""
from __future__ import annotations

import math

# ---------------------------------------------------------------- scripts
# An object is a kind, a reflectivity, and waypoints [(t_s, x_m, y_m), ...] in the vehicle frame. Between
# waypoints the position is linear in time; before the first and after the last it is held, which keeps a
# standing object standing rather than drifting off.
SCENARIOS: dict[str, dict] = {
    "urban": {
        "id": "urban",
        "name": "Urban stop-and-go traffic",
        "summary": ("The vehicle is stopped. A car sits at a steady distance ahead-right, a pedestrian walks "
                    "normally along the left, and a second car comes up from behind and passes. The point is "
                    "that nothing here should nag: the distances are real and unchanging, so the app should "
                    "keep measuring and stop repeating itself."),
        "duration_s": 40.0,
        "objects": [
            {"kind": "car", "refl": 0.55, "seed": 11,
             # parked ahead and to the right, never moves
             "path": [(0.0, 4.2, -2.4), (40.0, 4.2, -2.4)]},
            {"kind": "pedestrian", "refl": 0.35, "seed": 12,
             # walks the length of the left side at about 0.6 m/s, parallel to the vehicle
             "path": [(0.0, -6.0, 1.6), (20.0, 6.0, 1.6), (40.0, 6.0, 1.6)]},
            {"kind": "motorcycle", "refl": 0.45, "seed": 13,
             # comes up from behind on the right and passes at about 4 m/s
             "path": [(0.0, -12.0, -1.8), (22.0, -12.0, -1.8), (28.0, 12.0, -1.8), (40.0, 12.0, -1.8)]},
        ],
        "events": [
            (0.0, "Vehicle stopped. Car parked ahead-right at about 2.4 m; pedestrian starting on the left."),
            (6.0, "Pedestrian is level with the vehicle, walking parallel. Expect a WARNING that stops repeating."),
            (20.0, "Pedestrian has walked clear."),
            (22.0, "A motorcycle starts closing from behind on the right."),
            (26.0, "Motorcycle passes. Expect the hold to break while it closes, then settle again."),
            (32.0, "Scene quiet again, car still parked ahead-right."),
        ],
    },
    "approach": {
        "id": "approach",
        "name": "Approaching vehicle from each side",
        "summary": ("One vehicle at a time closes on the right, then the left, then the rear, each from far "
                    "away to inside the danger threshold. Distances fall and closing speed rises, so the "
                    "warning should escalate, the correct side should be indicated, and the sound should get "
                    "more urgent without a CRITICAL ever being held back."),
        "duration_s": 45.0,
        "objects": [
            {"kind": "car", "refl": 0.6, "seed": 21,
             # closes on the RIGHT from 7 m out to 0.6 m, then stops there
             "path": [(0.0, 1.0, -7.0), (12.0, 1.0, -0.6), (45.0, 1.0, -0.6)]},
            {"kind": "car", "refl": 0.5, "seed": 22,
             # waits off-scene, then closes on the LEFT
             "path": [(0.0, 0.5, 14.0), (15.0, 0.5, 14.0), (27.0, 0.5, 0.7), (45.0, 0.5, 0.7)]},
            {"kind": "motorcycle", "refl": 0.5, "seed": 23,
             # waits, then closes from the REAR
             "path": [(0.0, -14.0, 0.0), (30.0, -14.0, 0.0), (40.0, -0.8, 0.0), (45.0, -0.8, 0.0)]},
        ],
        "events": [
            (0.0, "A car begins closing on the RIGHT from about 7 m."),
            (6.0, "Right side inside the warning threshold; closing speed about 0.5 m/s."),
            (11.0, "Right side inside the danger threshold. Expect the right lamp red and a faster sound."),
            (15.0, "A second car begins closing on the LEFT."),
            (26.0, "Left side inside the danger threshold as well. Both lamps should now be red."),
            (30.0, "A motorcycle begins closing from the REAR at about 1.3 m/s."),
            (39.0, "Rear inside the critical threshold. The rear does not drive the side lamps; expect the "
                   "display, the status LED and the sound to carry it."),
        ],
    },
    "crossing": {
        "id": "crossing",
        "name": "Pedestrian crossing and a possible path conflict",
        "summary": ("A pedestrian walks parallel to the vehicle, then turns and crosses in front of it, then "
                    "changes their mind and stops in an ambiguous place. The point is uncertainty: the app "
                    "should track them, report movement where it can measure it, show a path conflict only "
                    "while the measured velocity supports one, and say UNCERTAIN rather than guess."),
        "duration_s": 40.0,
        "objects": [
            {"kind": "pedestrian", "refl": 0.35, "seed": 31,
             # parallel on the left, then turns across the front, then stops and hesitates
             "path": [(0.0, -4.0, 2.6), (8.0, 2.0, 2.6),      # walking parallel, left side
                      (10.0, 2.6, 2.0),                        # turns towards the vehicle's path
                      (18.0, 3.0, -1.2),                       # crosses in front
                      (22.0, 3.0, -1.2),                       # stops
                      (26.0, 2.8, 0.4),                        # steps back towards the middle
                      (40.0, 2.8, 0.4)],                       # and stands there
             },
            {"kind": "car", "refl": 0.6, "seed": 32,
             # a parked car on the right the whole time, so the scene is never empty
             "path": [(0.0, 5.0, -3.0), (40.0, 5.0, -3.0)]},
        ],
        "events": [
            (0.0, "Pedestrian walking parallel on the left at about 0.8 m/s. Expect PASSING or PARALLEL."),
            (9.0, "Pedestrian turns towards the vehicle's path."),
            (12.0, "Pedestrian is crossing in front. Expect CROSSING, and a path conflict only while the "
                   "measured velocity actually points into the corridor."),
            (19.0, "Pedestrian stops in front of the vehicle. Movement becomes ambiguous."),
            (22.0, "Pedestrian steps back towards the middle. Expect UNCERTAIN rather than a prediction."),
            (28.0, "Pedestrian standing still in an awkward place; the distance is real, the intent is not "
                   "knowable."),
        ],
    },
}
ORDER = ("urban", "approach", "crossing")
ACTIONS = ("start", "pause", "resume", "reset", "restart", "stop")
SPEED_RANGE = (0.25, 4.0)


def _at(path, t: float) -> tuple[float, float]:
    """Position on a waypoint path at scenario time `t`, linear between waypoints and held at the ends."""
    if t <= path[0][0]:
        return path[0][1], path[0][2]
    for (t0, x0, y0), (t1, x1, y1) in zip(path, path[1:]):
        if t0 <= t <= t1:
            if t1 == t0:
                return x1, y1
            f = (t - t0) / (t1 - t0)
            return x0 + f * (x1 - x0), y0 + f * (y1 - y0)
    return path[-1][1], path[-1][2]


def velocity(path, t: float, dt: float = 0.05) -> tuple[float, float]:
    """The script's own velocity, by difference. Used for the heading, and for what a test may call truth."""
    x0, y0 = _at(path, max(0.0, t - dt))
    x1, y1 = _at(path, t + dt)
    span = (t + dt) - max(0.0, t - dt)
    if span <= 0:
        return 0.0, 0.0
    return (x1 - x0) / span, (y1 - y0) / span


def objects_at(scenario_id: str, t: float) -> list[dict]:
    """Every scripted object at scenario time `t`, in the VEHICLE frame.

    Deterministic: the same id and the same t always give the same list, which is what makes a run
    repeatable. `heading` follows the script's velocity, falling back to facing forward when standing still.
    """
    sc = SCENARIOS[scenario_id]
    out = []
    for i, o in enumerate(sc["objects"]):
        x, y = _at(o["path"], t)
        vx, vy = velocity(o["path"], t)
        speed = math.hypot(vx, vy)
        out.append({
            "index": i, "kind": o["kind"], "x": x, "y": y, "vx": vx, "vy": vy,
            "speed_mps": speed,
            "heading": math.atan2(vy, vx) if speed > 1e-3 else 0.0,
            "refl": o["refl"], "seed": o["seed"],
            "moving": speed > 1e-3,
        })
    return out


def events_upto(scenario_id: str, t: float) -> list[dict]:
    """The scenario's own timeline, with the ones that have happened marked.

    These describe the SCRIPT. They are not claims about what the app detected: that is the thing being
    judged against them.
    """
    return [{"t_s": ts, "text": text, "passed": t >= ts}
            for ts, text in SCENARIOS[scenario_id]["events"]]


def catalogue() -> list[dict]:
    """The three scenarios, for the interface, without their scripts."""
    return [{"id": SCENARIOS[k]["id"], "name": SCENARIOS[k]["name"], "summary": SCENARIOS[k]["summary"],
             "duration_s": SCENARIOS[k]["duration_s"], "objects": len(SCENARIOS[k]["objects"]),
             "events": len(SCENARIOS[k]["events"])} for k in ORDER]


class Runner:
    """The scenario clock: start, pause, resume, reset, restart, and a speed multiplier.

    It keeps its OWN time rather than reading the wall clock, so pausing is exact and a run at 2x speed is
    still the same scenario. `tick` is driven by the simulation thread with the real elapsed time.
    """

    def __init__(self):
        self.scenario: str | None = None
        self.running = False
        self.t = 0.0
        self.speed = 1.0
        self.finished = False
        self.started_runs = 0

    # ---------------------------------------------------------- control
    def control(self, action: str, scenario: str | None = None, speed: float | None = None) -> dict:
        if action not in ACTIONS:
            raise ValueError(f"action must be one of {', '.join(ACTIONS)}")
        if speed is not None:
            lo, hi = SPEED_RANGE
            if not lo <= float(speed) <= hi:
                raise ValueError(f"speed must be between {lo} and {hi}")
            self.speed = float(speed)
        if action in ("start", "restart"):
            sid = scenario or self.scenario or ORDER[0]
            if sid not in SCENARIOS:
                raise ValueError(f"unknown scenario: {sid}")
            self.scenario, self.t, self.running, self.finished = sid, 0.0, True, False
            self.started_runs += 1
        elif action == "pause":
            self.running = False
        elif action == "resume":
            if self.scenario is None:
                raise ValueError("No scenario is selected: start one first")
            if not self.finished:
                self.running = True
        elif action == "reset":
            self.t, self.running, self.finished = 0.0, False, False
        elif action == "stop":
            self.scenario, self.t, self.running, self.finished = None, 0.0, False, False
        return self.view()

    def tick(self, real_dt: float) -> None:
        """Advance the scenario clock by `real_dt` seconds of real time, scaled by the speed multiplier."""
        if not self.running or self.scenario is None:
            return
        self.t += max(0.0, real_dt) * self.speed
        if self.t >= SCENARIOS[self.scenario]["duration_s"]:
            self.t = SCENARIOS[self.scenario]["duration_s"]
            self.running, self.finished = False, True

    # ---------------------------------------------------------- what it is doing
    def objects(self) -> list[dict]:
        return [] if self.scenario is None else objects_at(self.scenario, self.t)

    def view(self) -> dict:
        sc = SCENARIOS.get(self.scenario or "")
        return {
            "active": self.scenario is not None,
            "scenario": self.scenario,
            "name": sc["name"] if sc else None,
            "summary": sc["summary"] if sc else None,
            "running": self.running,
            "finished": self.finished,
            "t_s": round(self.t, 2),
            "duration_s": sc["duration_s"] if sc else None,
            "progress": (self.t / sc["duration_s"]) if sc and sc["duration_s"] else 0.0,
            "speed": self.speed,
            "runs": self.started_runs,
            "objects": self.objects(),
            "timeline": events_upto(self.scenario, self.t) if sc else [],
            "catalogue": catalogue(),
            "actions": list(ACTIONS),
            "speed_range": list(SPEED_RANGE),
            "simulated": True,
            "banner": "SIMULATION - NOT REAL HARDWARE DATA",
            "note": ("Every object is scripted, so the same scenario at the same time always produces the "
                     "same scene; that is what makes a comparison between two runs meaningful. The timeline "
                     "describes what the SCRIPT is doing, not what the app detected. A scenario runs only "
                     "while the source is Simulation, so it can never overwrite a live measurement, and "
                     "nothing from it is recorded, labelled or added to Data History."),
        }
