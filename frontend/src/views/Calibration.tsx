import { useCallback, useEffect, useRef, useState } from "react";
import { api, CAL_STATUS_LABEL, CAL_STATUS_TONE, CalJob, CalRunRow, CalStatus, Config, fmt, POS_NAME, Profile, useLive, useToast } from "../api";
import { Header, ObservationsCard, ago } from "./Views";

/** Dedicated calibration workspace.
 *
 * Nothing here stops acquisition: a collection run only samples the readings that already arrive, and every
 * raw reading is stored with the run. Corrections are a separate layer on top of the raw values, and a
 * sensor is never called "calibrated" just because a correction was entered.
 */
const SENSORS = ["L", "R", "B"] as const;
type Pos = (typeof SENSORS)[number];
const TABS = ["distance", "geometry", "lidar", "field", "profiles"] as const;
const TAB_NAME: Record<string, string> = {
  distance: "TF-Luna distance", geometry: "Sensor geometry", lidar: "YDLIDAR alignment",
  field: "Field tests", profiles: "Profiles",
};
const num = (v: number | null | undefined, d = 3, unit = " m") => (v == null ? "—" : `${v.toFixed(d)}${unit}`);

function StatusChip({ c }: { c: CalStatus | undefined }) {
  if (!c) return null;
  return <span className="chip" title={c.reason}><span className={`dot ${CAL_STATUS_TONE[c.status] ?? ""}`} />
    {CAL_STATUS_LABEL[c.status] ?? c.status}</span>;
}

