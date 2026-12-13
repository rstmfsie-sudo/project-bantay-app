"""Glue: acquisition thread -> bounded queue -> processing thread -> latest frame for WebSockets.

The serial reader only enqueues; if processing falls behind, the oldest scan is dropped (counted),
so acquisition is never blocked by processing or visualization.
"""
from __future__ import annotations

import json
import logging
import math
import queue
import threading
import time
from pathlib import Path

from . import calibration
from . import alerting
from .alerting import AlertState
from .classify import ML_FEATURES, MLClassifier, feature_vector, rule_classify
from .config import DATA, DEFAULTS, Config
from . import indicators
from . import motion
from .motion import MotionTracker
from . import motionnet
from .motionnet import MotionNet
from .optimize import Optimizer
from .db import DB
from .pointnet import PointNetClassifier
from .rangefinders import SENSORS, RangefinderLink
from . import rangefinders
from . import twin
from .twin import SimulationThread
from . import vehicle
from .fusion import fuse
from . import fusion
from . import timing
from .processing import Background, process
from .tracking import Tracker
from .ydlidar import LidarDriver, Scan

log = logging.getLogger("bantay.engine")
SENSOR_NAMES = {pos: name for name, pos in SENSORS.values()}   # {"R": "TF-Luna Right", ...}


