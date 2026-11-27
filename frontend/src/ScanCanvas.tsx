import { useEffect, useRef, useState } from "react";
import { CAT_COLOR, Frame, LEVEL_COLOR, POS_NAME, RF, useLive } from "./api";

/** TF-Luna colours: Left blue, Right purple, Rear green. */
export const BEAM_COLOR: Record<string, string> = { L: "#7EA6E0", R: "#C3A1EC", B: "#8CC79A" };

export type Layers = { rejected: boolean; filtered: boolean; clusters: boolean; tracks: boolean; labels: boolean; trails: boolean; solid3d: boolean; ego: boolean };
export const DEFAULT_LAYERS: Layers = { rejected: false, filtered: true, clusters: true, tracks: true, labels: true, trails: true, solid3d: true, ego: true };

/** Your motorcycle, top-down, in metres (about 2.0 m long, 0.75 m across the mirrors), nose toward the sensor front. */
export function drawEgoBike(ctx: CanvasRenderingContext2D, ox: number, oy: number, scale: number, frontDeg: number,
  colors: { text: string; muted: string; faint: string; accent: string }, labels: boolean) {
  const th = (frontDeg * Math.PI) / 180;
  ctx.save();
  ctx.translate(ox, oy);
  ctx.rotate(Math.PI / 2 - th);                       // local -y (up) now points along the sensor's front
  ctx.scale(scale, scale);
  const rr = (x: number, y: number, w: number, h: number, r: number) => {
    ctx.beginPath(); ctx.moveTo(x - w / 2 + r, y - h / 2); ctx.arcTo(x + w / 2, y - h / 2, x + w / 2, y + h / 2, r);
    ctx.arcTo(x + w / 2, y + h / 2, x - w / 2, y + h / 2, r); ctx.arcTo(x - w / 2, y + h / 2, x - w / 2, y - h / 2, r);
    ctx.arcTo(x - w / 2, y - h / 2, x + w / 2, y - h / 2, r); ctx.closePath();
  };
  ctx.lineWidth = 1.5 / scale;
  ctx.strokeStyle = colors.muted;
  ctx.fillStyle = "rgba(20,19,18,.75)";
  rr(0, 0.66, 0.15, 0.62, 0.07); ctx.fill(); ctx.stroke();       // rear tyre
  rr(0, -0.7, 0.13, 0.58, 0.06); ctx.fill(); ctx.stroke();       // front tyre
  ctx.fillStyle = "rgba(244,235,221,.16)";
  rr(0, 0.08, 0.34, 1.0, 0.14); ctx.fill(); ctx.stroke();        // body + seat
  ctx.beginPath(); ctx.ellipse(0, -0.28, 0.16, 0.22, 0, 0, Math.PI * 2); ctx.fill(); ctx.stroke();   // tank
  ctx.beginPath(); ctx.moveTo(-0.36, -0.52); ctx.lineTo(0.36, -0.52); ctx.lineWidth = 3 / scale; ctx.stroke();   // handlebar
  ctx.fillStyle = colors.muted;
  for (const x of [-0.37, 0.37]) { ctx.beginPath(); ctx.arc(x, -0.55, 0.045, 0, Math.PI * 2); ctx.fill(); }      // mirrors
  ctx.fillStyle = colors.accent;
  ctx.beginPath(); ctx.arc(0, -1.0, 0.06, 0, Math.PI * 2); ctx.fill();                                            // headlight
  ctx.fillStyle = "#D9644A";
  ctx.fillRect(-0.06, 0.97, 0.12, 0.04);                                                                          // tail light
  ctx.restore();
  if (!labels) return;
  // FRONT / BACK / LEFT / RIGHT, kept upright and placed around the bike
  ctx.font = `600 10.5px ${css("--mono")}`;
  ctx.textAlign = "center";
  const put = (txt: string, angDeg: number, distM: number, col: string) => {
    const a = (angDeg * Math.PI) / 180;
    ctx.fillStyle = col;
    ctx.fillText(txt, ox + Math.cos(a) * distM * scale, oy - Math.sin(a) * distM * scale + 4);
  };
  put("FRONT", frontDeg, 1.45, colors.accent);
  put("BACK", frontDeg + 180, 1.6, colors.muted);
  put("LEFT", frontDeg + 90, 0.95, colors.muted);
  put("RIGHT", frontDeg - 90, 0.95, colors.muted);
  ctx.textAlign = "left";
}
/** Typical heights (m) used only to DRAW 3D blocks: the 2D LiDAR does not measure height. */
const HEIGHT_3D: Record<string, number> = { car: 1.45, motorcycle: 1.2, bicycle: 1.1, pedestrian: 1.7, unknown: 1.0 };