/** Collect a batch of RAW readings from one sensor against a known reference distance. */
function CollectCard({ sensor, kind, onDone }: { sensor: Pos; kind: "calibration" | "field_test"; onDone: () => void }) {
  const toast = useToast();
  const [form, setForm] = useState({ reference_m: "", duration_s: "10", environment: "indoor", lighting: "",
    target_material: "", surface: "", notes: "", result: "" });
  const [job, setJob] = useState<CalJob | null>(null);
  const timer = useRef<number>();
  const set = (k: string, v: string) => setForm((f) => ({ ...f, [k]: v }));

  const poll = useCallback(() => {
    api<{ job: CalJob }>("/api/calibration").then((d) => {
      setJob(d.job);
      if (d.job?.running) timer.current = window.setTimeout(poll, 300);
      else onDone();
    }).catch(() => {});
  }, [onDone]);
  useEffect(() => () => clearTimeout(timer.current), []);

  const start = async () => {
    try {
      const body = { sensor, kind, duration_s: Number(form.duration_s) || 10,
        reference_m: form.reference_m === "" ? null : Number(form.reference_m),
        environment: form.environment, lighting: form.lighting, target_material: form.target_material,
        surface: form.surface, notes: form.notes, result: form.result };
      setJob(await api<CalJob>("/api/calibration/collect", { method: "POST", json: body }));
      poll();
    } catch (e) { toast({ title: "Could not start", body: (e as Error).message, kind: "bad" }); }
  };

  const st = job?.stats;
  return (
    <div className="card">
      <h3>{kind === "calibration" ? "Collect calibration readings" : "Record a field test"}</h3>
      <p className="muted" style={{ marginTop: 0, fontSize: 12.5 }}>
        Place a target at a distance you have measured yourself, enter that distance, and collect. Every raw
        reading is kept. {kind === "field_test" && "Field tests are stored separately from calibration runs and never build a correction."}
      </p>
      <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(150px, 1fr))", gap: 10 }}>
        <label className="field">Reference distance (m)
          <input type="number" step={0.01} value={form.reference_m} placeholder="measured by you"
            onChange={(e) => set("reference_m", e.target.value)} /></label>
        <label className="field">Collect for (s)
          <input type="number" step={1} min={1} max={120} value={form.duration_s} onChange={(e) => set("duration_s", e.target.value)} /></label>
        <label className="field">Environment
          <select value={form.environment} onChange={(e) => set("environment", e.target.value)}>
            <option value="indoor">indoor</option><option value="outdoor">outdoor</option><option value="other">other</option></select></label>
        <label className="field">Lighting
          <input value={form.lighting} placeholder="e.g. daylight, shade" onChange={(e) => set("lighting", e.target.value)} /></label>
        <label className="field">Target material
          <input value={form.target_material} placeholder="e.g. cardboard" onChange={(e) => set("target_material", e.target.value)} /></label>
        <label className="field">Surface / reflectivity
          <input value={form.surface} placeholder="e.g. matte white" onChange={(e) => set("surface", e.target.value)} /></label>
        {kind === "field_test" && <label className="field">Result
          <input value={form.result} placeholder="pass / fail / note" onChange={(e) => set("result", e.target.value)} /></label>}
        <label className="field" style={{ gridColumn: "span 2" }}>Notes
          <input value={form.notes} onChange={(e) => set("notes", e.target.value)} /></label>
      </div>
      <div className="row" style={{ marginTop: 12 }}>
        <button className="btn primary" disabled={!!job?.running} onClick={start}>
          {job?.running ? `Collecting… ${(job.progress * 100).toFixed(0)}%` : `Collect from ${POS_NAME[sensor]}`}</button>
        {job?.running && <span className="mono">{job.n} readings{job.invalid ? ` · ${job.invalid} invalid` : ""}</span>}
      </div>
      {job?.running && <div className="faint mono" style={{ fontSize: 11, marginTop: 8, wordBreak: "break-all" }}>
        {(job.raw ?? []).slice(-14).map((v) => v.toFixed(2)).join("  ")}</div>}
      {!job?.running && st && (
        <div className="kv" style={{ fontSize: 12.5, marginTop: 12 }}>
          <span>Readings</span><span>{st.n} valid{job?.invalid ? `, ${job.invalid} invalid/dropped` : ""}</span>
          <span>Mean</span><span className="mono">{num(st.mean_m)}</span>
          <span>Median</span><span className="mono">{num(st.median_m)}</span>
          <span>Std deviation</span><span className="mono">{num(st.stdev_m, 4)}</span>
          <span>Min / max</span><span className="mono">{num(st.min_m)} / {num(st.max_m)}</span>
          <span>Reference</span><span className="mono">{num(st.reference_m)}</span>
          <span>Error (median − reference)</span><span className="mono" style={{ fontWeight: 700 }}>{num(st.error_m)}</span>
        </div>
      )}
      {!job?.running && job?.message && <div className="faint" style={{ fontSize: 11.5, marginTop: 8 }}>{job.message}</div>}
    </div>
  );
}

function RunsTable({ runs, onDelete }: { runs: CalRunRow[]; onDelete: (id: number) => void }) {
  if (!runs.length) return <div className="empty"><b>No runs recorded yet</b><span>Collect one above.</span></div>;
  return (
    <table className="t">
      <thead><tr><th>When</th><th>Sensor</th><th>Reference</th><th>Median</th><th>Error</th><th>σ</th><th>n</th>
        <th>Corrected</th><th>Environment</th><th>Target</th><th>Result</th><th /></tr></thead>
      <tbody>{runs.map((r) => (
        <tr key={r.id}>
          <td>{fmt.time(r.ts)}</td><td>{POS_NAME[r.sensor]}</td>
          <td className="mono">{num(r.reference_m, 2)}</td><td className="mono">{num(r.median_m, 3)}</td>
          <td className="mono" style={{ color: r.error_m != null && Math.abs(r.error_m) > 0.05 ? "var(--bad)" : undefined }}>{num(r.error_m, 3)}</td>
          <td className="mono">{num(r.stdev_m, 4)}</td><td className="mono">{r.n}</td>
          <td className="mono">{num(r.corrected_m, 3)}</td>
          <td>{[r.environment, r.lighting].filter(Boolean).join(" · ") || "—"}</td>
          <td>{[r.target_material, r.surface].filter(Boolean).join(" · ") || "—"}</td>
          <td>{r.result || "—"}</td>
          <td><button className="btn sm ghost" onClick={() => onDelete(r.id)}>Delete</button></td>
        </tr>))}</tbody>
    </table>
  );
}