class Engine:
    def __init__(self):
        self.cfg = Config()
        self.db = DB()
        self.bg = Background()
        self.tracker = Tracker()
        self.ml = MLClassifier()
        self.nn = PointNetClassifier()
        self.ml_job = {"running": False, "progress": 0.0, "message": "idle", "results": {}}
        self.motion_job = {"running": False, "progress": 0.0, "message": "idle", "phase": "idle",
                           "result": None}
        self.cal_job = {"running": False, "progress": 0.0, "message": "idle", "raw": [], "n": 0}
        self.ident_job = {"running": False, "progress": 0.0, "message": "idle", "sensors": {}, "changed": None}
        self.motion = MotionTracker()      # closing speed per range finder beam
        self.track_hist: dict[int, list] = {}
        self.motionnet = MotionNet()       # optional PyTorch movement model; off unless enabled in config
        self.opt = Optimizer()
        self._dropped_mark = (0, time.time())    # for the dropped-scans-per-second rate
        if self.cfg.get()["classifier"] == "twin":        # the separate twin model became Random Forest data="twin"
            self.cfg.update({"classifier": "ml"})
        self.q: queue.Queue[Scan] = queue.Queue(maxsize=3)
        self.dropped = 0
        self.started = time.time()
        self.frame: dict | None = None
        self.seq = 0
        self.proc_ms = None
        self.counts = {"objects": 0, "classified": 0, "unknown": 0}
        self._counted: dict[int, str] = {}
        # label & follow: track_id -> [label, last_capture_t, n_captured]
        self.follow: dict[int, list] = {}
        self.reset_tracking = False   # set by replay seek; applied on the processing thread
        self.closing_in: float | None = None   # countdown shown in the UI before auto-exit
        self._was_sim = False
        self.on_exit = None                    # set by the desktop app to close its window
        self._rec_file = None
        self.replay = ReplayThread(self)
        self.sim = SimulationThread(self)
        self.driver = LidarDriver(self.cfg.get, self.on_scan)
        self.rf = RangefinderLink(self.cfg.get)
        # A scan relayed through the Pico joins the pipeline at the same point as one read from the
        # LiDAR's own serial port, so everything downstream treats the two identically.
        self.rf.on_scan = self._on_relayed_scan
        # display feed bookkeeping: when each kind of line was last written to the Pico
        self._lcd_state_t, self._lcd_radar_t, self._lcd_page_sent = 0.0, 0.0, None
        self._cal_pushed = None            # the correction fingerprint last sent to the Pico
        self.alerts = AlertState()
        self.alert = {"L": 0, "R": 0, "S": 0, "reasons": [], "monitor": None,
                      "level": 0, "label": "SAFE", "sides": {}, "audio": {"play_seq": 0}}
        self.alert_seq = 0

    def start(self):
        if self.driver.is_alive():   # lifespan may run more than once (tests)
            return
        self.db.purge(self.cfg.get()["retention_days"])
        self.db.purge_alerts(self.cfg.get()["retention_days"])
        self.refresh_corrections()
        threading.Thread(target=self._process_loop, daemon=True, name="processing").start()
        threading.Thread(target=self._housekeeping, daemon=True, name="housekeeping").start()
        threading.Thread(target=self._unplug_watch, daemon=True, name="unplug-watch").start()
        threading.Thread(target=self._alert_loop, daemon=True, name="alerts").start()
        self.rf.start()
        self.driver.start()
        self.replay.start()
        self.sim.start()

    # ------------------------------------------------------------ acquisition side
    def _on_relayed_scan(self, scan: Scan):
        """A revolution that arrived inside the Pico's $LID lines. Dropped unless the setting is on, so
        firmware that starts relaying cannot change the live view until the researcher asks for it."""
        try:
            if not self.cfg.get().get("lidar_via_pico"):
                return
        except Exception:               # a settings read must never break acquisition
            return
        self.on_scan(scan)

    def on_scan(self, scan: Scan):
        try:
            self.q.put_nowait(scan)
        except queue.Full:
            try:
                self.q.get_nowait()
                self.dropped += 1
            except queue.Empty:
                pass
            self.q.put_nowait(scan)

    # ------------------------------------------------------------ processing side
    def _process_loop(self):
        while True:
            scan = self.q.get()
            try:
                self._process(scan)
            except Exception:
                log.exception("processing failed")

    def _record(self, scan, cfg):
        if not cfg["record"]:
            if self._rec_file:
                self._rec_file.close(); self._rec_file = None
            return
        if not self._rec_file:
            path = DATA / "recordings" / time.strftime("scan-%Y%m%d-%H%M%S.jsonl")
            self._rec_file = open(path, "a", encoding="utf-8")
        self._rec_file.write(json.dumps(scan.to_json()) + "\n")

    def _process(self, scan: Scan):
        t0 = time.perf_counter()
        cfg = self.cfg.get()
        replay = cfg["source"] == "replay"
        sim = cfg["source"] == "simulation"
        if sim != self._was_sim:            # switching to/from simulation: start tracking and background fresh
            self._was_sim, self.reset_tracking = sim, True
        if self.reset_tracking:
            self.reset_tracking = False
            self.tracker.reset()
            self.follow.clear()
            self.bg.reset()
        if not (replay or sim):
            self._record(scan, cfg)   # never re-record a replay, never record simulation
        frame, clusters = process(scan, cfg, self.bg)
        tracks = []
        geom, tfl = vehicle.sensor_geometry(cfg), self.rf.readings() if cfg["rf_enabled"] else {}
        tfl_t = self.rf.times() if cfg["rf_enabled"] else {}
        scan_period = 1.0 / scan.freq_hz if scan.freq_hz else None
        use_ml =cfg["classifier"] == "ml" and self.ml.available
        use_nn = cfg["classifier"] == "nn" and self.nn.available
        for tr in self.tracker.step(clusters, scan.t, cfg):
            d = self.tracker.describe(tr, cfg)
            # a replayed scan has no matching live beam. scan.t and rf.times() share the host clock.
            d["fusion"] = fz = None if replay else fuse(d, cfg, geom, tfl, tfl_t, scan.t, scan_period)
            d["range_fused"] = d["range"] + fz["delta_m"] if fz and fz["status"] == "confirmed" else None
            if use_nn:
                tr.category, tr.confidence, tr.method = self.nn.predict(tr.cluster["points"], feature_vector(d),
                                                                        cfg["ml_min_confidence"])
                tr.note = "network probability (uncalibrated)"
            elif use_ml:
                tr.category, tr.confidence, tr.method = self.ml.predict(d, cfg["ml_min_confidence"])
                tr.note = "model probability (uncalibrated)"
            else:
                (tr.category, tr.note), tr.confidence, tr.method = rule_classify(d), None, "rule_based"
            d.update(category=tr.category, method=tr.method, confidence=tr.confidence, note=tr.note)
            tracks.append(d)
            self._count(tr)
            if not sim:                     # simulated objects never enter the real dataset
                self._follow_capture(tr, d, scan.t, frame_source=cfg["source"])
            # history holds live sessions only: replaying a file twice must not duplicate rows
            if not (replay or sim) and scan.t - tr.last_logged >= cfg["log_interval_s"]:
                tr.last_logged = scan.t
                self.db.add_detection({
                    "ts": scan.t, "track_id": tr.id, "category": tr.category, "method": tr.method,
                    "confidence": tr.confidence,
                    "model_version": self.nn.meta["version"] if use_nn else self.ml.meta["version"] if use_ml else "rules-v1",
                    "distance": d["range"], "range_fused": d["range_fused"], "angle": d["bearing"], "x": d["x"], "y": d["y"],
                    "speed": d["speed"], "length": d["max_length"],
                    "n_points": int(d["features"]["n_points"]), "risk": d["risk"]})
        live = {tr.id for tr in self.tracker.tracks}
        self.follow = {k: v for k, v in self.follow.items() if k in live}
        # timestamped positions for the movement model, kept out of the WebSocket payload
        self.track_hist = {tr.id: tr.hist for tr in self.tracker.tracks if tr.id in live}
        self.proc_ms = (time.perf_counter() - t0) * 1000 if self.proc_ms is None \
            else 0.9 * self.proc_ms + 0.1 * (time.perf_counter() - t0) * 1000
        frame.update(t=scan.t, t_wall=time.time(), front_deg=cfg["angle_offset_deg"],   # where the sensor's front points on the plot
                     clusters=[{k: c[k] for k in ("id", "xmin", "ymin", "xmax", "ymax", "cx", "cy")}
                                         for c in clusters], tracks=tracks,
                     source="simulation" if sim else "replay" if replay else "serial",
                     replay=self.replay.state() if replay else None)
        self.frame = frame
        self.seq += 1

    def _count(self, tr):
        prev = self._counted.get(tr.id)
        if prev is None:
            self.counts["objects"] += 1
        else:
            self.counts["classified" if prev != "unknown" else "unknown"] -= 1
        self.counts["classified" if tr.category != "unknown" else "unknown"] += 1
        self._counted[tr.id] = tr.category

    def _housekeeping(self):
        while True:
            time.sleep(3600)
            self.db.purge(self.cfg.get()["retention_days"])
            self.db.purge_alerts(self.cfg.get()["retention_days"])
            self._counted = dict(list(self._counted.items())[-5000:])   # bound memory on long runs

    # ------------------------------------------------------------ machine learning
    NO_INTENSITY = [i for i, n in enumerate(ML_FEATURES) if n != "mean_intensity"]   # the twin does not model intensity

    # ------------------------------------------------------------ benchmark
    # ------------------------------------------------------------ the Pico's display
    def radar_sectors(self, frame, cfg, now, sectors=None):
        """Nearest foreground range per angular sector, in DECIMETRES, for the Pico's radar page.

        Bearings are vehicle-frame and counter-clockwise: forward 0, left +90, right -90, rear 180, the
        convention the firmware's radar_points() draws in. A sector with no measured return is sent as 0 and
        the firmware draws nothing there; nothing is interpolated and nothing is carried over from a
        neighbouring sector. Returns (step_deg, [dm, ...]), or None when the LiDAR data is not fresh - in
        which case nothing is sent at all and the display says NO HOST DATA.
        """
        pts = self.fresh_points(frame, now)
        if pts is None:
            return None
        n = max(8, min(int(sectors or cfg["lcd_radar_sectors"]), 180))
        step = 360.0 / n
        best = [0.0] * n
        for x, y, k in pts:
            if k < 1:                       # foreground only, as on screen: parked surroundings are not news
                continue
            vx, vy = vehicle.to_vehicle(x, y, cfg)
            r = math.hypot(vx, vy)
            if r <= 0.05 or r > cfg["range_max_m"]:
                continue
            i = int((math.degrees(math.atan2(vy, vx)) % 360.0) / step) % n
            if best[i] == 0.0 or r < best[i]:
                best[i] = r
        return step, [int(round(v * 10)) for v in best]

    def _push_display(self, cfg, a, now):
        """Feed the Pico's display. Best-effort and silent by design.

        Every write here is `quiet`, so an absent Pico, an old firmware or a closed port returns False
        instead of raising. The display is the last thing in the system that may be allowed to disturb
        measurement, and none of this can change a lamp, an LED or a level: the firmware computes those from
        its own TF-Luna readings.
        """
        if not cfg["lcd_enabled"] or self.rf.firmware_tuple() < (3, 0):
            return
        # Keep the Pico's own correction in step with the app's. Without this the Pico would show and
        # judge RAW centimetres on its display and lamps while the app showed corrected ones, and the two
        # would disagree the moment a calibration existed. Pushed only when it changes, so a normal cycle
        # costs nothing, and pushed first, because a wrong distance on the screen matters more than a late
        # radar frame.
        fingerprint = {}
        for pos, sid in rangefinders.POS_TO_ID.items():
            corr = self.rf.corrections.get(pos) or {}
            pts = corr.get("points") if corr.get("mode") in ("offset", "piecewise") else None
            fingerprint[sid] = tuple(tuple(pt) for pt in (pts or []))
        if fingerprint != self._cal_pushed:
            if all(self.rf.send_calibration(sid, [list(pt) for pt in pts])
                   for sid, pts in fingerprint.items()):
                self._cal_pushed = fingerprint
        want_page = int(cfg["lcd_page"])
        if want_page != self._lcd_page_sent:
            if self.rf.send_command("PAGE,%d" % want_page, min_fw=(3, 0), kind="page", quiet=True):
                self._lcd_page_sent = want_page
        if now - self._lcd_state_t >= 1.0:
            self._lcd_state_t = now
            ls = self.driver.status
            if ls.last_scan_t is None:
                lidar = 0
            elif ls.state == "scanning" and now - ls.last_scan_t <= 2:
                lidar = 1
            else:
                lidar = 2
            self.rf.send_state(lidar, len((self.frame or {}).get("tracks") or []),
                               (a.get("risk") or {}).get("overall", "UNKNOWN"), cfg["source"])
        hz = float(cfg["lcd_radar_hz"])
        if hz > 0 and now - self._lcd_radar_t >= 1.0 / hz:
            self._lcd_radar_t = now
            rad = self.radar_sectors(self.frame, cfg, now)
            if rad is not None:
                self.rf.send_radar(rad[0], rad[1])

    # ------------------------------------------------------------ dataset inspection (Phase 10)
    def dataset_inspection(self) -> dict:
        """Answer Phase 10A from the ACTUAL database rather than from memory.

        Every number below is counted now, from this machine's store. The point is that a claim about what
        can be trained has to be checked against what exists, and in this project what exists is mostly
        nothing: there are no human labels at all, so no model here has a known real-world accuracy. Saying
        that from a live count is worth more than saying it from a comment.
        """
        import collections
        import statistics

        db = self.db
        samples = db.samples()
        obs = db.observations(limit=100000)
        # detections() returns (total, rows): the total is the true row count, the rows are the page.
        det_total, det = db.detections(limit=100000)

        # ---- labels: the only thing that could make a model's score mean anything
        label_counts = collections.Counter(r["label"] for r in samples if r.get("label"))
        sessions = {(r.get("session"), r.get("track_id")) for r in samples}
        motion_labels = collections.Counter(
            r["actual_motion"] for r in obs if r.get("actual_motion"))
        target_labels = collections.Counter(
            r["actual_target"] for r in obs if r.get("actual_target"))

        # ---- temporal sequences, which a GRU needs and a single frame cannot provide
        per_track = collections.Counter()
        for r in det:
            if r.get("track_id") is not None:
                per_track[(round(float(r["ts"]) / 600), r["track_id"])] += 1
        seq_len = 8
        usable_sequences = sum(1 for n in per_track.values() if n >= seq_len)

        # ---- timestamp quality, measured rather than assumed
        ts = sorted(float(r["ts"]) for r in det if r.get("ts"))
        gaps = [b - a for a, b in zip(ts, ts[1:])] if len(ts) > 1 else []
        backwards = sum(1 for g in gaps if g < 0)

        # ---- what the sensors actually delivered, where it was recorded
        measured = [r for r in obs if r.get("measured_m") is not None]
        invalid = len(obs) - len(measured)

        models = []
        for name, holder in (("Random Forest (classifier.joblib)", self.ml),
                             ("PointNet-style network (pointnet.pt)", self.nn)):
            meta = getattr(holder, "meta", None) or {}
            models.append({"name": name, "available": bool(getattr(holder, "available", False)),
                           "training_data": meta.get("training_data"), "version": meta.get("version"),
                           "accuracy": meta.get("accuracy"),
                           "accuracy_is_real": meta.get("training_data") == "real"})
        mn = self.motion_model_state()
        models.append({"name": "Movement GRU (motionnet.pt)", "available": bool(mn.get("available")),
                       "training_data": "simulated", "version": mn.get("version"),
                       "accuracy": (mn.get("evaluation") or {}).get("accuracy"),
                       "accuracy_is_real": False})

        can_train_real = bool(label_counts) and len(sessions) >= 2
        return {
            "counted_at": time.time(),
            "store": str(DATA),
            "tables": {
                "samples": len(samples), "observations": len(obs), "detections": det_total,
                "calibration_runs": len(db.calib_runs(limit=100000)),
                "corrections": len(db.corrections()), "profiles": len(db.profiles()),
            },
            "human_labels": {
                "object_classes": dict(label_counts),
                "distinct_labelled_objects": len([x for x in sessions if x[1] is not None]),
                "movement_states": dict(motion_labels),
                "observed_targets": dict(target_labels),
                "total": sum(label_counts.values()) + sum(motion_labels.values()),
            },
            "sequences": {
                "window": seq_len,
                "tracks_seen": len(per_track),
                "tracks_long_enough": usable_sequences,
                "note": ("A movement model needs several consecutive frames of the SAME object. Tracks are "
                         "counted from the detection log, which records a track only every log_interval_s, "
                         "so this is a lower bound on what a recording could yield."),
            },
            "timestamps": {
                "rows_with_time": len(ts),
                "span_s": (ts[-1] - ts[0]) if len(ts) > 1 else 0.0,
                "median_gap_s": statistics.median(gaps) if gaps else None,
                "max_gap_s": max(gaps) if gaps else None,
                "backwards_steps": backwards,
            },
            "measurements": {
                "observations_with_a_measurement": len(measured),
                "observations_without_one": invalid,
            },
            "models_on_disk": models,
            # The verdict, stated plainly, because this is the question the brief keeps returning to.
            "can_train_on_real_labels": can_train_real,
            "verdict": (
                "There are human labels in the store, so a model trained on them would have a real-world "
                "score worth quoting. Split by session so no frame of one object appears in two subsets."
                if can_train_real else
                "There are NO human labels in this store: no object classes and no movement states. Every "
                "model in the project is therefore trained on digital-twin data, and none of their scores "
                "is a real-world figure. Nothing can honestly be reported as real accuracy until the "
                "researcher labels real objects, and no amount of further modelling changes that."),
            "how_to_change_it": [
                "Label real objects: Dataset Manager, or the Follow control on a tracked object.",
                "Record real movement: the field observations store keeps what you SAW separately from what "
                "a model guessed, which is what makes a movement label trustworthy.",
                "Run a calibration against measured distances, so the distances the labels sit on are "
                "themselves checked.",
            ],
        }

    # ------------------------------------------------------------ scripted simulation (Phase 15)
    def simulation_state(self) -> dict:
        """What the scripted simulation is doing, plus the catalogue of the three scenarios."""
        cfg = self.cfg.get()
        v = self.sim.runner.view()
        v["source"] = cfg["source"]
        # A scenario is only ever rendered while the source is Simulation, so it cannot overwrite a live
        # measurement. If the source is something else, say so rather than implying the scenario is live.
        v["rendering"] = cfg["source"] == "simulation" and v["active"]
        if v["active"] and cfg["source"] != "simulation":
            v["blocked"] = ("A scenario is loaded but the source is %s, so nothing is being rendered. "
                            "Switch the source to Simulation to run it." % cfg["source"])
        return v

    def simulation_control(self, action: str, scenario=None, speed=None) -> dict:
        """start / pause / resume / reset / restart / stop. Never touches the live sensors."""
        self.sim.runner.control(action, scenario, speed)
        return self.simulation_state()

    def lan_addresses(self, cfg=None) -> dict:
        """Where the interface can be reached, and whether it is actually listening there.

        It only READS the machine's own addresses. It does not open a port, change a firewall rule or
        configure a router: the brief forbids all three without asking, and nothing here does any of them.
        """
        cfg = cfg or self.cfg.get()
        port = int(cfg["web_port"])
        lan = bool(cfg["web_lan_enabled"])
        scheme = "https" if cfg["web_https"] else "http"
        urls = ["%s://127.0.0.1:%d" % (scheme, port)]
        hosts = []
        if lan:
            import socket
            try:
                for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                    ip = info[4][0]
                    if ip not in hosts and not ip.startswith("127."):
                        hosts.append(ip)
            except OSError:
                pass
            urls += ["%s://%s:%d" % (scheme, h, port) for h in hosts]
        return {
            "lan_enabled": lan,
            "bind": "0.0.0.0" if lan else "127.0.0.1",
            "port": port,
            "urls": urls,
            "lan_hosts": hosts,
            "restart_required": True,
            "note": ("The bind address is read when the server starts, so turning local network access on "
                     "or off takes effect after the app is restarted. Windows may also ask to allow the "
                     "app through its firewall the first time; nothing here changes a firewall rule or a "
                     "router setting."),
            "warning": ("While this is on, any device on the same network can reach the LOGIN PAGE. Over "
                        "plain HTTP the password and the session cookie travel in clear, so use it on a "
                        "network you trust." if lan else
                        "Off: the server listens on this computer only."),
        }

    def display_state(self, cfg=None) -> dict:
        """Everything the app may honestly say about the ILI9341 panel."""
        cfg = cfg or self.cfg.get()
        fw = self.rf.firmware_tuple()
        rep = self.rf.status.display
        return {
            "implemented": True,
            "controller": "ILI9341",
            "name": "2.4 inch LCD",
            "size": "320x240, 2.4 inch, landscape",
            "bus": "SPI1 at %.0f MHz, MADCTL 0x36 = 0xA0 (landscape, RGB)" % 40.0,
            # The researcher rotated the panel on the real unit on 2026-12-02. The bench run and firmware
            # 3.0 were portrait, 240x320 with MADCTL 0x08. No pin and no bus setting changed with it.
            "orientation_changed": ("Rotated to landscape in firmware 3.1 on 2026-12-02. The bench run and "
                                    "firmware 3.0 were portrait, 240x320 with MADCTL 0x08. Only the MADCTL "
                                    "byte and the two extents changed; no pin and no bus setting did."),
            # 2026-12-12: measured on the real panel, not inferred.
            "colour_order_corrected": ("The BGR bit was wrong. 3.1 first shipped MADCTL 0xA8 and the bench "
                                       "ran 0x08; both set bit 3, and this glass is RGB-wired, so red and "
                                       "blue were traded in everything drawn. A three-colour test on the "
                                       "panel on 2026-12-12 gave blue-green-red at 0xA8 and red-green-blue "
                                       "at 0xA0, so the firmware now sends 0xA0. Green is symmetric under "
                                       "that swap, which is why nobody caught it on 2026-11-29."),
            "pins": {"SCK": "GP10 (pin 14)", "MOSI": "GP11 (pin 15)", "RST": "GP12 (pin 16)",
                     "DC": "GP13 (pin 17)", "CS": "GP14 (pin 19)", "LED": "GP15 (pin 20)",
                     "VCC": "3V3(OUT) pin 36", "GND": "pin 18"},
            "touch": "not connected, so the firmware offers no touch controls",
            "pages": ["MAIN", "RADAR", "PROXIMITY", "STATUS"],
            "page_setting": int(cfg["lcd_page"]),
            "enabled": bool(cfg["lcd_enabled"]),
            "radar_hz": cfg["lcd_radar_hz"], "radar_sectors": cfg["lcd_radar_sectors"],
            "radar_resolution_deg": round(360.0 / max(1, int(cfg["lcd_radar_sectors"])), 1),
            "firmware_required": "3.1",
            "firmware_reported": self.rf.status.firmware,
            # 3.0 already speaks every command this app sends; 3.1 only changes what the panel looks like,
            # so an older Pico still works and is reported as out of date rather than as broken.
            "firmware_ok": fw >= (3, 0),
            "firmware_current": fw >= (3, 1),
            # What the FIRMWARE says about its own panel. It is not proof that anything is visible on it.
            "reported": rep,
            "sent": {k: {"lines": v[0], "last_t": v[1]} for k, v in self.rf.status.sent.items()},
            "bench_verified": ("The pins, the 40 MHz speed and the init sequence come from "
                               "firmware/bench/bantay_tft_lamp_test.py, which the researcher ran "
                               "successfully on this display. The MADCTL byte deliberately no longer "
                               "matches it, in two ways: the bench is portrait (0x08) and the firmware is "
                               "landscape, and the bench set the BGR bit, which a colour test on "
                               "2026-12-12 proved wrong for this glass. The firmware sends 0xA0."),
            # What was actually observed, and what was not. A physical test of part of the panel is not a
            # physical test of all of it.
            "verified": bool(cfg["lcd_verified"]),
            "verification": (
                "PHYSICAL BENCH TEST PASSED 2026-11-29 on firmware 3.0: the panel lit with upright, "
                "legible text, the pages rotated on their own, and all three TF-Luna sensors and both "
                "indicator lamps kept working while it was drawing. THAT RUN WAS THE PORTRAIT LAYOUT, AND "
                "ITS COLOURS WERE WRONG: it was recorded as showing correct colours, but it set the BGR "
                "bit on RGB-wired glass, so red and blue were traded throughout. A colour test on "
                "2026-12-12 found that and the firmware now sends MADCTL 0xA0. Firmware 3.1 also rotates "
                "the panel to landscape and redraws all four pages and the opening screen, and none of "
                "that has been seen on the panel yet."
                if cfg["lcd_verified"] else
                "PENDING: upload firmware/pico_rangefinders/main.py with Thonny and check that this card "
                "reports firmware 3.1 and a drawing panel."),
            "not_verified": ([] if not cfg["lcd_verified"] else
                             ["the 3.1 LANDSCAPE layout and the opening BANTAY mark, which nobody has seen "
                              "on the panel. Every field is proved by test to fit inside 320x240, which is "
                              "not the same as somebody having looked at the screen",
                              "the on-screen distances tracking the real sensors",
                              "the radar page with live host data",
                              "the panel's current and the 3.3 V headroom with everything drawing"]),
            "note": ("The Pico has no LiDAR, so the radar page shows only what the app sends it. Without a "
                     "fresh frame it says NO HOST DATA and draws nothing."),
            "buzzer": ("removed in firmware 3.0: GP15 is the display backlight. The researcher confirmed on "
                       "2026-11-29 that no buzzer is wired. Audible warnings come from this app."),
        }

    def diagnostics(self) -> dict:
        """Everything needed to see WHY two sensors disagree, with nothing reconciled for presentation.

        It answers the question the researcher actually asked: the YDLIDAR and the TF-Luna readings look
        wrong together. So it reports each sensor's raw value, its corrected value, its three timestamps, its
        age, its freshness state, where its beam points in both coordinate frames, how far apart in time it
        is from the current LiDAR revolution, and the remaining disagreement per side. Nothing here is
        averaged and nothing is hidden: if two sensors say different things, both numbers appear.
        """
        cfg, frame, now = self.cfg.get(), self.frame, time.time()
        geom = vehicle.sensor_geometry(cfg)
        views = self.rf.views(now)
        scan_t = frame.get("t") if frame else None
        ls = self.driver.status
        freq = ls.freq_measured or ls.freq_reported or None
        period = 1.0 / freq if freq else None
        sensors = []
        for v in views:
            pos = v["pos"]
            g = geom[pos]
            al = timing.align(scan_t, v["t_sensor"], cfg["fusion_max_dt_s"])
            corr = self.rf.corrections.get(pos) or {}
            # What the LiDAR sees ALONG THIS SENSOR'S OWN BEAM, from this sensor's own origin, counting
            # background points too. Without this a reader cannot tell three very different situations
            # apart: the LiDAR genuinely sees nothing there, it sees something and the two disagree, or it
            # sees it perfectly well but absorbed it into the background so the per-side value went blank.
            beam_m, beam_pts = fusion.beam_range(
                (frame or {}).get("points"), (g["x"], g["y"]), g["angle"],
                cfg["cross_beam_halfwidth_deg"], cfg["range_max_m"])
            sensors.append({
                **{k: v[k] for k in ("id", "name", "pos", "status", "freshness", "freshness_why", "m", "m_raw",
                                     "age_s", "pico_ms", "t_sensor", "t_rx", "latency_s", "seq", "seq_gaps",
                                     "uncertainty_m", "uncertainty_why", "source", "amp")},
                # The same mount expressed in both frames, because a wrong angle_offset_deg shows up here
                # first: the plot-frame beam angle is where the app thinks this sensor is looking.
                "mount_vehicle": g["mount_vehicle"], "yaw_vehicle": g["yaw_vehicle"],
                "mount_plot": [round(g["x"], 4), round(g["y"], 4)], "beam_plot_deg": round(g["angle"], 2),
                "correction": {"mode": corr.get("mode", "none"), "points": corr.get("points"),
                               "updated": corr.get("updated"), "geom": corr.get("geom")},
                "alignment": al,
                # Measured along the same beam, so this is the number that is actually comparable with
                # m / m_raw. The per-side figure in `disagreement` is the nearest FOREGROUND point in a
                # 90 degree sector, which is a different question.
                "lidar_beam_m": None if beam_m is None else round(beam_m, 3),
                "lidar_beam_points": beam_pts,
                "beam_delta_m": (None if (beam_m is None or v["m"] is None)
                                 else round(v["m"] - beam_m, 3)),
            })
        # Per-side disagreement, straight out of the same monitor the alerting uses.
        mon = vehicle.monitor(cfg, self.fresh_points(frame, now), self.rf.readings(now))
        beam_by_side = {vehicle.TFL_SIDE[s["pos"]]: s for s in sensors if s["pos"] in vehicle.TFL_SIDE}
        disagreement = {}
        for side, d in mon["sides"].items():
            a, b = d["tfl_m"], d["lidar_m"]
            disagreement[side] = {
                "tfl_m": a, "lidar_m": b,
                "delta_m": None if (a is None or b is None) else round(a - b, 4),
                "within_tol": None if (a is None or b is None) else abs(a - b) <= cfg["fusion_tol_m"],
                "valid": d["valid"], "nearest_m": d["nearest_m"], "source": d["source"],
                "why": ("both sensors reported" if (a is not None and b is not None) else
                        "only the TF-Luna reported" if a is not None else
                        "only the LiDAR reported" if b is not None else
                        "neither sensor reported: this side is NOT a measured clear road"),
            }
            # The three reasons a side can have a TF-Luna reading and no LiDAR one are completely
            # different problems, and the per-side number alone cannot tell them apart.
            bm = (beam_by_side.get(side) or {}).get("lidar_beam_m")
            if a is not None and b is None:
                if bm is not None:
                    disagreement[side]["explain"] = (
                        "The LiDAR DOES see something at %.2f m along this sensor's own beam, but it is not "
                        "reported for this side. Almost always the background model: anything still for "
                        "%.0f s is absorbed and stops counting as foreground, while a TF-Luna has no "
                        "background model and keeps measuring it. Turn the background model off for a "
                        "comparison, or move the target." % (bm, cfg["background_absorb_s"]))
                else:
                    disagreement[side]["explain"] = (
                        "The LiDAR sees nothing along this sensor's beam at all. Either the target does not "
                        "cross the LiDAR's single scan plane at %.2f m, or the sensor's mounting values are "
                        "wrong so the beam is being cast in the wrong direction." % cfg["mount_height_m"])
            elif a is not None and b is not None and abs(a - b) > cfg["fusion_tol_m"]:
                disagreement[side]["explain"] = (
                    "Both report but they differ by %.2f m. Compare `lidar_beam_m` instead: the per-side "
                    "LiDAR figure is the nearest FOREGROUND point in a 90 degree sector, which can be a "
                    "different object entirely. If the beam figures agree and these do not, that is what "
                    "happened. If the beam figures also differ, the mounting geometry is the next suspect - "
                    "it is %s." % (abs(a - b),
                                   "MEASURED" if cfg.get("geometry_calibrated") else "still UNCALIBRATED"))
        return {
            "t": now,
            "clock": self.rf.clock.view(),
            "frames": {
                "vehicle": "origin at the vehicle centre, x forward, y to the LEFT, angles CCW from forward",
                "plot": "the LiDAR at the origin; the vehicle's forward axis points along angle_offset_deg",
                "angle_offset_deg": cfg["angle_offset_deg"],
                "geometry_calibrated": cfg.get("geometry_calibrated", False),
                "geometry_note": (
                    "Measured on the vehicle." if cfg.get("geometry_calibrated") else
                    "UNCALIBRATED: the sensor positions, yaws and the vehicle size are defaults, not "
                    "measurements. Both sensors are converted to a clearance from the vehicle body using "
                    "these numbers, so any error in them appears as a disagreement between the sensors. "
                    "Measure them and tick 'I measured these on the real vehicle' before trusting a "
                    "comparison."),
                "bearings": {"forward": 0, "left": 90, "right": -90, "rear": 180},
            },
            "lidar": {
                "scan_t": scan_t, "scan_age_s": None if scan_t is None else round(now - scan_t, 3),
                "freq_hz": freq, "revolution_s": period,
                "points": len((frame or {}).get("points") or []),
                "state": ls.state, "scans": ls.scans,
                # Scan.t is when the revolution finished, so a point from the start of the sweep is this
                # much older. Per-point sweep times are not implemented.
                "timestamp_uncertainty_s": period,
                "timestamp_note": "Scan.t is the completion time of the revolution, not of each point",
            },
            "alignment": {"max_dt_s": cfg["fusion_max_dt_s"],
                          "note": "beyond max_dt_s the two sensors are not compared at all; nothing is "
                                  "interpolated, because interpolating a distance would invent a reading"},
            "freshness_thresholds": {"current_s": cfg["fresh_current_s"], "stale_s": cfg["fresh_stale_s"],
                                     "states": list(timing.FRESHNESS)},
            "sensors": sensors,
            "disagreement": disagreement,
            "rates": {"tfl_hz": self.rf.status.rate_hz, "lidar_hz": freq,
                      "lines_ok": self.rf.status.lines_ok, "lines_bad": self.rf.status.lines_bad},
            "source": cfg["source"],
            "simulated": cfg["source"] == "simulation",
        }

    def benchmark(self, cycles: int = 200) -> dict:
        """MEASURE the hot paths, so an optimization can be judged instead of asserted.

        It times the real functions on the data currently in memory. Acquisition is untouched: this only
        runs the computation again on the latest frame. Every number is measured here and now on this
        machine; none of it is a claim about other hardware.
        """
        cycles = max(10, min(int(cycles), 2000))
        cfg, frame = self.cfg.get(), self.frame
        tfl = self.rf.readings()
        out = {}

        def timeit(name, fn):
            t0 = time.perf_counter()
            for _ in range(cycles):
                fn()
            ms = (time.perf_counter() - t0) * 1000.0 / cycles
            out[name] = round(ms, 4)

        probe = motion.MotionTracker()
        timeit("monitor_ms", lambda: vehicle.monitor(cfg, self.fresh_points(frame, time.time()), tfl))
        timeit("closing_speed_ms", lambda: probe.update(tfl, time.time(), cfg))
        probe_alerts = AlertState()
        mon = vehicle.monitor(cfg, self.fresh_points(frame, time.time()), tfl)
        timeit("alert_cycle_ms", lambda: probe_alerts.update(mon, {}, cfg, time.time(), {}))
        timeit("indicator_plan_ms", lambda: indicators.plan(probe_alerts.sides and
                                                            {k: v.view() for k, v in probe_alerts.sides.items()},
                                                            int(time.time() * 1000), cfg))
        if self.motionnet.available():
            h = next(iter(self.track_hist.values()), None)
            if h and len(h) >= motionnet.SEQ_LEN:
                timeit("motion_model_ms", lambda: self.motionnet.predict(h, cfg))
            else:
                out["motion_model_ms"] = None
                out["motion_model_note"] = "no tracked object with enough history to time"
        else:
            out["motion_model_ms"] = None
            out["motion_model_note"] = f"movement model not available ({self.motionnet.status})"
        m = self.opt.metrics.read()
        return {"cycles": cycles, "measured": out, "process": m,
                "scan_processing_ms": None if self.proc_ms is None else round(self.proc_ms, 3),
                "dropped_scans": self.dropped,
                "note": "Measured on this machine, on the data in memory at the time of the call. The "
                        "alert cycle runs at 10 Hz and the scan pipeline at the sensor's own rate, so a "
                        "figure below about 100 ms means the path is not a bottleneck here."}

    # ------------------------------------------------------------ field observations
    OBS_QUALITY = ("good", "usable", "poor", "unusable")
    OBS_MOTION = ("STATIONARY", "APPROACHING", "RECEDING", "PASSING", "PARALLEL", "CROSSING", "UNKNOWN")

    def capture_observation(self, side: str, human: dict) -> dict:
        """Record what the sensors measured RIGHT NOW together with what the researcher says they saw.

        The measured and derived columns are filled from the live alert record; the researcher's own
        answers go in the actual_* columns, and a model's guess in the model_* columns. Nothing is mixed:
        a model prediction is never stored as ground truth.
        """
        if side not in alerting.SIDES:
            raise ValueError(f"side must be one of {alerting.SIDES}")
        q = human.get("quality") or "usable"
        if q not in self.OBS_QUALITY:
            raise ValueError(f"quality must be one of {self.OBS_QUALITY}")
        am = human.get("actual_motion")
        if am and am not in self.OBS_MOTION:
            raise ValueError(f"actual_motion must be one of {self.OBS_MOTION}")
        a = self.alert or {}
        sd = ((a.get("sides") or {}).get(side)) or {}
        risk = (((a.get("risk") or {}).get("sides") or {}).get(side)) or {}
        pos = alerting.SIDE_SENSOR.get(side)
        rate = (((a.get("motion") or {}).get("sensors") or {}).get(pos)) or {}
        raw = self.rf.raw_readings().get(pos) if pos else None
        mon_side = ((a.get("monitor") or {}).get("sides") or {}).get(side) or {}
        model = risk.get("model") or {}
        row = {
            "ts": time.time(), "sensor": pos, "side": side,
            "measured_m": sd.get("nearest_m"), "measured_raw_m": raw,
            "measured_prev_m": rate.get("prev_m"), "measured_source": mon_side.get("source"),
            "derived_closing_mps": risk.get("closing_mps"), "derived_motion": risk.get("motion"),
            "derived_risk": risk.get("risk"), "derived_level": sd.get("level"),
            "derived_ttc_s": risk.get("ttc_s"), "track_id": risk.get("track_id"),
            "actual_target": human.get("actual_target"), "actual_motion": am,
            "actual_distance_m": human.get("actual_distance_m"),
            "actual_behaviour": human.get("actual_behaviour"),
            "model_category": risk.get("category"), "model_method": risk.get("class_method"),
            "model_confidence": risk.get("confidence"), "model_motion": model.get("state"),
            "model_version": self.motionnet.meta.get("version") if model else None,
            "environment": human.get("environment"), "lighting": human.get("lighting"),
            "weather": human.get("weather"), "quality": q, "notes": human.get("notes"),
            "snapshot": {"sides": a.get("sides"), "risk": a.get("risk"),
                         "motion": (a.get("motion") or {}).get("sensors"),
                         "traffic": a.get("traffic"), "thresholds": a.get("thresholds")},
        }
        oid = self.db.add_observation(row)
        return {"id": oid, **{k: v for k, v in row.items() if k != "snapshot"}}

    # ------------------------------------------------------------ movement model
    def motion_model_state(self) -> dict:
        cfg = self.cfg.get()
        st = self.motionnet.state()
        st["enabled"] = bool(cfg["motion_model_enabled"])
        st["used_for"] = ("fills in a movement state the deterministic estimator reports as UNCERTAIN; "
                          "it never changes a measured distance, a level, or a CRITICAL warning")
        st["job"] = {k: v for k, v in self.motion_job.items()}
        return st

    def start_motion_training(self, height: float, per_class: int, epochs: int) -> dict:
        """Generate simulated movement sequences and train the GRU. Simulated data only: there are no real
        movement labels in the database, and the model is recorded as ml_synthetic / EXPERIMENTAL."""
        if not motionnet.installed():
            raise ValueError("PyTorch is not installed: install it to train the movement model")
        if self.motion_job.get("running"):
            raise ValueError("A movement-model training run is already going")
        if not 0.1 <= height <= 1.8 or not 5 <= per_class <= 200 or not 5 <= epochs <= 400:
            raise ValueError("height 0.1-1.8 m, 5-200 objects per class, 5-400 epochs")
        self.motion_job = {"running": True, "progress": 0.0, "message": "generating simulated movement",
                           "phase": "generate", "result": None}
        threading.Thread(target=self._motion_job, args=(height, per_class, epochs),
                         daemon=True, name="motion-train").start()
        return self.motion_job

    def _motion_job(self, height, per_class, epochs):
        j = self.motion_job
        try:
            cfg = self.cfg.get()
            data = motionnet.generate_sequences(height, per_class, seed=0,
                                                progress=lambda f: j.update(progress=0.5 * f))
            j.update(phase="train", message=f"{len(data['y'])} simulated windows, training")
            res = self.motionnet.train(data, cfg, epochs=epochs, seed=0,
                                       progress=lambda f: j.update(progress=0.5 + 0.5 * f))
            j.update(running=False, progress=1.0, result=res, phase="done",
                     message=f"{res['status']} model {res['version']}")
        except Exception as e:
            log.exception("movement model training failed")
            j.update(running=False, message=f"failed: {e}", phase="failed")

    def start_ml_job(self, data: str, models: list, height: float, per_class: int, activate: bool):
        if self.ml_job.get("running"):
            raise ValueError("Training is already running")
        self.ml_job = {"running": True, "progress": 0.0, "message": "starting", "data": data, "results": {}}
        threading.Thread(target=self._ml_job, args=(data, models, height, per_class, activate),
                         daemon=True, name="ml-training").start()
        return self.ml_job

    def _ml_job(self, data, models, height, per_class, activate):
        j = self.ml_job
        try:
            X, y, g, P, real = [], [], [], [], []
            if data in ("twin", "both"):
                m = twin.dataset_meta()
                if not m or abs(m["mount_height_m"] - height) > 1e-6 or m["objects_requested_per_class"] != per_class:
                    j["message"] = "simulating the digital twin dataset"
                    twin.build_dataset(height, per_class, progress=lambda f: j.update(progress=0.4 * f))
                ds = twin.load_dataset()
                X += ds["X"]; y += ds["y"]; g += ds["groups"]; P += ds["points"]; real += [False] * len(ds["y"])
            if data in ("real", "both"):
                s = [x for x in self.db.samples() if x["label"] != "unknown" and all(k in x["features"] for k in ML_FEATURES)]
                X += [[x["features"][k] for k in ML_FEATURES] for x in s]
                y += [x["label"] for x in s]; g += [x["object"] for x in s]; P += [x["points"] for x in s]
                real += [True] * len(s)
            if not y:
                raise ValueError("no training data yet: label real objects, or use the digital twin")
            cols = None if data == "real" else self.NO_INTENSITY
            res = {}
            if "rf" in models:
                j.update(message="training the Random Forest", progress=0.42)
                try:
                    res["rf"] = self.ml.train(X, y, g, cols=cols, real=real, data=data)
                except ValueError as e:
                    res["rf"] = {"error": str(e)}
            if "nn" in models:
                if not self.nn.installed:
                    res["nn"] = {"error": "PyTorch is not installed"}
                else:
                    j.update(message="training the neural network (a few minutes on the CPU)", progress=0.5)
                    try:
                        res["nn"] = self.nn.train(P, X, y, g, cols=cols, real=real, data=data,
                                                  progress=lambda f: j.update(progress=0.5 + 0.48 * f))
                    except ValueError as e:
                        res["nn"] = {"error": str(e)}
            # judge on real objects whenever they took part, otherwise on (simulated) grouped CV
            score = lambda m: (m.get("real_cv") or {}).get("accuracy", m.get("cv_accuracy", -1))
            ok = {k: m for k, m in res.items() if "error" not in m}
            best = max(ok, key=lambda k: score(ok[k])) if ok else None
            if activate and best:
                self.cfg.update({"classifier": "ml" if best == "rf" else "nn"})
            summary = {k: ({"error": m["error"]} if "error" in m else
                           {"version": m["version"], "cv_accuracy": m["cv_accuracy"], "real_cv": m.get("real_cv")})
                       for k, m in res.items()}
            name = {"rf": "Random Forest", "nn": "neural network"}.get(best)
            j.update(running=False, progress=1.0, results=summary, best=best,
                     message=(f"done: now using the {name}" if activate and best else "done") if best else
                     "nothing trained: " + "; ".join(m["error"] for m in res.values() if "error" in m))
        except Exception as e:
            log.exception("training failed")
            j.update(running=False, message=f"failed: {e}")

    # ------------------------------------------------------------ alerts
    TRACK_LEVEL = {"CLEAR": 0, "CAUTION": 1, "WARNING": 2}   # time-to-collision risk of tracked objects

    def fresh_points(self, frame, now):
        """LiDAR points only if the frame is fresh; stale scans never drive warnings."""
        return frame["points"] if frame and now - frame.get("t_wall", 0) < 1.5 else None

    RISK_ORDER = {"CLEAR": 0, "CAUTION": 1, "WARNING": 2}

    def side_context(self, mon, rates, tmotion, frame) -> dict:
        """Per-side CONTEXT for the risk and Traffic Mode outputs: movement, class and track, kept apart
        from the measured level. A range finder contributes a radial range rate only; an object class and a
        2-D motion state can come only from a tracked LiDAR cluster, and stay None when there is none."""
        out = {}
        for side in alerting.SIDES:
            pos = alerting.SIDE_SENSOR.get(side)
            r = (rates or {}).get(pos) if pos else None
            ctx = {"motion": (r or {}).get("state") or alerting.RISK_UNKNOWN,
                   "closing_mps": (r or {}).get("closing_mps"),
                   "closing_unavailable": (r or {}).get("unavailable"),
                   "prev_m": (r or {}).get("prev_m"),
                   "ttc_s": None, "path_conflict": False,
                   "category": None, "class_method": None, "confidence": None, "track_id": None}
            if r is not None and r.get("closing_mps") is not None:
                ctx["ttc_s"] = motion.ttc((mon["sides"][side] or {}).get("nearest_m"),
                                          r["closing_mps"], self.cfg.get())
            out[side] = ctx
        # the most urgent tracked object per side adds its class, 2-D motion and path conflict
        best = {}
        for tid, m in (tmotion or {}).items():
            side = m.get("side")
            if side is None:
                continue
            score = (1 if m.get("path_conflict") else 0, m.get("closing_mps") or 0.0)
            if side not in best or score > best[side][0]:
                best[side] = (score, tid, m)
        tracks = {t["id"]: t for t in (frame or {}).get("tracks", [])}
        for side, (_score, tid, m) in best.items():
            t = tracks.get(tid, {})
            ctx = out[side]
            ctx["track_id"] = tid
            ctx["category"], ctx["class_method"] = t.get("category"), t.get("method")
            ctx["confidence"] = t.get("confidence")
            ctx["path_conflict"] = bool(m.get("path_conflict"))
            if m.get("ttc_s") is not None:
                ctx["ttc_s"] = m["ttc_s"]
            # a 2-D track knows more about movement than one beam: prefer it when the beam has no estimate
            if ctx["closing_mps"] is None and m.get("closing_mps") is not None:
                ctx["closing_mps"], ctx["motion"] = m["closing_mps"], m["state"]
            elif m.get("state") not in (None, alerting.RISK_UNKNOWN, motion.MOTION_UNCERTAIN) \
                    and ctx["motion"] in (alerting.RISK_UNKNOWN, motion.MOTION_UNCERTAIN):
                ctx["motion"] = m["state"]
            ctx["track_motion"] = m.get("state")
            ctx["model"] = None
            # HYBRID SAFETY: the model is consulted only where the deterministic estimate is UNCERTAIN, and
            # its answer is written into the CONTEXT only. It can raise attention through alerting.risk_for
            # and can never change a measured distance, a measured level or a CRITICAL warning.
            if self.cfg.get()["motion_model_enabled"] and self.motionnet.available()                     and ctx["motion"] in (alerting.RISK_UNKNOWN, motion.MOTION_UNCERTAIN):
                try:
                    pred = self.motionnet.predict(self.track_hist.get(tid), self.cfg.get())
                except Exception:
                    log.exception("movement model inference failed")   # never breaks the alert cycle
                    pred = None
                if pred:
                    ctx["model"] = pred
                    if pred["state"] != motion.MOTION_UNCERTAIN:
                        ctx["motion"], ctx["motion_source"] = pred["state"], "model"
        return out

    def compute_alert(self, cfg, frame, tfl_readings, now):
        """Vehicle obstacle monitoring: measure (vehicle.monitor), then classify with hysteresis and
        temporal filtering (alerting.AlertState). A closing tracked object can only RAISE a side's level.
        Returns the alert record the UI and the audio scheduler consume."""
        mon = vehicle.monitor(cfg, self.fresh_points(frame, now), tfl_readings or {})
        # Closing speed per range finder beam, from the SAME distances the app reports. It is a radial range
        # rate and may be unavailable; it never changes a measured distance or a level by itself.
        rates = self.motion.update(tfl_readings or {}, now, cfg)
        floor, extra, tmotion = {}, [], {}
        if frame and now - frame.get("t_wall", 0) < 1.5:
            for t in frame.get("tracks", []):
                vx, vy = vehicle.to_vehicle(t["x"], t["y"], cfg)
                side = vehicle.sector(vx, vy)
                m = None
                if t.get("speed") is not None:
                    # the tracker reports a velocity only after speed_min_frames updates
                    tvx, tvy = vehicle.velocity_to_vehicle(t.get("vx", 0.0), t.get("vy", 0.0), cfg)
                    m = motion.track_motion(vx, vy, tvx, tvy, True, cfg)
                    m["path_conflict"] = motion.path_conflict(vx, vy, tvx, tvy, cfg)
                else:
                    m = {"state": motion.MOTION_UNCERTAIN, "closing_mps": None, "tangential_mps": None,
                         "unavailable": motion.TOO_FEW, "ttc_s": None, "path_conflict": False}
                m["side"] = side
                tmotion[t["id"]] = m
                lvl = self.TRACK_LEVEL[t["risk"]]
                if not lvl:
                    continue
                floor[side] = max(floor.get(side, 0), lvl)
                extra.append(f"{t['category']} #{t['id']} closing, {side}")
        a = self.alerts.update(mon, floor, cfg, now, self.side_context(mon, rates, tmotion, frame))
        a["reasons"] = (a["reasons"] + extra)[:4]
        a["motion"] = {"sensors": rates, "tracks": tmotion}
        # What the two 22 mm lamps SHOULD show. The Pico drives the pins from its own sensors; this is the
        # app's view of the same intent and never evidence that a lamp is lit.
        a["indicators"] = indicators.plan(a["sides"], int(now * 1000), cfg)
        return a

    def _alert_loop(self):
        """Vehicle monitoring at 10 Hz, independent of the UI and of the optimization profile. Must never
        stop: an exception is logged and the next cycle runs.

        The Pico drives its own LEDs and indicator lamps from its own sensors, so warnings survive the PC
        being unplugged. What the app writes back is display data only, and it is written best-effort: see
        _push_display.
        """
        while True:
            time.sleep(0.1)
            try:
                cfg, now = self.cfg.get(), time.time()
                a = self.compute_alert(cfg, self.frame, self.rf.readings(now), now)
                if (a["L"], a["R"], a["S"]) != (self.alert["L"], self.alert["R"], self.alert["S"]) \
                        or a["audio"]["play_seq"] != self.alert.get("audio", {}).get("play_seq"):
                    self.alert_seq += 1
                if a["S"] != self.alert["S"]:
                    self.db.add_alert(now, a)
                self.alert = a
                try:
                    self._push_display(cfg, a, now)
                except Exception:               # the screen is never allowed to break monitoring
                    log.debug("display feed failed", exc_info=True)
            except Exception:
                log.exception("vehicle monitoring cycle failed")
                time.sleep(1)

    # ------------------------------------------------------------ calibration
    def refresh_corrections(self):
        """Reload the stored correction models into the live TF-Luna link (no restart needed)."""
        self.rf.corrections = self.db.corrections()
        return self.rf.corrections

    def calibration_status(self, cfg=None) -> dict:
        """Per-sensor calibration state: runs, active correction, status and why."""
        cfg = cfg or self.cfg.get()
        corr = self.db.corrections()
        out = {}
        for pos in ("L", "R", "B"):
            runs = self.db.calib_runs(sensor=pos, limit=200)
            out[pos] = {"sensor": pos, "name": SENSOR_NAMES[pos], "correction": corr.get(pos),
                        "runs": len(runs), "last_run": runs[0] if runs else None,
                        "geometry": {k: cfg[f"tfl_{pos}_{k}"] for k in ("x_m", "y_m", "yaw_deg")},
                        **calibration.status(runs, corr.get(pos), calibration.geometry_fingerprint(cfg, pos))}
        return out

    def start_calibration(self, sensor: str, reference_m: float | None, duration_s: float, kind: str,
                          meta: dict) -> dict:
        """Collect RAW readings of one TF-Luna for `duration_s`, then store the run with its statistics.

        Raw readings are kept in full. Acquisition keeps running: this only samples what already arrives.
        """
        if sensor not in ("L", "R", "B"):
            raise ValueError("sensor must be L, R or B")
        if kind == "cross" and self.cfg.get()["source"] == "replay":
            raise ValueError("a cross-sensor check needs live sensors: a replayed scan has no matching beam")
        if self.cal_job.get("running"):
            raise ValueError("A calibration collection is already running")
        if not 1.0 <= duration_s <= 120.0:
            raise ValueError("duration must be 1-120 s")
        self.cal_job = {"running": True, "sensor": sensor, "kind": kind, "reference_m": reference_m,
                        "progress": 0.0, "n": 0, "raw": [], "message": "collecting", "run_id": None}
        threading.Thread(target=self._cal_job, args=(sensor, reference_m, duration_s, kind, meta),
                         daemon=True, name="calibration").start()
        return self.cal_job

    def _cal_job(self, sensor, reference_m, duration_s, kind, meta):
        j = self.cal_job
        try:
            end = time.time() + duration_s
            raw, invalid = [], 0
            cross = kind == "cross"
            lidar_raw, dts, empty = [], [], 0
            while time.time() < end:
                time.sleep(0.05)
                v = self.rf.raw_readings().get(sensor)       # RAW: a correction must never be calibrated on
                if v is None:
                    invalid += 1
                else:
                    raw.append(round(v, 4))
                if cross:
                    # The SAME direction, from the SAME origin, at the same moment: what the LiDAR would
                    # report if it looked where this TF-Luna looks. Nothing is averaged across the two.
                    cfg_now, frame = self.cfg.get(), self.frame
                    g = vehicle.sensor_geometry(cfg_now)[sensor]
                    lm, npts = fusion.beam_range((frame or {}).get("points"), (g["x"], g["y"]), g["angle"],
                                                 cfg_now["cross_beam_halfwidth_deg"], cfg_now["range_max_m"])
                    if lm is None:
                        empty += 1
                    else:
                        lidar_raw.append(round(lm, 4))
                    al = timing.align((frame or {}).get("t"), self.rf.times().get(sensor),
                                      cfg_now["fusion_max_dt_s"])
                    if al["dt_s"] is not None:
                        dts.append(al["dt_s"])
                j.update(progress=max(0.0, min(1.0, 1 - (end - time.time()) / duration_s)),
                         n=len(raw), raw=raw[-200:], invalid=invalid,
                         lidar_n=len(lidar_raw) if cross else None)
            s = calibration.summarize_run(reference_m, raw)
            corr = self.db.corrections().get(sensor)
            corrected, _ = calibration.correct(s["median_m"], corr)
            row = {"ts": time.time(), "kind": kind, "sensor": sensor, "duration_s": duration_s, "raw": raw,
                   "corrected_m": corrected, **{k: s[k] for k in
                   ("reference_m", "n", "mean_m", "median_m", "stdev_m", "min_m", "max_m", "error_m")},
                   **{k: meta.get(k) for k in
                      ("environment", "lighting", "target_material", "surface", "notes", "result")}}
            if kind == "cross":
                ls = calibration.summarize_run(reference_m, lidar_raw)
                tfl_med, lid_med = s["median_m"], ls["median_m"]
                g = vehicle.sensor_geometry(self.cfg.get())[sensor]
                row["cross"] = {
                    "lidar": ls, "lidar_empty_cycles": empty,
                    "sensor_origin_plot": [round(g["x"], 4), round(g["y"], 4)],
                    "sensor_origin_vehicle": g["mount_vehicle"],
                    "beam_plot_deg": round(g["angle"], 2), "yaw_vehicle_deg": g["yaw_vehicle"],
                    "half_width_deg": self.cfg.get()["cross_beam_halfwidth_deg"],
                    # The disagreement, kept as its own number. Neither sensor's value is adjusted.
                    "delta_m": None if (tfl_med is None or lid_med is None) else round(tfl_med - lid_med, 4),
                    "dt_mean_s": (sum(dts) / len(dts)) if dts else None,
                    "dt_max_s": max((abs(d) for d in dts), default=None),
                    "aligned": bool(dts) and max(abs(d) for d in dts) <= self.cfg.get()["fusion_max_dt_s"],
                    "note": ("A disagreement here is not automatically a sensor error: the two sensors have "
                             "different origins, fields of view and sample times, and the mounting geometry "
                             "is uncalibrated until measured."),
                }
                j.update(cross=row["cross"])
            rid = self.db.add_calib_run(row)
            j.update(running=False, progress=1.0, run_id=rid, stats=s, invalid=invalid,
                     message=("no valid reading from this sensor during the run" if not raw else
                              f"{len(raw)} readings collected"))
        except Exception as e:
            log.exception("calibration run failed")
            j.update(running=False, message=f"failed: {e}")

    # ------------------------------------------------------------ indicator lamps
    def indicator_state(self, cfg=None) -> dict:
        """Everything the app may honestly say about the two indicator lamps."""
        cfg = cfg or self.cfg.get()
        return {**indicators.summary(cfg),
                "plan": self.alert.get("indicators"),
                "pico_reported": self.rf.status.lamps,
                "firmware": self.rf.status.firmware,
                "rear_mode": cfg["ind_rear_mode"],
                "blink_ms": {"warning": cfg["ind_blink_warning_ms"], "danger": cfg["ind_blink_danger_ms"],
                             "critical": cfg["ind_blink_critical_ms"]}}

    def test_indicator(self, channel: str, on: bool) -> dict:
        """Drive ONE indicator output for a few seconds, for the physical test of that channel.

        It asks the Pico, which holds the output for TEST_HOLD_MS and then returns to measured warnings.
        It refuses while the outputs are disabled, because an unverified lamp must not be driven at all.
        """
        cfg = self.cfg.get()
        if channel != "all" and channel not in indicators.CHANNELS:
            raise ValueError(f"channel must be 'all' or one of {indicators.CHANNELS}")
        if not cfg["ind_outputs_enabled"]:
            raise ValueError("Indicator outputs are disabled. Measure the lamp current first, then enable "
                             "them in Settings and set OUTPUTS_ENABLED = True in the Pico firmware.")
        self.rf.send_command(f"TEST,{channel},{1 if on else 0}")
        return {"channel": channel, "on": bool(on), "sent": True, "holds_s": 5,
                "note": "The Pico was asked to drive this output. Whether the lamp lit is for you to see; "
                        "record the result with the Tested / Fault buttons."}

    def record_indicator_result(self, channel: str, status: str) -> dict:
        """Store the OBSERVED result of a physical indicator test. Only the researcher can set TESTED."""
        if channel not in indicators.CHANNELS:
            raise ValueError(f"channel must be one of {indicators.CHANNELS}")
        if status not in indicators.OUTPUT_STATES:
            raise ValueError(f"status must be one of {indicators.OUTPUT_STATES}")
        self.cfg.update({f"ind_status_{channel}": status})
        return self.indicator_state()

    # ------------------------------------------------------------ side identification (cover test)
    def start_identify(self, duration_s: float = 8.0, drop_m: float = 0.3) -> dict:
        """Watch the three TF-Lunas while the researcher covers ONE of them by hand.

        It reports which sensor's own reading changed, with the side label that sensor currently carries.
        That is all it can prove: whether the label is right still depends on the researcher covering the
        side they meant to cover. It only reads what already arrives and changes no reading and no setting.
        """
        if self.ident_job.get("running"):
            raise ValueError("An identification test is already running")
        if not 2.0 <= duration_s <= 60.0:
            raise ValueError("duration must be 2-60 s")
        self.ident_job = {"running": True, "progress": 0.0, "message": "cover one sensor now",
                          "sensors": {}, "changed": None, "duration_s": duration_s, "drop_m": drop_m}
        threading.Thread(target=self._identify_job, args=(duration_s, drop_m),
                         daemon=True, name="identify").start()
        return self.ident_job

    def _identify_job(self, duration_s, drop_m):
        j = self.ident_job
        try:
            samples = {pos: [] for pos in ("L", "R", "B")}
            end = time.time() + duration_s
            while time.time() < end:
                time.sleep(0.05)
                raw = self.rf.raw_readings()
                for pos in samples:
                    samples[pos].append(raw.get(pos))
                j["progress"] = max(0.0, min(1.0, 1 - (end - time.time()) / duration_s))
            out, best, best_score = {}, None, 0.0
            for pos, vals in samples.items():
                ok = [v for v in vals if v is not None]
                first = [v for v in ok[:len(ok) // 3]] or ok           # the start, before the hand arrives
                base = sorted(first)[len(first) // 2] if first else None
                low = min(ok) if ok else None
                # a covered TF-Luna reads very short, or stops giving a valid distance at all
                drop = (base - low) if (base is not None and low is not None) else None
                lost = len(ok) < len(vals) * 0.5 and len(vals) > 0
                score = (drop or 0.0) + (1e6 if lost and not ok else 0.0)
                out[pos] = {"sensor": pos, "label": SENSOR_NAMES[pos], "n": len(vals), "valid": len(ok),
                            "baseline_m": base, "min_m": low, "drop_m": drop, "lost_signal": lost}
                if (drop is not None and drop >= drop_m) or (lost and not ok):
                    if score > best_score:
                        best, best_score = pos, score
            if best is None:
                msg = ("no sensor changed by at least %.2f m: cover one sensor fully while the test runs, "
                       "and check that the Pico is connected" % drop_m)
            else:
                msg = ("%s changed the most (%s). If you covered the sensor you believe is on that side, the "
                       "label is correct; if not, the two side labels are swapped."
                       % (out[best]["label"], f"-{out[best]['drop_m']:.2f} m" if out[best]["drop_m"] else "signal lost"))
            j.update(running=False, progress=1.0, sensors=out, changed=best, message=msg)
        except Exception as e:
            log.exception("identification test failed")
            j.update(running=False, message=f"failed: {e}")

    def apply_correction(self, sensor: str, mode: str, points=None) -> dict:
        """Store a correction model for one sensor. Points default to the recorded calibration runs."""
        if mode not in calibration.MODES:
            raise ValueError(f"mode must be one of {calibration.MODES}")
        cfg = self.cfg.get()
        runs = self.db.calib_runs(kind="calibration", sensor=sensor, limit=200)
        pts = points if points is not None else calibration.build_points(runs)
        if mode != "none" and not pts:
            raise ValueError("No calibration runs with a reference distance yet: collect one first")
        self.db.set_correction(sensor, mode, pts, "applied",
                               note=f"{len(pts)} reference distance(s)",
                               geom=calibration.geometry_fingerprint(cfg, sensor))
        self.refresh_corrections()
        return self.calibration_status(cfg)[sensor]

    def clear_correction(self, sensor: str):
        self.db.delete_correction(sensor)
        self.refresh_corrections()
        return self.calibration_status()[sensor]

    # ------------------------------------------------------------ calibration profiles
    PROFILE_KEYS = [k for k in DEFAULTS if k.startswith(("alert_", "tfl_", "lidar_mount_", "vehicle_",
                                                         "prox_", "fusion_", "angle_offset", "mirror",
                                                         "range_", "dbscan_", "background_",
                                                         "min_cluster_points", "min_intensity",
                                                         "geometry_calibrated", "traffic_mode"))]

    def profile_snapshot(self, cfg=None) -> dict:
        """What a calibration profile stores: geometry, corrections, alignment, thresholds, filtering."""
        cfg = cfg or self.cfg.get()
        return {"version": 1, "settings": {k: cfg[k] for k in self.PROFILE_KEYS},
                "corrections": self.db.corrections(),
                "saved_at": time.time()}

    def apply_profile(self, data: dict) -> dict:
        """Load a profile. Unknown keys are ignored; corrections are replaced only if the profile has them."""
        settings = {k: v for k, v in (data.get("settings") or {}).items() if k in DEFAULTS}
        cfg = self.cfg.update(settings) if settings else self.cfg.get()
        for pos, c in (data.get("corrections") or {}).items():
            if pos in ("L", "R", "B") and c:
                self.db.set_correction(pos, c.get("mode", "none"), c.get("points", []),
                                       c.get("status", "applied"), c.get("note", "restored from profile"),
                                       c.get("geom", ""))
        self.refresh_corrections()
        return cfg

    def rf_frame(self):
        """TF-Luna states with their mounting geometry (plot frame), the vehicle outline, and the monitor result."""
        cfg, now = self.cfg.get(), time.time()
        geo = vehicle.sensor_geometry(cfg)
        sensors = [{**v, **geo[v["pos"]]} for v in self.rf.views(now)]
        ox, oy = vehicle.to_plot(0.0, 0.0, cfg)
        return {"state": self.rf.status.state, "sensors": sensors,
                "vehicle": {"x": ox, "y": oy, "front_deg": cfg["angle_offset_deg"], "length": cfg["vehicle_length_m"],
                            "width": cfg["vehicle_width_m"], "calibrated": cfg["geometry_calibrated"]},
                "monitor": self.alert.get("monitor"),
                "thresholds": {k: cfg[f"alert_{k}_m"] for k in ("warning", "danger", "critical")},
                "per_side": self.alert.get("thresholds")}

    def unplugged_for(self, now=None) -> float | None:
        """Seconds since a lidar that WAS scanning stopped delivering, or None (never connected / replay / fine)."""
        cfg, ls = self.cfg.get(), self.driver.status
        if cfg["source"] != "serial" or ls.last_scan_t is None:
            return None
        gone = (now or time.time()) - ls.last_scan_t
        return gone if gone > 3 else None

    def _unplug_watch(self):
        while True:
            time.sleep(1)
            cfg = self.cfg.get()
            gone = self.unplugged_for()
            if not cfg["exit_when_unplugged"] or gone is None:
                self.closing_in = None
                continue
            self.closing_in = max(0.0, cfg["unplug_grace_s"] - gone)
            if self.closing_in == 0:
                log.warning("lidar unplugged for %.0f s: shutting down", gone)
                self.shutdown()

    def shutdown(self):
        """Close files cleanly, then stop the server the same way Ctrl+C does."""
        import signal
        if self._rec_file:
            self._rec_file.close()
            self._rec_file = None
        self.driver.stop()
        if self.on_exit:
            self.on_exit()
        else:
            signal.raise_signal(signal.SIGINT)

    # ------------------------------------------------------------ dataset
    FOLLOW_EVERY_S = 0.5   # capture interval while following a labeled object
    FOLLOW_MAX = 40        # samples per object; more frames of one object add little

    def label_track(self, track_id: int, label: str, notes="", follow=False):
        frame = self.frame or {}
        if frame.get("source") == "simulation":
            raise ValueError("Simulated objects can't be labeled: only real objects go into the dataset")
        d = next((t for t in frame.get("tracks", []) if t["id"] == track_id), None)
        tr = next((t for t in self.tracker.tracks if t.id == track_id), None)
        if d is None or tr is None:
            raise KeyError("Track is no longer visible")
        # one label per physical object: relabel anything already captured for it
        self.db.relabel_object(self.started, track_id, label)
        sid = self._save_sample(tr, d, label, notes, frame.get("source", ""))
        if follow:
            self.follow[track_id] = [label, frame.get("t", time.time()), 1]   # same clock as scan.t
        return sid

    def stop_follow(self, track_id: int):
        self.follow.pop(track_id, None)

    def _save_sample(self, tr, d, label, notes, source):
        feats = dict(zip(ML_FEATURES, feature_vector(d)))
        return self.db.add_sample(label, tr.id, feats, tr.cluster["points"], notes, source, self.started)

    def _follow_capture(self, tr, d, t, frame_source):
        f = self.follow.get(tr.id)
        if not f or tr.missed or t - f[1] < self.FOLLOW_EVERY_S:
            return
        f[1] = t
        f[2] += 1
        self._save_sample(tr, d, f[0], "follow", frame_source)
        if f[2] >= self.FOLLOW_MAX:
            self.follow.pop(tr.id, None)

    def status(self) -> dict:
        from serial.tools import list_ports
        cfg = self.cfg.get()
        ls = self.driver.status
        ports = [{"device": p.device, "description": p.description, "vid": p.vid, "pid": p.pid}
                 for p in list_ports.comports()]
        pico = [p for p in ports if p["vid"] == 0x2E8A]
        now = time.time()
        n, t = self._dropped_mark
        dropped_rate = (self.dropped - n) / max(1e-6, now - t)
        if now - t > 2:
            self._dropped_mark = (self.dropped, now)
        return {
            "uptime_s": now - self.started,
            "lidar": {**ls.__dict__, "stale": ls.last_scan_t is None or now - ls.last_scan_t > 2,
                      "enabled": cfg["lidar_enabled"]},
            "pico": {"detected": bool(pico), "port": pico[0]["device"] if pico else None,
                     "role": "one shared USB serial link carrying all three TF-Luna readings"},
            "optimization": self.opt.state(cfg, self.proc_ms, dropped_rate, now),
            "calibration": self.calibration_status(cfg),
            "cal_job": {k: v for k, v in self.cal_job.items() if k != "raw"},
            "traffic_mode": cfg["traffic_mode"],
            "indicators": self.indicator_state(cfg),
            "motion_model": self.motion_model_state(),
            # Firmware 3.0 drew this panel on the bench, in PORTRAIT. 3.1 rotates it to landscape and
            # redraws every page; that has not been seen on the hardware, and display_state() says so.
            "tft": {"status": "IMPLEMENTED IN FIRMWARE 3.1 (LANDSCAPE)",
                    "implementation": "AWAITING UPLOAD TO THE PICO",
                    **self.display_state(cfg)},
            "replay": self.replay.state(),
            "ports": ports,
            "processing": {"ms": self.proc_ms, "dropped_scans": self.dropped, "queue": self.q.qsize()},
            "counts": self.counts,
            "background": {"ready": self.bg.ready, "progress": self.bg.progress, "enabled": cfg["background_enabled"],
                           "absorb_s": cfg["background_absorb_s"]},
            "ml": {"available": self.ml.available, "meta": self.ml.meta, "active": cfg["classifier"] == "ml"},
            "twin_dataset": twin.dataset_meta(),
            "ml_job": self.ml_job,
            "rangefinders": {**self.rf.status.__dict__, "sensors": self.rf.views()},
            "alert": self.alert,
            "alert_prefs": {"sound": cfg["alert_sound"], "volume": cfg["alert_volume"], "light": cfg["alert_light"],
                            "beep_ms": cfg["alert_beep_ms"]},
            "nn": {"installed": self.nn.installed, "available": self.nn.available, "meta": self.nn.meta,
                   "active": cfg["classifier"] == "nn"},
            "source": cfg["source"], "recording": cfg["record"],
            "dataset": self.db.dataset_summary(),
            "closing_in": self.closing_in,
            "following": [{"track_id": k, "label": v[0], "samples": v[2]} for k, v in self.follow.items()],
        }


class ReplayThread(threading.Thread):
    """Plays back a recorded file of genuine scans with transport controls, for labeling from recordings.
    Scans keep their RECORDED timestamps, so tracking speeds stay correct in slow motion and the clock
    shown in the UI can be matched against a video filmed at the same time. Marked REPLAY in the UI."""

    SPEEDS = (0.1, 0.25, 0.5, 1.0, 2.0)

    def __init__(self, engine: Engine):
        super().__init__(daemon=True, name="replay")
        self.engine = engine
        self.wake = threading.Event()
        self.lock = threading.Lock()
        self.file, self.lines, self.pos, self.message = None, [], 0, "idle"
        self.paused, self.speed, self.step_n = False, 1.0, 0
        self.rec_t0 = self.rec_t = None

    # ---- controls (called from API threads)
    def play(self):
        with self.lock:
            if self.lines and self.pos >= len(self.lines):
                self._seek(0)
            self.paused = False
        self.wake.set()

    def pause(self):
        self.paused = True

    def step(self, n=1):
        with self.lock:
            self.paused, self.step_n = True, max(1, int(n))
        self.wake.set()

    def seek(self, pos):
        with self.lock:
            self._seek(pos)
        self.wake.set()

    def set_speed(self, v):
        if float(v) not in self.SPEEDS:
            raise ValueError(f"speed must be one of {self.SPEEDS}")
        self.speed = float(v)

    def _seek(self, pos):
        self.pos = max(0, min(int(pos), max(len(self.lines) - 1, 0)))
        self.engine.reset_tracking = True   # tracks from the old position are meaningless after a jump

    def state(self):
        return {"file": self.file, "pos": self.pos, "total": len(self.lines), "message": self.message,
                "paused": self.paused, "speed": self.speed, "rec_t": self.rec_t, "rec_t0": self.rec_t0}

    # ---- playback loop
    def _load(self, name):
        path = DATA / "recordings" / Path(name).name   # no path traversal
        if not path.exists():
            self.file, self.lines, self.message = None, [], f"File not found: {path.name}"
            return
        self.lines = path.read_text(encoding="utf-8").splitlines()
        self.file, self.pos, self.paused, self.message = name, 0, False, "playing"
        self.rec_t0 = json.loads(self.lines[0])["t"] if self.lines else None
        self.engine.reset_tracking = True

    def run(self):
        prev_t = None
        while True:
            cfg = self.engine.cfg.get()
            if cfg["source"] != "replay" or not cfg["replay_file"]:
                self.message = "idle"
                self.wake.wait(1.0); self.wake.clear()
                continue
            if cfg["replay_file"] != self.file:
                self._load(cfg["replay_file"])
                prev_t = None
                continue
            with self.lock:
                at_end = self.pos >= len(self.lines)
                go = (not self.paused or self.step_n > 0) and not at_end
                if go:
                    scan = Scan.from_json(json.loads(self.lines[self.pos]))
                    self.pos += 1
                    self.step_n = max(0, self.step_n - 1)
            if at_end:
                self.message, self.paused = "finished", True
            if not go:
                if not at_end:
                    self.message = "paused"
                prev_t = None
                self.wake.wait(0.5); self.wake.clear()
                continue
            self.message = "playing" if not self.paused else "paused"
            if prev_t is not None and not self.paused:
                self.wake.wait(max(0.0, min(scan.t - prev_t, 1.0)) / self.speed); self.wake.clear()
            prev_t = scan.t
            self.rec_t = scan.t
            self.engine.on_scan(scan)
