import { createContext, useContext, useEffect, useRef, useState } from "react";

export type Track = {
  id: number; x: number; y: number; range: number; bearing: number;
  speed: number | null; heading: number | null; ttc: number | null; risk: "CLEAR" | "CAUTION" | "WARNING";
  duration: number; age: number; missed: number; max_length: number; features: Record<string, number>;
  category: string; method: string; confidence: number | null; note: string;
  trail: [number, number][]; box: [number, number, number, number]; cluster_id: number;
  range_fused: number | null;   // LiDAR range corrected by a TF-Luna beam that crossed the object
  fusion: { sensor: string; tfl_m: number; lidar_m: number; delta_m: number; status: "confirmed" | "mismatch"; simulated: boolean } | null;
};
export type Frame = {
  t: number; n_raw: number; n_valid: number; n_foreground: number; source: "serial" | "replay" | "simulation";
  points: [number, number, number][]; rejected: [number, number][];
  clusters: { id: number; xmin: number; ymin: number; xmax: number; ymax: number; cx: number; cy: number }[];
  tracks: Track[];
  replay?: ReplayState | null;
  front_deg?: number;   // plot angle (deg, CCW from +x) of the sensor's front = your vehicle's nose
};
export type ReplayState = { file: string | null; pos: number; total: number; message: string;
  paused?: boolean; speed?: number; rec_t?: number | null; rec_t0?: number | null };
export type Status = {
  uptime_s: number;
  lidar: {
    state: string; port: string | null; message: string; model: number | null; firmware: string | null;
    hardware: number | null; serial: string | null; health: number | null; freq_reported: number | null;
    freq_measured: number | null; bytes_per_s: number; packets_ok: number; packets_bad: number; scans: number;
    last_scan_t: number | null; stale: boolean;
  };
  pico: { detected: boolean; port: string | null; role: string };
  replay: ReplayState;
  ports: { device: string; description: string; vid: number | null; pid: number | null }[];
  processing: { ms: number | null; dropped_scans: number; queue: number };
  counts: { objects: number; classified: number; unknown: number };
  background: { ready: boolean; progress: number; enabled: boolean; absorb_s: number };
  ml: { available: boolean; active: boolean; meta: MLMeta | null };
  nn?: { installed: boolean; available: boolean; active: boolean; meta: MLMeta | null };
  optimization: Optimization;
  calibration: Record<string, CalStatus>;
  cal_job: CalJob;
  traffic_mode: boolean;
  indicators: IndicatorState;
  motion_model: MotionModel;
  /** The LCD, as /api/status repeats it. The Hardware tab reads /api/display instead, through
   *  DisplayState, so nothing in the interface depends on this copy. */
  tft?: Partial<DisplayState> & { status: string; implementation: string };
  source: string; recording: boolean;
  dataset: Record<string, { samples: number; objects: number }>;
  closing_in: number | null;
  alert: Alert;
  alert_prefs: { sound: boolean; volume: number; light: boolean; beep_ms: number };
  rangefinders: { state: string; port: string | null; message: string; rate_hz: number; firmware: string | null;
    lines_ok: number; lines_bad: number; errors: string[]; last_t: number | null; connects: number; sensors: TFLSensor[] };
  twin_dataset: TwinDataset | null;
  ml_job: MLJob;
  following: { track_id: number; label: string; samples: number }[];
};
export type MLMeta = {
  version: string; algorithm: string; features: string[]; classes: string[]; samples: Record<string, number>;
  objects: Record<string, number>; cv_grouped_by: string;
  per_class: Record<string, { precision: number; recall: number; f1: number; samples: number }>;
  cv_folds: number; cv_accuracy: number; confusion_matrix: number[][]; feature_importance?: Record<string, number>;
  validated: boolean; trained_at: number; note: string;
  training_data?: "real" | "twin" | "both";
  real_cv?: { accuracy: number; samples: number; confusion_matrix: number[][] } | null;
};
export type Config = Record<string, number | string | boolean>;
/** Optimization Mode. `metrics.available` is false when psutil is missing: CPU and memory are then
 * genuinely not measured and must be shown as unknown, never as a guess. */