function CorrectionCard({ sensor, cal, onChange }: { sensor: Pos; cal: CalStatus | undefined; onChange: () => void }) {
  const toast = useToast();
  const [mode, setMode] = useState("piecewise");
  const c = cal?.correction;
  const apply = async () => {
    try {
      await api("/api/calibration/correction", { method: "POST", json: { sensor, mode } });
      toast({ title: `Correction applied to ${POS_NAME[sensor]}`, kind: "ok",
        body: "Raw readings are still stored unchanged. Collect another run to validate it." });
      onChange();
    } catch (e) { toast({ title: "Not applied", body: (e as Error).message, kind: "bad" }); }
  };
  const clear = async () => {
    await api(`/api/calibration/correction/${sensor}`, { method: "DELETE" });
    toast({ title: `Correction removed from ${POS_NAME[sensor]}`, kind: "ok" });
    onChange();
  };
  return (
    <div className="card">
      <div className="spread"><h3>Correction model</h3><StatusChip c={cal} /></div>
      <p className="muted" style={{ marginTop: 0, fontSize: 12.5 }}>
        Built from the newest run at each reference distance. One offset is only trustworthy near the distance
        it was measured at, so <b>piecewise</b> interpolates between your reference distances; beyond them the
        nearest offset is held and the reading is marked as extrapolated.
      </p>
      <div className="row">
        <label className="field">Model<select value={mode} onChange={(e) => setMode(e.target.value)}>
          <option value="piecewise">piecewise (2+ distances)</option>
          <option value="offset">single offset</option>
          <option value="none">none (raw readings)</option></select></label>
        <button className="btn primary" style={{ alignSelf: "end" }} onClick={apply}>Apply</button>
        {c && <button className="btn" style={{ alignSelf: "end" }} onClick={clear}>Remove</button>}
      </div>
      <div className="kv" style={{ fontSize: 12.5, marginTop: 12 }}>
        <span>Active model</span><span>{c ? c.mode : "none (raw readings are used)"}</span>
        <span>Reference distances</span><span>{cal?.references ?? 0}</span>
        <span>Runs recorded</span><span>{cal?.runs ?? 0}</span>
        <span>Applied</span><span>{c?.updated ? `${fmt.time(c.updated)} · ${ago(c.updated)}` : "—"}</span>
        <span>Status reason</span><span>{cal?.reason ?? "—"}</span>
      </div>
      {!!c?.points?.length && (
        <table className="t" style={{ marginTop: 10 }}>
          <thead><tr><th>Measured (m)</th><th>Reference (m)</th><th>Offset (m)</th></tr></thead>
          <tbody>{c.points.map(([m, r], i) => (
            <tr key={i}><td className="mono">{m.toFixed(3)}</td><td className="mono">{r.toFixed(3)}</td>
              <td className="mono">{(r - m >= 0 ? "+" : "") + (r - m).toFixed(3)}</td></tr>))}</tbody>
        </table>
      )}
    </div>
  );
}

