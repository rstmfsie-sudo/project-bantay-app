"""All tunable settings in one place, persisted to data/config.json (same idea as the proposal's
configuration block: calibration never requires code changes)."""
import json
import os
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# The packaged app (PyInstaller) keeps data in %LOCALAPPDATA% so rebuilding the exe never touches it.
_default_data = Path(os.environ["LOCALAPPDATA"]) / "BANTAY LiDAR" if getattr(sys, "frozen", False) else ROOT / "data"
DATA = Path(os.environ.get("BANTAY_DATA", _default_data))   # override keeps test runs out of real data
DATA.mkdir(parents=True, exist_ok=True)
DATA.mkdir(exist_ok=True)
(DATA / "recordings").mkdir(exist_ok=True)
(DATA / "models").mkdir(exist_ok=True)
CONFIG_FILE = DATA / "config.json"

DEFAULTS = {
    # acquisition
    "source": "serial",           # serial | replay | simulation (digital twin, no LiDAR needed)
    "lidar_enabled": True,        # Hardware tab Connect/Disconnect: False releases the serial port
    "port": "auto",
    "baud": 230400,                # T-mini Plus manual / SDK Dataset.md
    # False: the LiDAR is on its own USB adapter, which is the supported architecture (docs/HARDWARE.md).
    # True: it is wired to the Pico at GP20/GP21 and relayed as $LID lines. Proven on the wire 2026-12-13
    # (329 packets, zero bad checksums, 13104 B/s) but the FIRMWARE DOES NOT SEND $LID YET, so turning
    # this on by itself shows nothing. It also costs the right TF-Luna its hardware UART.
    "lidar_via_pico": False,
    "replay_file": "",
    "record": False,               # save every raw revolution to data/recordings/*.jsonl
    # geometry: the sensor reports clockwise angles; set mounting yaw so 0 deg points where you want
    # 90 is the value the researcher confirmed on this unit: it makes the sensor's front point up the plot,
    # which is also what lines the vehicle frame (x forward, y left) up with the physical vehicle. A wrong
    # value here rotates every scan point onto the wrong side, so a TF-Luna beam compared against the LiDAR
    # lands on nothing. Re-measure it if the LiDAR is ever remounted.
    "angle_offset_deg": 90.0,
    "mirror": True,                # True: convert clockwise sensor angles to the math (counter-clockwise) convention
    # filtering
    "range_min_m": 0.05,
    "range_max_m": 12.0,
    "drop_flagged": True,          # drop flag 2 (specular) and 3 (ambient light) points, manual 3.1.3
    "min_intensity": 0,
    "background_enabled": True,
    "background_margin_m": 0.25,
    "background_absorb_s": 30.0,   # something still for this long becomes background (parked car)   # a point must be this much nearer than the background to be foreground
    # clustering (DBSCAN)
    "dbscan_eps_m": 0.30,          # must exceed leg / wheel gaps so one person or bike stays one object
    "dbscan_min_samples": 4,
    "min_cluster_points": 4,
    # classification
    "classifier": "rules",         # rules | ml
    "ml_min_confidence": 0.6,      # below this the ML result becomes Unknown
    # tracking
    "track_gate_m": 1.0,
    "track_max_speed_mps": 20.0,   # fastest object to expect (sets the search radius for new tracks)
    "track_max_missed": 5,
    "track_confirm_hits": 3,
    "speed_min_frames": 6,         # do not show speed before this many updates
    # alert zones, carried over from the BANTAY proposal (Z1/Z2 and TTC thresholds)
    "zone_warning_m": 2.0,
    "zone_caution_m": 4.0,
    "ttc_warning_s": 1.5,
    "ttc_caution_s": 3.0,
    # three TF-Luna sensors on the Pico W (separate USB serial device from the LiDAR)
    "rf_enabled": True,
    "rf_port": "auto",
    # VEHICLE GEOMETRY - vehicle frame: origin at the vehicle centre, x forward, y LEFT, yaw CCW from forward.
    # All values below are UNCALIBRATED defaults for a typical motorcycle until measured on the real vehicle.
    "geometry_calibrated": False,
    "vehicle_length_m": 2.0,
    "vehicle_width_m": 0.75,
    "lidar_mount_x_m": 0.0,        # where the YDLIDAR sits on the vehicle
    "lidar_mount_y_m": 0.0,
    "tfl_L_x_m": 0.0,              # TF-Luna Left (SENSOR 2, UART1): on the left side, looking left
    "tfl_L_y_m": 0.38,
    "tfl_L_yaw_deg": 90.0,
    "tfl_R_x_m": 0.0,              # TF-Luna Right (SENSOR 1, UART0): on the right side, looking right
    "tfl_R_y_m": -0.38,
    "tfl_R_yaw_deg": -90.0,
    "tfl_B_x_m": -1.0,             # SENSOR 3 TF-Luna Rear: at the back, looking backwards
    "tfl_B_y_m": 0.0,
    "tfl_B_yaw_deg": 180.0,
    # PROXIMITY ALERT THRESHOLDS: clearance from the vehicle body (m), outer edge of each level.
    # Research values, NOT certified vehicle-safety limits. Levels: SAFE / WARNING / DANGER / CRITICAL.
    "alert_warning_m": 2.0,
    "alert_danger_m": 1.0,
    "alert_critical_m": 0.5,
    # per-side overrides (front/left/right/rear); 0 = inherit the global value above
    "alert_per_side": False,
    "alert_front_warning_m": 0.0, "alert_front_danger_m": 0.0, "alert_front_critical_m": 0.0,
    "alert_left_warning_m": 0.0, "alert_left_danger_m": 0.0, "alert_left_critical_m": 0.0,
    "alert_right_warning_m": 0.0, "alert_right_danger_m": 0.0, "alert_right_critical_m": 0.0,
    "alert_rear_warning_m": 0.0, "alert_rear_danger_m": 0.0, "alert_rear_critical_m": 0.0,
    # hysteresis and temporal filtering (anti-flicker; a rise to CRITICAL is never delayed)
    "alert_hysteresis_m": 0.15,    # must clear a threshold by this much before the level drops
    "alert_confirm_n": 2,          # cycles (10 Hz) a higher level must persist before it is reported
    "alert_release_s": 1.0,        # seconds a lower level must persist before the level drops
    "fusion_tol_m": 0.30,          # LiDAR vs TF-Luna distance agreement for a fused object
    # A LiDAR revolution takes ~165 ms at 6 Hz and the TF-Luna stream arrives at ~20 Hz, so two readings are
    # never taken at the same instant. Beyond this gap they are not compared at all: an object at 5 m/s moves
    # 0.6 m in 120 ms, more than fusion_tol_m, so comparing them would report a disagreement that is really
    # only the time difference.
    "fusion_max_dt_s": 0.12,
    # Half-angle of the cone searched for the LiDAR point that stands for a TF-Luna beam in a cross-sensor
    # check. The TF-Luna's field of view is about 2 degrees; widening this lets a neighbouring object answer
    # for the target.
    "cross_beam_halfwidth_deg": 2.0,
    # ---- 2.4" ILI9341 display on the Pico (firmware 3.0 and later; 3.1 is landscape) ----
    # The Pico has no LiDAR of its own, so the radar page can only show real points if the app sends them.
    # Each frame is one nearest range per angular sector; the link is 115200 baud and already carries the
    # sensor stream, so the rate and the sector count are deliberately modest. 0 Hz stops the radar feed.
    "lcd_enabled": True,
    "lcd_radar_hz": 2.0,
    "lcd_radar_sectors": 36,       # 10 degrees per sector; the display says so, so nobody reads it as finer
    "lcd_page": -1,                # -1 = let the firmware rotate pages; 0 MAIN, 1 RADAR, 2 PROXIMITY, 3 STATUS
    # Recorded from the researcher's bench run of firmware 3.0 on 2026-11-29. What they observed: the panel
    # lit with upright, legible text, the pages rotated on their own, and all three sensors and both lamps
    # kept working while it was drawing. What they did NOT check: that the on-screen distances track the
    # sensors, and the radar page, which had no host data because the LiDAR was disconnected and the
    # installed app was still 1.2.0. Set False if the panel is ever changed.
    # THAT RUN WAS PORTRAIT, AND ITS COLOURS WERE WRONG. It was recorded as showing correct colours; a
    # three-colour test on 2026-12-12 proved otherwise. The bench's 0x08 and 3.1's first 0xA8 both set the
    # BGR bit, and this glass is RGB-wired, so red and blue were traded in everything drawn. Green is
    # symmetric under that swap, which is how it went unseen. The firmware now sends MADCTL 0xA0.
    # The researcher also rotated the panel on 2026-12-02, so 3.1 is landscape, 320x240, with every page
    # and the opening screen laid out again. This flag still records only what 3.0 proved - that the panel
    # lights and draws on these pins - and nothing about the 3.1 layout, which nobody has seen yet;
    # display_state() lists that separately as not verified.
    "lcd_verified": True,
    # ---- browser and mobile access (Phases 13 and 14) ----
    # OFF by default, and that is deliberate: until the researcher turns it on, the server binds 127.0.0.1
    # and nothing but this computer can reach it. Turning it on binds 0.0.0.0, so any device on the same
    # local network can reach the LOGIN PAGE. The app never configures a firewall or a router, and never
    # exposes itself to the internet; see docs/HARDWARE.md and backend/auth.py.
    "web_lan_enabled": False,
    "web_port": 8765,
    # Set True only when the researcher actually serves over HTTPS; it marks the session cookie Secure,
    # which would otherwise stop the cookie working over plain HTTP.
    "web_https": False,
    "web_session_hours": 12.0,     # a session is dropped this long after it was created
    "web_idle_hours": 2.0,         # ...or this long after it was last used
    "web_login_attempts": 8,       # failed logins per account or address within the window
    "web_login_window_s": 300.0,
    # freshness thresholds (backend/timing.py). CURRENT is about three TF-Luna samples at 20 Hz; past
    # fresh_stale_s a reading is no longer shown as the situation now. fresh_stale_s keeps the 0.5 s that
    # 1.0 to 1.2 used, so this release does not quietly change which readings count as live.
    "fresh_current_s": 0.15,
    "fresh_stale_s": 0.5,
    # alerts
    "alert_sound": True,           # audible warning in the app
    "alert_volume": 0.3,           # 0..1 (kept quiet: max gain is low)
    "alert_light": True,           # gentle glow in the app
    "alert_beep_ms": 90,           # length of one beep
    "alert_interval_warning_ms": 1500,   # gap between repeats per level (0 = play once per change)
    "alert_interval_danger_ms": 600,
    "alert_interval_critical_ms": 180,
    # TRAFFIC MODE: manual only - the app has no speed, GPS, encoder or IMU input, so it cannot know the
    # vehicle is stationary. It holds back REPEATS of stable non-critical warnings; CRITICAL is never held.
    "traffic_mode": False,
    "alert_approach_mps": 0.30,    # a side closing at least this fast breaks a Traffic Mode hold
    # ---- sound cadence (Phase 8: useful without nagging) ----
    # A scene that has not changed for alert_cooldown_s stops earning the same repeat rate: the interval is
    # multiplied by the factor, capped by the max. Repeats get RARER, never silent, so a standing hazard is
    # still audible. Any level change, any escalation and CRITICAL reset it immediately. This is separate
    # from Traffic Mode, which the researcher switches on by hand; the cooldown always applies.
    "alert_cooldown_s": 8.0,
    "alert_cooldown_factor": 3.0,
    "alert_cooldown_max_ms": 8000,
    # No two beeps may overlap: the next one waits for the current beep plus this gap. Kept small so it
    # cannot meaningfully delay an escalation.
    "alert_min_gap_ms": 60,
    # When risk is HIGHER than the measured level (an object closing at a WARNING distance), the sound takes
    # the faster of the two cadences. Risk can only speed the sound up, never slow it down, and it still
    # cannot change the measured level or invent CRITICAL.
    "alert_risk_urgency": True,
    # CLOSING SPEED (backend/motion.py). A range finder measures a RADIAL range rate along one beam; it is
    # not an object's velocity, and every estimate here may come back unavailable instead of guessing.
    "motion_window_s": 0.6,        # length of the estimation window
    "motion_min_samples": 4,       # fewer samples in the window than this: no estimate at all
    "motion_max_gap_s": 0.3,       # a longer gap between two readings breaks the window
    "motion_jump_m": 0.8,          # a bigger step in one cycle means a DIFFERENT target, not movement
    "motion_stale_s": 0.5,         # readings older than this are discarded
    "motion_stationary_mps": 0.15, # |closing speed| below this reads as stationary
    "motion_outlier_k": 4.0,       # drop samples more than k x median deviation from the window median
    "motion_max_rms_m": 0.25,      # fit residual above this: readings too noisy for an estimate
    "ttc_min_closing_mps": 0.20,   # below this closing speed a time to collision is meaningless
    "ttc_max_s": 30.0,             # longer than this is reported as unavailable, not as a long TTC
    "motion_passing_m": 4.0,       # sideways movement nearer than this reads as passing, further as parallel
    "motion_corridor_m": 0.5,      # margin around the vehicle body for the path-conflict test
    "motion_lookahead_s": 3.0,     # how far a measured velocity is projected forward for that test
    # INDICATOR LAMPS (backend/indicators.py). Two 22 mm metal indicators, soldered to the Pico and NOT yet
    # electrically verified or lit. Outputs stay off until the researcher measures the lamp current and
    # enables them; the firmware ships with its own OUTPUTS_ENABLED = False as well.
    "ind_outputs_enabled": False,
    "ind_electrical_verified": False,   # set only after the lamp current at 3.3 V has been MEASURED
    "ind_blink_warning_ms": 500,        # yellow blink half-period (0 = steady)
    "ind_blink_danger_ms": 0,           # red steady at DANGER
    "ind_blink_critical_ms": 100,       # rapid red at CRITICAL
    # The two side lamps answer the question "which side", so the rear is kept off them: on the bench a
    # rear reading at 0.45 m lit the LEFT lamp while the left side was clear at 2.80 m, which read as the
    # sides being swapped. A rear warning still reaches the display, the Pico status LED, the app level and
    # the sound. Set this to "both" or "alternate" to put it back on both lamps.
    "ind_rear_mode": "off",             # rear warning across both lamps: both | alternate | off
    "ind_status_left_red": "TEST_PENDING",      # WIRED | SOLDERED | TEST_PENDING | TESTED | FAULT | UNAVAILABLE
    "ind_status_left_yellow": "TEST_PENDING",
    "ind_status_left_green": "TEST_PENDING",
    "ind_status_right_red": "TEST_PENDING",
    "ind_status_right_yellow": "TEST_PENDING",
    "ind_status_right_green": "TEST_PENDING",
    # MOVEMENT MODEL (backend/motionnet.py, PyTorch). Off by default: on simulated data the deterministic
    # baseline is as good or better, and there are no real movement labels yet. Even when on, it only fills
    # in where the deterministic estimate is UNCERTAIN, and it can never lower a warning.
    "motion_model_enabled": False,
    "motion_model_min_conf": 0.6,
    # OPTIMIZATION MODE: affects visualization and optional analytics only, never acquisition or alerts.
    "opt_profile": "auto",         # auto | performance | balanced | quality
    "mount_height_m": 0.6,         # height of the scan plane above the road (digital twin)
    # storage
    "log_interval_s": 1.0,         # one detection row per confirmed track per interval
    "retention_days": 30,
    "open_browser": True,
    "exit_when_unplugged": False,  # close the app when a lidar that was working disappears (off: works without it)
    "unplug_grace_s": 20.0,        # ...and stays gone this long (brief cable wiggles are tolerated)
}