export type Optimization = {
  profile: string; effective: string; auto: boolean; auto_reason: string;
  budget: { fps: number; max_points: number; trail: number; effects: boolean; analytics_s: number };
  metrics: { cpu_percent: number | null; process_cpu_percent?: number | null; rss_mb: number | null;
    system_cpu_percent: number | null; cores: number | null; available: boolean; note: string;
    proc_ms: number | null; dropped_per_s: number };
  note: string; analytics_reduced: boolean;
};
export const OPT_PROFILES = ["auto", "performance", "balanced", "quality"] as const;
export const CAL_STATUS_LABEL: Record<string, string> = {
  UNCALIBRATED: "Uncalibrated", PARTIALLY_CALIBRATED: "Partially calibrated",
  NEEDS_VALIDATION: "Needs validation", CALIBRATED: "Calibrated", OUTDATED: "Outdated / invalidated",
};
export const CAL_STATUS_TONE: Record<string, "ok" | "warn" | "bad" | ""> = {
  UNCALIBRATED: "", PARTIALLY_CALIBRATED: "warn", NEEDS_VALIDATION: "warn", CALIBRATED: "ok", OUTDATED: "bad",
};
export type Correction = { sensor: string; mode: string; points: [number, number][]; updated: number | null;
  status: string; note: string; geom: string };
export type CalRunRow = {
  id: number; ts: number; kind: string; sensor: string; reference_m: number | null; n: number;
  mean_m: number | null; median_m: number | null; stdev_m: number | null; min_m: number | null;
  max_m: number | null; error_m: number | null; corrected_m: number | null; duration_s: number | null;
  environment: string | null; lighting: string | null; target_material: string | null; surface: string | null;
  notes: string | null; result: string | null; raw?: number[];
};
export type CalStatus = {
  sensor: string; name: string; status: string; reason: string; references: number; runs: number;
  corrected: boolean; updated?: number | null; worst_error_m?: number;
  correction: Correction | null; last_run: CalRunRow | null; geometry: Record<string, number>;
};
export type CalJob = { running: boolean; progress: number; message: string; n: number; sensor?: string;
  kind?: string; reference_m?: number | null; invalid?: number; run_id?: number | null; raw?: number[];
  stats?: Record<string, number | null> };
export type Profile = { name: string; kind: string; id: number; version: number; created: number;
  note: string; versions: { id: number; version: number; created: number; note: string }[] };
/** Audio directive from the backend scheduler: play one pattern whenever `play_seq` changes. */
export type AlertAudio = {
  play_seq: number; level: number; label: string; interval_ms: number; beep_ms: number;
  enabled: boolean; volume: number; reason: string; suppressed: boolean;
  /** The interval actually used, after risk urgency shortened it or the cooldown lengthened it. */
  used_interval_ms?: number;
  /** True while an unchanged scene is being repeated more slowly. Never true for CRITICAL. */
  cooldown?: boolean;
  min_gap_ms?: number;
  /** When the current scene last changed. Null while nothing is sounding. */
  stable_s?: number | null;
};
export type SideAlert = { side: string; level: number; label: string; raw_level: number;
  nearest_m: number | null; valid: boolean; changed_t: number };
/** Closing speed of one range finder beam. `closing_mps` is a RADIAL range rate, positive while the range
 * shrinks; it is null whenever the window does not support an estimate, and `unavailable` says why. */
export type MotionSensor = {
  sensor: string; closing_mps: number | null; state: string; unavailable: string | null;
  samples: number; rms_m: number | null; prev_m: number | null; continuity: number;
  target_changes: number; last_valid_t: number | null;
};
export type TrackMotion = {
  state: string; closing_mps: number | null; tangential_mps: number | null; unavailable: string | null;
  ttc_s: number | null; path_conflict?: boolean; side?: string;
};
/** Risk is a SEPARATE output from the measured level: it may be higher, may be UNKNOWN where there is no
 * measurement, and is never lower than the measured level. */
export type SideRisk = {
  side: string; risk: string; why: string; motion: string; closing_mps: number | null; ttc_s: number | null;
  path_conflict: boolean; category: string | null; class_method: string | null; confidence: number | null;
  track_id: number | null;
};
export type LampState = { color: string; on: boolean; level: number; blink: boolean; source: string };
export type IndicatorOutput = { channel: string; lamp: string; color: string; gpio: string; pin: number;
  ground: string; status: string; tested: boolean };