/** Geometry editor. Values are in the vehicle frame: x forward, y left, yaw CCW from forward. */
const GEOM_FIELDS: [string, string, number][] = [
  ["vehicle_length_m", "Vehicle length (m)", 0.05], ["vehicle_width_m", "Vehicle width (m)", 0.05],
  ["lidar_mount_x_m", "YDLIDAR forward x (m)", 0.05], ["lidar_mount_y_m", "YDLIDAR left y (m)", 0.05],
];
function GeometryTab({ cfg, patch }: { cfg: Config | null; patch: (p: Config) => void }) {
  const field = (k: string, label: string, step: number) => (
    <label key={k} className="spread"><span>{label}</span>
      <input type="number" step={step} defaultValue={Number(cfg?.[k] ?? 0)} style={{ width: 100, textAlign: "right" }}
        onBlur={(e) => Number(e.target.value) !== cfg?.[k] && patch({ [k]: Number(e.target.value) })} /></label>
  );
  return (
    <>
      <div className="note" style={{ marginBottom: 14 }}>
        <b>Vehicle frame:</b> x forward, y to the left, yaw counter-clockwise from forward. Nominal directions are
        front 0°, left +90°, right −90°, rear 180° — these are starting references only: enter the angles you
        actually measured. The YDLIDAR and the TF-Lunas have separate mounting origins, so each has its own
        position. Tick "I measured these" only once they are real measurements.
      </div>
      <div className="grid g2">
        <div className="card">
          <h3>Vehicle & YDLIDAR mounting</h3>
          <div className="grid" style={{ gap: 10 }}>
            <label className="spread" style={{ cursor: "pointer" }}><span>I measured these on the real vehicle</span>
              <input type="checkbox" checked={!!cfg?.geometry_calibrated} onChange={(e) => patch({ geometry_calibrated: e.target.checked })} /></label>
            {GEOM_FIELDS.map(([k, l, s]) => field(k, l, s))}
          </div>
        </div>
        {SENSORS.map((p) => (
          <div className="card" key={p}>
            <h3>TF-Luna {POS_NAME[p]}</h3>
            <div className="grid" style={{ gap: 10 }}>
              {field(`tfl_${p}_x_m`, "Position forward x (m)", 0.05)}
              {field(`tfl_${p}_y_m`, "Position left y (m)", 0.05)}
              {field(`tfl_${p}_yaw_deg`, "Mounting direction yaw (°)", 1)}
            </div>
            <div className="faint" style={{ fontSize: 11.5, marginTop: 8 }}>
              Nominal: {p === "L" ? "+90° (left)" : p === "R" ? "−90° (right)" : "180° (rear)"}. Changing these
              values marks this sensor's distance correction as outdated.
            </div>
          </div>
        ))}
      </div>
    </>
  );
}

/** YDLIDAR orientation: the sensor's 0° is not the vehicle's nose until you set the offset. */
function LidarTab({ cfg, patch }: { cfg: Config | null; patch: (p: Config) => void }) {
  const { frame, rf } = useLive();
  const off = Number(cfg?.angle_offset_deg ?? 0);
  const nearest = (frame?.tracks ?? []).concat().sort((a, b) => a.range - b.range)[0];
  return (
    <>
      <div className="note" style={{ marginBottom: 14 }}>
        The driver reports the sensor's own angles (clockwise). <b>Mirror</b> converts them to the usual
        counter-clockwise convention, and <b>rotation offset</b> turns the picture so the sensor's front points
        where your vehicle's nose does. Do not assume the sensor's 0° already faces forward — align it with a target.
      </div>
      <div className="grid g2">
        <div className="card">
          <h3>Rotation offset & forward reference</h3>
          <div className="row">
            <input type="range" min={-180} max={180} step={1} value={off}
              onChange={(e) => patch({ angle_offset_deg: Number(e.target.value) })} style={{ flex: 1 }} />
            <b className="mono" style={{ width: 60, textAlign: "right" }}>{off.toFixed(0)}°</b>
          </div>
          <div className="row" style={{ marginTop: 10 }}>
            {[0, 90, 180, 270].map((a) => (
              <button key={a} className={`btn sm ${off === a ? "primary" : ""}`} onClick={() => patch({ angle_offset_deg: a })}>{a}°</button>))}
          </div>
          <label className="spread" style={{ cursor: "pointer", marginTop: 12 }}>
            <span>Mirror (sensor clockwise → plot counter-clockwise)</span>
            <input type="checkbox" checked={!!cfg?.mirror} onChange={(e) => patch({ mirror: e.target.checked })} /></label>
          <div className="kv" style={{ fontSize: 12.5, marginTop: 12 }}>
            <span>Vehicle nose drawn at</span><span className="mono">{off.toFixed(0)}° in the plot frame</span>
            <span>Geometry marked measured</span><span>{cfg?.geometry_calibrated ? "yes" : "no — values are defaults"}</span>
          </div>
        </div>
        <div className="card">
          <h3>Target alignment test</h3>
          <p className="muted" style={{ marginTop: 0, fontSize: 12.5 }}>
            Put a single object exactly in front of the vehicle, at a few metres, with nothing else nearby. Adjust
            the offset until the bearing below reads about 0°. The bearing comes from the live scan, so it only
            works while the LiDAR is scanning and the object is tracked.
          </p>
          <div className="stat"><div className="v">{nearest ? `${nearest.bearing.toFixed(1)}°` : "—"}</div>
            <div className="s">{nearest ? `nearest tracked object, ${nearest.range.toFixed(2)} m away` : "no tracked object in view"}</div></div>
          <div className="faint" style={{ fontSize: 11.5 }}>
            Bearings are measured in the plot frame, counter-clockwise from the right. The vehicle's nose sits at
            {" "}{off.toFixed(0)}°, so a target straight ahead should read about {off.toFixed(0)}°.
          </div>
          {rf && !rf.vehicle.calibrated && <div className="note" style={{ marginTop: 10, fontSize: 12 }}>
            The mounting values are still defaults, so the clearance numbers are not yet trustworthy.</div>}
        </div>
      </div>
    </>
  );
}