type Props = {
  frameRef: React.MutableRefObject<Frame | null>;
  rfRef?: React.MutableRefObject<RF | null>;
  rangeMax: number;
  layers: Layers;
  selected?: number | null;
  onSelect?: (trackId: number | null) => void;
  resetKey?: number;
  compact?: boolean;
  /** Called about once a second with the canvas's measured repaint rate (real frames, not a target). */
  onFps?: (fps: number) => void;
};

const css = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

/** 2D polar plot of a single-plane scan. World: metres, +x right, +y up, sensor at origin. */
export default function ScanCanvas({ frameRef, rfRef, rangeMax, layers, selected, onSelect, resetKey, compact, onFps }: Props) {
  const ref = useRef<HTMLCanvasElement>(null);
  const view = useRef({ zoom: 1, px: 0, py: 0 });
  const props = useRef({ rangeMax, layers, selected });
  props.current = { rangeMax, layers, selected };
  const [hover, setHover] = useState<{ x: number; y: number } | null>(null);
  const hoverRef = useRef(hover);
  hoverRef.current = hover;
  // Optimization Mode budget. DISPLAY ONLY: the full scan is still processed, logged and used for alerts;
  // this just limits how many points this canvas paints, how long trails are, and how often it redraws.
  const { status } = useLive();
  const budget = useRef(status?.optimization.budget);
  budget.current = status?.optimization.budget;
  const lastDraw = useRef(0);
  const fps = useRef({ frames: 0, t: performance.now(), value: 0 });

  useEffect(() => { view.current = { zoom: 1, px: 0, py: 0 }; }, [resetKey]);

  useEffect(() => {
    const cv = ref.current!;
    const ctx = cv.getContext("2d")!;
    let raf = 0, colors = readColors(), themeTick = 0;
    const draw = () => {
      raf = requestAnimationFrame(draw);
      // frame-rate budget: skip this repaint if the profile asks for fewer frames per second
      const maxFps = budget.current?.fps ?? 25;
      const nowMs = performance.now();
      if (nowMs - lastDraw.current < 1000 / maxFps - 1) return;
      lastDraw.current = nowMs;
      const fp = fps.current;
      fp.frames++;
      if (nowMs - fp.t >= 1000) { fp.value = (fp.frames * 1000) / (nowMs - fp.t); fp.frames = 0; fp.t = nowMs; onFps?.(fp.value); }
      if (++themeTick % 60 === 0) colors = readColors();
      const dpr = window.devicePixelRatio || 1;
      const w = cv.clientWidth, h = cv.clientHeight;
      if (cv.width !== w * dpr || cv.height !== h * dpr) { cv.width = w * dpr; cv.height = h * dpr; }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);
      const { rangeMax, layers, selected } = props.current;
      const v = view.current;
      const scale = (Math.min(w, h) / 2 - (compact ? 14 : 34)) / rangeMax * v.zoom;
      const cx = w / 2, cy = h / 2;
      const sx = (x: number) => cx + (x - v.px) * scale, sy = (y: number) => cy - (y - v.py) * scale;
      const ox = sx(0), oy = sy(0);

      // grid: range rings + bearing spokes
      const step = rangeMax <= 4 ? 0.5 : rangeMax <= 8 ? 1 : 2;
      ctx.lineWidth = 1;
      ctx.font = `10.5px ${css("--mono") || "monospace"}`;
      for (let r = step; r <= rangeMax + 1e-6; r += step) {
        const major = Math.abs(r % (step * 2)) < 1e-6 || r === rangeMax;
        ctx.strokeStyle = major ? colors.grid2 : colors.grid;
        ctx.beginPath(); ctx.arc(ox, oy, r * scale, 0, Math.PI * 2); ctx.stroke();
        if (major && !compact) { ctx.fillStyle = colors.faint; ctx.fillText(`${r} m`, ox + 4, oy - r * scale - 4); }
      }
      for (let a = 0; a < 360; a += 30) {
        const t = (a * Math.PI) / 180, R = rangeMax * scale;
        ctx.strokeStyle = a % 90 === 0 ? colors.grid2 : colors.grid;
        ctx.beginPath(); ctx.moveTo(ox, oy); ctx.lineTo(ox + Math.cos(t) * R, oy - Math.sin(t) * R); ctx.stroke();
        if (!compact) {
          ctx.fillStyle = colors.faint;
          ctx.textAlign = "center";
          ctx.fillText(`${a}°`, ox + Math.cos(t) * (R + 16), oy - Math.sin(t) * (R + 16) + 4);
          ctx.textAlign = "left";
        }
      }

      const f = frameRef.current;
      const veh = rfRef?.current?.vehicle;
      if (layers.ego) drawEgoBike(ctx, veh ? sx(veh.x) : ox, veh ? sy(veh.y) : oy, scale, veh?.front_deg ?? f?.front_deg ?? 90, colors, !compact);
      if (f) {
        const ps = Math.max(1.6, Math.min(3, scale / 70));
        if (layers.rejected) {
          ctx.fillStyle = colors.rejected;
          for (const [x, y] of f.rejected) ctx.fillRect(sx(x) - 1, sy(y) - 1, 2, 2);
        }
        // display-only decimation: draw every nth background point when the budget is smaller than the scan.
        // Foreground points (k >= 1, i.e. detected objects) are ALWAYS drawn in full - they are the safety-
        // relevant ones and must never thin out.
        const maxPts = budget.current?.max_points ?? 100000;
        const step = f.points.length > maxPts ? Math.ceil(f.points.length / maxPts) : 1;
        for (let i = 0; i < f.points.length; i++) {
          const [x, y, k] = f.points[i];
          if (k === 0 && (!layers.filtered || (step > 1 && i % step))) continue;
          ctx.fillStyle = k === 0 ? colors.point : k === 1 || !layers.clusters ? colors.fg : colors.cluster;
          ctx.fillRect(sx(x) - ps / 2, sy(y) - ps / 2, ps, ps);
        }
        if (layers.clusters) {
          ctx.setLineDash([3, 3]); ctx.strokeStyle = colors.faint;
          for (const c of f.clusters) {
            ctx.strokeRect(sx(c.xmin) - 4, sy(c.ymax) - 4, (c.xmax - c.xmin) * scale + 8, (c.ymax - c.ymin) * scale + 8);
          }
          ctx.setLineDash([]);
        }
        if (layers.tracks && layers.solid3d) {
          // 3D blocks rising from each object's footprint (oblique view); far objects first so near ones overlap
          for (const t of [...f.tracks].sort((a, b) => b.y - a.y)) {
            const col = CAT_COLOR[t.category] ?? colors.fg;
            const cxw = (t.box[0] + t.box[2]) / 2, cyw = (t.box[1] + t.box[3]) / 2;
            const hw = Math.max(0.15, (t.box[2] - t.box[0]) / 2), hh = Math.max(0.15, (t.box[3] - t.box[1]) / 2);
            const hgt = (HEIGHT_3D[t.category] ?? 1) * scale, dx = hgt * 0.32, dy = -hgt * 0.62;
            const base: [number, number][] = [[sx(cxw - hw), sy(cyw - hh)], [sx(cxw + hw), sy(cyw - hh)], [sx(cxw + hw), sy(cyw + hh)], [sx(cxw - hw), sy(cyw + hh)]];
            const top = base.map(([x, y]) => [x + dx, y + dy] as [number, number]);
            const quad = (q: [number, number][], a: number) => {
              ctx.beginPath(); q.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y))); ctx.closePath();
              ctx.globalAlpha = a; ctx.fillStyle = col; ctx.fill(); ctx.globalAlpha = Math.min(1, a + 0.45); ctx.strokeStyle = col; ctx.lineWidth = 1; ctx.stroke();
            };
            for (let i = 0; i < 4; i++) quad([base[i], base[(i + 1) % 4], top[(i + 1) % 4], top[i]], 0.14);
            quad(top, 0.32);
            ctx.globalAlpha = 1;
          }
        }
        if (layers.tracks) {
          for (const t of f.tracks) {
            const col = CAT_COLOR[t.category] ?? colors.fg;
            const sel = t.id === selected;
            if (layers.trails && t.trail.length > 1) {
              ctx.strokeStyle = col; ctx.globalAlpha = 0.45; ctx.lineWidth = 1.5;
              const trail = t.trail.slice(-(budget.current?.trail ?? 40));   // display-only history length
              ctx.beginPath(); trail.forEach(([x, y], i) => (i ? ctx.lineTo(sx(x), sy(y)) : ctx.moveTo(sx(x), sy(y)))); ctx.stroke();
              ctx.globalAlpha = 1;
            }
            const [x0, y0, x1, y1] = t.box;
            ctx.strokeStyle = col; ctx.lineWidth = sel ? 2.5 : 1.5;
            roundRect(ctx, sx(x0) - 6, sy(y1) - 6, (x1 - x0) * scale + 12, (y1 - y0) * scale + 12, 6);
            ctx.stroke();
            if (t.risk !== "CLEAR") {
              ctx.fillStyle = t.risk === "WARNING" ? colors.bad : colors.warn;
              ctx.beginPath(); ctx.arc(sx(x1) + 6, sy(y1) - 6, 3.5, 0, Math.PI * 2); ctx.fill();
            }
            if (t.heading != null && t.speed != null) {
              const hr = (t.heading * Math.PI) / 180, L = 14 + Math.min(t.speed, 15) * 3;
              ctx.beginPath(); ctx.moveTo(sx(t.x), sy(t.y)); ctx.lineTo(sx(t.x) + Math.cos(hr) * L, sy(t.y) - Math.sin(hr) * L); ctx.stroke();
            }
            if (layers.labels) {
              const label = `#${t.id} ${t.category}  ${(t.range_fused ?? t.range).toFixed(t.range_fused != null ? 2 : 1)} m${t.range_fused != null ? " LiDAR+TF" : t.fusion ? " ⚠ TF≠LiDAR" : ""}`;
              ctx.font = `600 11px ${css("--font")}`;
              const tw = ctx.measureText(label).width;
              const lift = layers.solid3d ? (HEIGHT_3D[t.category] ?? 1) * scale * 0.62 : 0;
              const lx = sx(x0) - 6, ly = sy(y1) - 26 - lift;
              ctx.fillStyle = colors.labelBg; roundRect(ctx, lx, ly, tw + 12, 18, 5); ctx.fill();
              ctx.fillStyle = colors.text; ctx.fillText(label, lx + 6, ly + 13);
            }
          }
        }
      }
      // the three TF-Lunas: ONE distance each, drawn as a ray from the sensor's mounting point (never a scan)
      const rf = rfRef?.current;
      if (rf && rf.state !== "disabled") {
        for (const b of rf.sensors) {
          const t = (b.angle * Math.PI) / 180, col = BEAM_COLOR[b.pos];
          const bx = sx(b.x), by = sy(b.y), len = (b.m ?? 8) * scale;   // no reading: dashed outline of its 8 m reach
          ctx.strokeStyle = col; ctx.lineWidth = b.m != null ? 2.5 : 1;
          ctx.globalAlpha = b.m != null ? 0.95 : 0.25; ctx.setLineDash(b.m != null ? [] : [3, 6]);
          ctx.beginPath(); ctx.moveTo(bx, by); ctx.lineTo(bx + Math.cos(t) * len, by - Math.sin(t) * len); ctx.stroke();
          ctx.setLineDash([]); ctx.globalAlpha = 1;
          ctx.fillStyle = col; ctx.fillRect(bx - 3, by - 3, 6, 6);                                  // the sensor itself
          if (b.m != null) {
            const ex = bx + Math.cos(t) * len, ey = by - Math.sin(t) * len;
            const lvl = rf.monitor?.sides[b.pos === "L" ? "left" : b.pos === "R" ? "right" : "rear"]?.level ?? 0;
            ctx.fillStyle = LEVEL_COLOR[lvl]; ctx.beginPath(); ctx.arc(ex, ey, 5, 0, Math.PI * 2); ctx.fill();
            if (!compact) { ctx.fillStyle = col; ctx.font = `600 11px ${css("--mono")}`; ctx.fillText(`${POS_NAME[b.pos]} ${b.m.toFixed(2)} m`, ex + 8, ey - 8); }
          }
        }
      }
      // sensor
      ctx.fillStyle = colors.accent;
      ctx.beginPath(); ctx.arc(ox, oy, 5, 0, Math.PI * 2); ctx.fill();
      ctx.strokeStyle = colors.accent; ctx.globalAlpha = 0.35; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.arc(ox, oy, 10, 0, Math.PI * 2); ctx.stroke(); ctx.globalAlpha = 1;
      const hv = hoverRef.current;
      if (hv && !compact) {
        const wx = (hv.x - cx) / scale + v.px, wy = -(hv.y - cy) / scale + v.py;
        const r = Math.hypot(wx, wy), b = (Math.atan2(wy, wx) * 180) / Math.PI;
        ctx.font = `11px ${css("--mono")}`; ctx.fillStyle = colors.muted;
        ctx.fillText(`x ${wx.toFixed(2)}  y ${wy.toFixed(2)}  r ${r.toFixed(2)} m  θ ${b.toFixed(1)}°`, 14, h - 34);
      }
    };
    draw();
    return () => cancelAnimationFrame(raf);
  }, [frameRef, rfRef, compact]);

  // zoom + pan + select
  useEffect(() => {
    const cv = ref.current!;
    let drag: { x: number; y: number; px: number; py: number; moved: boolean } | null = null;
    const scaleNow = () => (Math.min(cv.clientWidth, cv.clientHeight) / 2 - (compact ? 14 : 34)) / props.current.rangeMax * view.current.zoom;
    const wheel = (e: WheelEvent) => {
      e.preventDefault();
      view.current.zoom = Math.min(40, Math.max(0.5, view.current.zoom * Math.exp(-e.deltaY * 0.0015)));
    };
    const down = (e: PointerEvent) => { drag = { x: e.clientX, y: e.clientY, px: view.current.px, py: view.current.py, moved: false }; cv.setPointerCapture(e.pointerId); };
    const move = (e: PointerEvent) => {
      const r = cv.getBoundingClientRect();
      setHover({ x: e.clientX - r.left, y: e.clientY - r.top });
      if (!drag) return;
      const s = scaleNow();
      if (Math.hypot(e.clientX - drag.x, e.clientY - drag.y) > 3) drag.moved = true;
      view.current.px = drag.px - (e.clientX - drag.x) / s;
      view.current.py = drag.py + (e.clientY - drag.y) / s;
    };
    const up = (e: PointerEvent) => {
      if (drag && !drag.moved && onSelect) {
        const r = cv.getBoundingClientRect(), s = scaleNow(), v = view.current;
        const wx = (e.clientX - r.left - cv.clientWidth / 2) / s + v.px, wy = -(e.clientY - r.top - cv.clientHeight / 2) / s + v.py;
        const hit = frameRef.current?.tracks.find((t) => wx >= t.box[0] - 0.3 && wx <= t.box[2] + 0.3 && wy >= t.box[1] - 0.3 && wy <= t.box[3] + 0.3);
        onSelect(hit ? hit.id : null);
      }
      drag = null;
    };
    const leave = () => setHover(null);
    cv.addEventListener("wheel", wheel, { passive: false });
    cv.addEventListener("pointerdown", down); cv.addEventListener("pointermove", move);
    cv.addEventListener("pointerup", up); cv.addEventListener("pointerleave", leave);
    return () => {
      cv.removeEventListener("wheel", wheel); cv.removeEventListener("pointerdown", down);
      cv.removeEventListener("pointermove", move); cv.removeEventListener("pointerup", up); cv.removeEventListener("pointerleave", leave);
    };
  }, [frameRef, onSelect, compact]);

  return <canvas ref={ref} aria-label="360 degree LiDAR scan, top-down view" role="img" />;
}

function readColors() {
  return {
    grid: css("--grid"), grid2: css("--grid-2"), faint: css("--faint"), muted: css("--muted"), text: css("--text"),
    accent: css("--accent-hi"), point: css("--faint"), fg: css("--accent-hi"), cluster: css("--text"),
    rejected: "rgba(163,79,54,.55)", warn: css("--warn"), bad: css("--bad"), labelBg: css("--glass"),
  };
}

function roundRect(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  ctx.beginPath();
  ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
}