export type IndicatorState = {
  outputs: Record<string, IndicatorOutput>; outputs_enabled: boolean; tested_channels: string[];
  verified: boolean; electrical_check: string; note: string;
  plan?: { left: LampState; right: LampState; rear_mode: string; rear_level: number; outputs_enabled: boolean } | null;
  pico_reported?: { left: string; left_on: boolean; right: string; right_on: boolean; enabled: boolean; t: number } | null;
  firmware?: string | null; rear_mode: string; blink_ms: { warning: number; danger: number; critical: number };
};
export const IND_STATUS = ["WIRED", "SOLDERED", "TEST_PENDING", "TESTED", "FAULT", "UNAVAILABLE"] as const;
export type MotionModel = {
  status: string; message: string; torch: boolean; enabled: boolean; used_for: string;
  version?: string | null; labels?: string[]; features?: string[]; schema_version?: number;
  seq_len?: number; training_data?: string; method?: string; trained_at?: number | null;
  checksum?: string | null; model_bytes?: number | null; validated: boolean; min_confidence?: number;
  note?: string;
  evaluation?: { accuracy: number | null; n: number; labels: string[]; confusion_matrix: number[][];
    per_class: Record<string, { precision: number | null; recall: number | null; f1: number | null;
      support: number; false_negatives: number; false_positives: number }>;
    approaching_recall: number | null; approaching_false_negative_rate: number | null; note: string } | null;
  baseline?: { accuracy: number | null; approaching_recall: number | null; what?: string } | null;
  balance?: { counts: Record<string, number>; missing: string[]; imbalance_ratio: number | null; warning: string } | null;
  inference?: { ms_per_sample: number; device: string; measured_on: string } | null;
  config?: Record<string, number | boolean> | null;
  recommendation?: { use_model: boolean; why: string; model_accuracy?: number; baseline_accuracy?: number } | null;
  job?: { running: boolean; progress: number; message: string; phase: string } | null;
};
export type Observation = {
  id: number; ts: number; sensor: string | null; side: string;
  measured_m: number | null; measured_raw_m: number | null; measured_prev_m: number | null;
  measured_source: string | null; derived_closing_mps: number | null; derived_motion: string | null;
  derived_risk: string | null; derived_level: number | null; derived_ttc_s: number | null;
  track_id: number | null; actual_target: string | null; actual_motion: string | null;
  actual_distance_m: number | null; actual_behaviour: string | null; model_category: string | null;
  model_method: string | null; model_confidence: number | null; model_motion: string | null;
  model_version: string | null; environment: string | null; lighting: string | null;
  weather: string | null; quality: string | null; notes: string | null;
};
export type IdentifyJob = {
  running: boolean; progress: number; message: string; changed: string | null;
  sensors: Record<string, { sensor: string; label: string; n: number; valid: number;
    baseline_m: number | null; min_m: number | null; drop_m: number | null; lost_signal: boolean }>;
};
/** The ILI9341 panel on the Pico. GET /api/display */
export type DisplayState = {
  implemented: boolean; controller: string; size: string; bus: string;
  pins: Record<string, string>; touch: string;
  pages: string[]; page_setting: number; enabled: boolean;
  radar_hz: number; radar_sectors: number; radar_resolution_deg: number;
  firmware_required: string; firmware_reported: string | null; firmware_ok: boolean;
  /** What the FIRMWARE says about its own panel. Not proof that anything is visible on it. */
  reported: { page: string; ok: boolean; frames: number; errors: number; error: string; t: number } | null;
  sent: Record<string, { lines: number; last_t: number | null }>;
  bench_verified: string; verified: boolean; verification: string; note: string; buzzer: string;
  /** What a passed physical test did NOT cover. Empty while nothing has been verified at all. */
  not_verified?: string[];
};
/** The scripted simulation (Phase 15). Every position is a script, never a sensor reading. */
export type SimObject = {
  index: number; kind: string; x: number; y: number; vx: number; vy: number;
  speed_mps: number; heading: number; moving: boolean;
};
export type SimState = {
  active: boolean; scenario: string | null; name: string | null; summary: string | null;
  running: boolean; finished: boolean; t_s: number; duration_s: number | null; progress: number;
  speed: number; runs: number;
  objects: SimObject[];
  timeline: { t_s: number; text: string; passed: boolean }[];
  catalogue: { id: string; name: string; summary: string; duration_s: number; objects: number; events: number }[];
  actions: string[]; speed_range: number[];
  simulated: boolean; banner: string; note: string;
  source?: string; rendering?: boolean; blocked?: string;
};
export type Freshness = "CURRENT" | "DELAYED" | "STALE" | "INVALID" | "DISCONNECTED";
export const FRESHNESS_TONE: Record<Freshness, "ok" | "warn" | "bad" | ""> = {
  CURRENT: "ok", DELAYED: "warn", STALE: "bad", INVALID: "bad", DISCONNECTED: "",
};
export const FRESHNESS_LABEL: Record<Freshness, string> = {
  CURRENT: "Current", DELAYED: "Delayed", STALE: "Stale", INVALID: "Invalid", DISCONNECTED: "No link",
};
/** Why two sensors disagree, with nothing averaged and nothing hidden. GET /api/diagnostics */
export type Diagnostics = {
  t: number;
  clock: { samples: number; offset_s: number | null; jitter_s: number | null; elapsed_ms: number;
    wraps: number; backwards: number; window: number; method: string };
  frames: { vehicle: string; plot: string; angle_offset_deg: number; geometry_calibrated: boolean;
    bearings: Record<string, number> };
  lidar: { scan_t: number | null; scan_age_s: number | null; freq_hz: number | null; revolution_s: number | null;
    points: number; state: string; scans: number; timestamp_uncertainty_s: number | null; timestamp_note: string };
  alignment: { max_dt_s: number; note: string };
  freshness_thresholds: { current_s: number; stale_s: number; states: Freshness[] };
  sensors: (TFLSensor & {
    mount_vehicle: number[]; yaw_vehicle: number; mount_plot: number[]; beam_plot_deg: number;
    correction: { mode: string; points: number[][] | null; updated: number | null; geom: string | null };
    alignment: { dt_s: number | null; aligned: boolean; why: string };
  })[];
  disagreement: Record<string, { tfl_m: number | null; lidar_m: number | null; delta_m: number | null;
    within_tol: boolean | null; valid: boolean; nearest_m: number | null; source: string | null; why: string }>;
  rates: { tfl_hz: number; lidar_hz: number | null; lines_ok: number; lines_bad: number };
  source: string; simulated: boolean;
};
export type Benchmark = {
  cycles: number; measured: Record<string, number | null | string>; scan_processing_ms: number | null;
  dropped_scans: number; note: string;
  process?: { cpu_percent: number | null; rss_mb: number | null; available: boolean; note: string } | null;
};
export const MOTION_LABEL: Record<string, string> = {
  STATIONARY: "Stationary", APPROACHING: "Approaching", RECEDING: "Moving away", PASSING: "Passing",
  PARALLEL: "Moving parallel", CROSSING: "Crossing", UNCERTAIN: "Not determined", UNKNOWN: "Unknown",
};
export const RISK_TONE: Record<string, "ok" | "warn" | "bad" | ""> = {
  SAFE: "ok", WARNING: "warn", DANGER: "bad", CRITICAL: "bad", UNKNOWN: "",
};
export type Alert = {
  L: number; R: number; S: number; reasons: string[]; monitor?: Monitor | null;
  level?: number; label?: string; sides?: Record<string, SideAlert>; audio?: AlertAudio;
  traffic?: { enabled: boolean; escalation: string[]; calm?: boolean; holding?: boolean;
    vehicle_motion?: string; note: string };
  thresholds?: Record<string, { warning: number; danger: number; critical: number }>;
  risk?: { sides: Record<string, SideRisk>; overall: string; worst_side: string; note: string };
  motion?: { sensors: Record<string, MotionSensor>; tracks: Record<string, TrackMotion> };
  indicators?: { left: LampState; right: LampState; rear_mode: string; rear_level: number; outputs_enabled: boolean };
};
/** One TF-Luna as the app sees it. `m` is only set while the reading is fresh AND valid. */
export type TFLSensor = {
  id: number; name: string; pos: "L" | "R" | "B"; status: string; fresh: boolean; m: number | null; amp: number | null;
  /** `m_raw` is the sensor's own reading; `m` has the calibration correction applied (they match when none is). */
  m_raw: number | null; corrected: boolean; extrapolated: boolean; correction_mode: string;
  age_s: number | null; last_ok_t: number | null; frames_ok: number; frames_bad: number; bytes: number; source: string;
  /** One of CURRENT | DELAYED | STALE | INVALID | DISCONNECTED. `m` is only set for CURRENT and DELAYED. */
  freshness?: Freshness; freshness_why?: string;
  /** Three separate clocks: the Pico's own tick, that tick mapped onto this host, and the receive time. */
  pico_ms?: number | null; t_sensor?: number | null; t_rx?: number | null; latency_s?: number | null;
  seq?: number | null; seq_gaps?: number;
  /** Null until a calibration run exists. Never a figure copied from a datasheet. */
  uncertainty_m?: number | null; uncertainty_why?: string;
  x: number; y: number; angle: number; yaw_vehicle: number; mount_vehicle: [number, number];
};
/** `valid: false` means no measurement reached this side at all - not a measured clear road. */
export type SideState = { level: number; label: string; nearest_m: number | null; source: string | null;
  lidar_m: number | null; tfl_m: number | null; valid: boolean; sensor: string | null };