function ProfilesTab({ onApplied }: { onApplied: () => void }) {
  const toast = useToast();
  const [data, setData] = useState<{ profiles: Profile[]; kinds: string[] } | null>(null);
  const [name, setName] = useState("");
  const [kind, setKind] = useState("custom");
  const reload = useCallback(() => { api<{ profiles: Profile[]; kinds: string[] }>("/api/profiles").then(setData).catch(() => {}); }, []);
  useEffect(() => { reload(); }, [reload]);

  const save = async () => {
    try {
      const r = await api<{ version: number }>("/api/profiles", { method: "POST", json: { name: name.trim(), kind } });
      toast({ title: `Saved ${name.trim()} v${r.version}`, kind: "ok", body: "Earlier versions stay available for rollback." });
      setName(""); reload();
    } catch (e) { toast({ title: "Not saved", body: (e as Error).message, kind: "bad" }); }
  };
  const load = async (id: number, label: string) => {
    try {
      await api(`/api/profiles/${id}/load`, { method: "POST" });
      toast({ title: `Loaded ${label}`, kind: "ok", body: "A 'Before load' version was saved first, so you can undo this." });
      reload(); onApplied();
    } catch (e) { toast({ title: "Not loaded", body: (e as Error).message, kind: "bad" }); }
  };
  const importFile = async (file: File) => {
    try {
      const parsed = JSON.parse(await file.text());
      const r = await api<{ name: string }>("/api/profiles/import", { method: "POST",
        json: { name: parsed.name ?? file.name.replace(/\.json$/i, ""), kind: parsed.kind ?? "custom", data: parsed.data ?? parsed } });
      toast({ title: `Imported ${r.name}`, kind: "ok", body: "Stored as a new version. Load it to apply it." });
      reload();
    } catch (e) { toast({ title: "Import failed", body: (e as Error).message, kind: "bad" }); }
  };

  return (
    <>
      <div className="note" style={{ marginBottom: 14 }}>
        A profile stores the sensor geometry, the distance corrections, the YDLIDAR alignment, the alert
        thresholds and the filtering settings as they are right now. Saving an existing name adds a version, so
        you can always go back. Loading one saves a <b>Before load</b> version first. Nothing is preset: a profile
        only ever contains values you measured or set.
      </div>
      <div className="card" style={{ marginBottom: 14 }}>
        <h3>Save the current setup as a profile</h3>
        <div className="row">
          <label className="field">Name<input value={name} placeholder="e.g. Outdoor, 2 m target" onChange={(e) => setName(e.target.value)} /></label>
          <label className="field">Kind<select value={kind} onChange={(e) => setKind(e.target.value)}>
            {(data?.kinds ?? ["custom"]).map((k) => <option key={k} value={k}>{k}</option>)}</select></label>
          <button className="btn primary" style={{ alignSelf: "end" }} disabled={!name.trim()} onClick={save}>Save</button>
          <label className="btn" style={{ alignSelf: "end", cursor: "pointer" }}>Import JSON
            <input type="file" accept="application/json,.json" style={{ display: "none" }}
              onChange={(e) => e.target.files?.[0] && importFile(e.target.files[0])} /></label>
        </div>
      </div>
      <div className="card">
        <h3>Saved profiles</h3>
        {!data?.profiles.length ? <div className="empty"><b>No profiles yet</b><span>Save one above.</span></div> : (
          <table className="t">
            <thead><tr><th>Name</th><th>Kind</th><th>Latest</th><th>Saved</th><th>Note</th><th>Versions</th><th /></tr></thead>
            <tbody>{data.profiles.map((p) => (
              <tr key={p.name}>
                <td><b>{p.name}</b></td><td>{p.kind}</td><td className="mono">v{p.version}</td>
                <td>{fmt.time(p.created)}</td><td>{p.note || "—"}</td>
                <td><div className="row" style={{ gap: 4, flexWrap: "wrap" }}>
                  {p.versions.map((v) => (
                    <button key={v.id} className="btn sm ghost" title={`${fmt.time(v.created)} ${v.note || ""}`}
                      onClick={() => load(v.id, `${p.name} v${v.version}`)}>v{v.version}</button>))}
                </div></td>
                <td><div className="row" style={{ gap: 6 }}>
                  <button className="btn sm primary" onClick={() => load(p.id, `${p.name} v${p.version}`)}>Load</button>
                  <a className="btn sm" href={`/api/profiles/${p.id}/export.json`}>Export</a>
                  <button className="btn sm ghost" onClick={async () => {
                    await api(`/api/profiles/${encodeURIComponent(p.name)}`, { method: "DELETE" }); reload();
                  }}>Delete</button>
                </div></td>
              </tr>))}</tbody>
          </table>
        )}
        <div className="faint" style={{ fontSize: 11.5, marginTop: 10 }}>
          Click a version number to roll back to it. Export writes a JSON file you can keep or move to another machine.
        </div>
      </div>
    </>
  );
}