# Settings renamed in the 1.1 upgrade. The alert levels were renamed SAFE/WARNING/DANGER/CRITICAL, so the
# old innermost threshold (prox_danger_m) is now the CRITICAL one. The user's own measured numbers are kept.
RENAMED = {"prox_danger_m": "alert_critical_m", "prox_warning_m": "alert_danger_m",
           "prox_caution_m": "alert_warning_m"}


def migrate(stored: dict) -> dict:
    """Carry values of renamed settings over to their new keys (a new key already present wins)."""
    out = dict(stored)
    for old, new in RENAMED.items():
        if old in out and new not in out:
            out[new] = out[old]
    return out


class Config:
    def __init__(self):
        self._lock = threading.Lock()
        self.data = dict(DEFAULTS)
        if CONFIG_FILE.exists():
            try:
                stored = migrate(json.loads(CONFIG_FILE.read_text()))
                self.data.update({k: v for k, v in stored.items() if k in DEFAULTS})
            except (OSError, ValueError):
                pass

    def get(self) -> dict:
        with self._lock:
            return dict(self.data)

    def update(self, patch: dict) -> dict:
        with self._lock:
            for k, v in patch.items():
                if k not in DEFAULTS:
                    raise KeyError(k)
                # keep the type of the default (rejects e.g. strings for numbers)
                self.data[k] = type(DEFAULTS[k])(v) if not isinstance(DEFAULTS[k], bool) else bool(v)
            CONFIG_FILE.write_text(json.dumps(self.data, indent=2))
            return dict(self.data)