export type Monitor = { sides: Record<"front" | "left" | "right" | "rear", SideState>; overall: number; overall_label: string };
export type RF = {
  state: string; sensors: TFLSensor[]; monitor: Monitor | null;
  vehicle: { x: number; y: number; front_deg: number; length: number; width: number; calibrated: boolean };
  thresholds: { warning: number; danger: number; critical: number };
  per_side?: Record<string, { warning: number; danger: number; critical: number }> | null;
};
export const POS_NAME: Record<string, string> = { L: "Left", R: "Right", B: "Rear" };
export const LEVEL_NAME = ["SAFE", "WARNING", "DANGER", "CRITICAL"];
export const LEVEL_COLOR = ["#8CC79A", "#E5B452", "#E58A52", "#D9644A"];
/** The saved synthetic (digital-twin) partition of the dataset. Never mixed into the real samples. */
export type TwinDataset = { version: string; generator: string; mount_height_m: number; objects_requested_per_class: number;
  created: number; classes: string[]; samples: Record<string, number>; objects: Record<string, number>; note: string };
export type MLJob = { running: boolean; progress: number; message: string; data?: string; best?: string;
  results: Record<string, { error?: string; version?: string; cv_accuracy?: number; real_cv?: { accuracy: number; samples: number } | null }> };