export default function Calibration() {
  const { status: s } = useLive();
  const toast = useToast();
  const [tab, setTab] = useState<(typeof TABS)[number]>("distance");
  const [sensor, setSensor] = useState<Pos>("L");
  const [cfg, setCfg] = useState<Config | null>(null);
  const [runs, setRuns] = useState<CalRunRow[]>([]);
  const [cal, setCal] = useState<Record<string, CalStatus> | null>(null);

  const reload = useCallback(() => {
    api<{ sensors: Record<string, CalStatus> }>("/api/calibration").then((d) => setCal(d.sensors)).catch(() => {});
    api<CalRunRow[]>("/api/calibration/runs").then(setRuns).catch(() => {});
  }, []);
  useEffect(() => { api<Config>("/api/config").then(setCfg); reload(); }, [reload]);

  const patch = async (p: Config) => {
    try { setCfg(await api<Config>("/api/config", { method: "PATCH", json: p })); reload(); }
    catch (e) { toast({ title: "Setting rejected", body: (e as Error).message, kind: "bad" }); }
  };
  const del = async (id: number) => { await api(`/api/calibration/runs/${id}`, { method: "DELETE" }); reload(); };
  const live = s?.rangefinders.sensors.find((x) => x.pos === sensor);

  return (
    <>
      <Header title="Calibration" sub="Measure each sensor against known distances, record what you find, and keep the raw data.">
        <span className="chip">{s?.rangefinders.state === "connected" ? "Pico live" : s?.rangefinders.message ?? "—"}</span>
      </Header>
      <div className="seg" style={{ marginBottom: 14 }}>
        {TABS.map((t) => <button key={t} className={tab === t ? "on" : ""} onClick={() => setTab(t)}>{TAB_NAME[t]}</button>)}
      </div>

      {(tab === "distance" || tab === "field") && (
        <>
          <div className="grid g4" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(220px, 1fr))", marginBottom: 14 }}>
            {SENSORS.map((p) => {
              const c = cal?.[p], l = s?.rangefinders.sensors.find((x) => x.pos === p);
              return (
                <button key={p} className={`card ${sensor === p ? "" : ""}`} onClick={() => setSensor(p)}
                  style={{ textAlign: "left", cursor: "pointer", borderColor: sensor === p ? "var(--accent)" : undefined }}>
                  <div className="spread"><h3 style={{ margin: 0 }}>{POS_NAME[p]}</h3><StatusChip c={c} /></div>
                  <div className="stat" style={{ padding: 0 }}>
                    <div className="v">{l?.m != null ? `${l.m.toFixed(2)} m` : "—"}</div>
                    <div className="s">{l ? (l.m_raw != null ? `raw ${l.m_raw.toFixed(2)} m · ${l.status}` : l.status) : "no data"}</div>
                  </div>
                  <div className="faint" style={{ fontSize: 11.5 }}>{c?.runs ?? 0} runs · {c?.references ?? 0} reference distances
                    {c?.corrected ? ` · ${c.correction?.mode} correction` : " · no correction"}</div>
                </button>);
            })}
          </div>
          {live && !live.fresh && <div className="note" style={{ marginBottom: 14 }}>
            <b>{POS_NAME[sensor]} has no fresh reading</b> ({live.status}, last good {ago(live.last_ok_t)}). A run
            started now would collect nothing: check the Pico connection in Hardware first.
          </div>}
          <div className="grid g2" style={{ marginBottom: 14 }}>
            <CollectCard sensor={sensor} kind={tab === "field" ? "field_test" : "calibration"} onDone={reload} />
            {tab === "distance" ? <CorrectionCard sensor={sensor} cal={cal?.[sensor]} onChange={reload} />
              : <div className="card">
                  <h3>What a field test records</h3>
                  <p className="muted" style={{ marginTop: 0, fontSize: 12.5 }}>
                    Date and time, the sensor, your reference distance, the raw measured distance, the corrected
                    distance if a correction is active, the spread of the readings, the environment, lighting,
                    target material and surface, your notes and the result. Environmental details are stored as
                    metadata only: the app applies no environmental correction formula, because none has been
                    validated here.
                  </p>
                  <a className="btn sm" href="/api/calibration/runs.csv?kind=field_test">Export field tests (CSV)</a>
                </div>}
          </div>
          <div className="card">
            <div className="spread"><h3>{tab === "field" ? "Field test records" : "Calibration runs"}</h3>
              <a className="btn sm" href={`/api/calibration/runs.csv?kind=${tab === "field" ? "field_test" : "calibration"}`}>Export CSV</a></div>
            <RunsTable runs={runs.filter((r) => r.kind === (tab === "field" ? "field_test" : "calibration"))} onDelete={del} />
          </div>
        </>
      )}

      {tab === "field" && <div style={{ marginTop: 14 }}><ObservationsCard /></div>}
      {tab === "geometry" && <GeometryTab cfg={cfg} patch={patch} />}
      {tab === "lidar" && <LidarTab cfg={cfg} patch={patch} />}
      {tab === "profiles" && <ProfilesTab onApplied={() => { api<Config>("/api/config").then(setCfg); reload(); }} />}

      <div className="faint" style={{ fontSize: 11.5, marginTop: 14 }}>
        Opening this page does not stop the sensors: scanning, detection and the alert levels keep running while
        you calibrate. Corrections never overwrite a stored raw measurement.
      </div>
    </>
  );
}