export const DATA_LABEL: Record<string, string> = { twin: "digital twin (simulated)", real: "your real labels", both: "digital twin + your real labels" };

export const CATEGORIES = ["car", "motorcycle", "bicycle", "pedestrian", "unknown"] as const;
// Contrasting accents (blue / green / purple) next to the warm palette so categories never blur together.
export const CAT_COLOR: Record<string, string> = {
  car: "#E58A52", motorcycle: "#7EA6E0", bicycle: "#8CC79A", pedestrian: "#C3A1EC", unknown: "#9A938B",
};
export const METHOD_LABEL: Record<string, string> = {
  detection: "Detection only", rule_based: "Rule-based", ml_experimental: "ML (experimental)", ml_validated: "ML (validated)",
  ml_synthetic: "ML (digital twin)",
};

/** The per-session CSRF token. The cookie is HttpOnly, so this is the half a cross-site page cannot read;
 *  the backend refuses any state-changing request without it. Set on sign-in, cleared on sign-out. */
let csrfToken: string | null = null;
export function setCsrf(token: string | null) { csrfToken = token; }
/** Raised when the server says the session is gone, so the shell can show the sign-in screen again. */
export class NotSignedIn extends Error {}

export async function api<T = any>(path: string, opts: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, ...rest } = opts;
  const headers: Record<string, string> = {};
  if (json !== undefined) headers["Content-Type"] = "application/json";
  const method = (rest.method ?? "GET").toUpperCase();
  if (csrfToken && !["GET", "HEAD", "OPTIONS"].includes(method)) headers["x-bantay-csrf"] = csrfToken;
  const r = await fetch(path, {
    ...rest,
    headers: Object.keys(headers).length ? headers : undefined,
    body: json !== undefined ? JSON.stringify(json) : rest.body,
  });
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    let mustChange = false;
    try { const b = await r.json(); msg = b.detail ?? msg; mustChange = !!b.must_change; } catch { /* not json */ }
    if (r.status === 401 || (r.status === 403 && mustChange)) throw new NotSignedIn(msg);
    throw new Error(msg);
  }
  return r.json();
}

/** Who is signed in, plus the honest account of what this login does and does not protect. */
export type AuthState = {
  signed_in: boolean; username: string | null; role: string | null; csrf: string | null;
  must_change_password: boolean;
  security: {
    algorithm: string; argon2id: boolean; roles: string[]; users: number; sessions: number;
    must_change_password: boolean; lan_enabled: boolean; bind: string; cookie: string;
    covered: string[]; not_covered: string[]; note: string;
  };
  addresses: {
    lan_enabled: boolean; bind: string; port: number; urls: string[]; lan_hosts: string[];
    restart_required: boolean; note: string; warning: string;
  };
};

/** One WebSocket for the whole app. Frames go to a ref (read by the canvas each animation frame), so
 * high-rate scans never force React re-renders; a throttled copy is published for tables. */
export function useLiveConnection() {
  const frameRef = useRef<Frame | null>(null);
  const rfRef = useRef<RF | null>(null);
  const [rf, setRf] = useState<RF | null>(null);
  const [alert, setAlert] = useState<Alert>({ L: 0, R: 0, S: 0, reasons: [] });
  const [frame, setFrame] = useState<Frame | null>(null);
  const [status, setStatus] = useState<Status | null>(null);
  const [connected, setConnected] = useState(false);
  useEffect(() => {
    let ws: WebSocket | null = null, retry: number | undefined, alive = true, lastPub = 0, lastRf = 0, tablePeriod = 250;
    const open = () => {
      ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
      ws.onopen = () => setConnected(true);
      ws.onclose = () => { setConnected(false); if (alive) retry = window.setTimeout(open, 1500); };
      ws.onmessage = (e) => {
        const m = JSON.parse(e.data);
        if (m.type === "frame") {
          frameRef.current = m.frame;                 // the canvas always sees every frame (via the ref)
          const now = performance.now();
          // React re-renders for tables are throttled; the Optimization profile widens that gap on slow
          // machines. The ref above is untouched, so the drawing and the data are never thinned here.
          if (now - lastPub > tablePeriod) { lastPub = now; setFrame(m.frame); }
        } else if (m.type === "status") {
          setStatus(m.status);
          const fps = m.status?.optimization?.budget?.fps;
          if (fps) tablePeriod = Math.max(250, 1000 / fps * 5);
        }
        else if (m.type === "alert") setAlert(m.alert);
        else if (m.type === "rf") {
          rfRef.current = m.rf;
          const now = performance.now();
          if (now - lastRf > 300) { lastRf = now; setRf(m.rf); }
        }
      };
    };
    open();
    return () => { alive = false; clearTimeout(retry); ws?.close(); };
  }, []);
  return { frameRef, frame, status, connected, rfRef, rf, alert };
}

export type Live = ReturnType<typeof useLiveConnection>;
export const LiveCtx = createContext<Live>(null as unknown as Live);
export const useLive = () => useContext(LiveCtx);

type Toast = { id: number; title: string; body?: string; kind?: "ok" | "warn" | "bad" };
export const ToastCtx = createContext<(t: Omit<Toast, "id">) => void>(() => {});
export const useToast = () => useContext(ToastCtx);
export type { Toast };

export const fmt = {
  m: (v: number | null | undefined, d = 2) => (v == null ? "—" : `${v.toFixed(d)} m`),
  deg: (v: number | null | undefined) => (v == null ? "—" : `${v.toFixed(1)}°`),
  s: (v: number | null | undefined) => (v == null ? "—" : `${v.toFixed(1)} s`),
  time: (t: number) => new Date(t * 1000).toLocaleString(),
  dur: (s: number) => {
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = Math.floor(s % 60);
    return h ? `${h}h ${m}m` : m ? `${m}m ${x}s` : `${x}s`;
  },
};

/** Switch the data source (live LiDAR, a recording, or the digital-twin simulation). */
export const setSource = (source: "serial" | "simulation") => api("/api/config", { method: "PATCH", json: { source } });

export function lidarState(s: Status | null): { label: string; cls: "ok" | "warn" | "bad" | "" } {
  if (!s) return { label: "Backend offline", cls: "bad" };
  if (s.source === "replay") return { label: "Replay", cls: "warn" };
  if (s.source === "simulation") return { label: "Simulation", cls: "warn" };
  const st = s.lidar.state;
  if (st === "scanning" && !s.lidar.stale) return { label: "Scanning", cls: "ok" };
  if (st === "connecting") return { label: "Connecting", cls: "warn" };
  if (st === "error") return { label: "Error", cls: "bad" };
  return { label: "Disconnected", cls: "" };
}

/** Navigation for headers' "NEXT: … →" links. */
export const NavCtx = createContext<(view: string) => void>(() => {});

/** The app's single audio player, so any view can offer a test button or report that audio is blocked. */
export type AudioApi = { ready: boolean; blocked: boolean; lastPlayed: number | null;
  test: (level?: number) => boolean; unlock: () => AudioContext | null };
export const AudioCtx = createContext<AudioApi | null>(null);
export const useAudio = () => useContext(AudioCtx);
