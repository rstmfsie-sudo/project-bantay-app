import { useCallback, useEffect, useRef, useState } from "react";
import { Alert } from "./api";

/** Audible proximity warning (Web Audio).
 *
 * The BACKEND decides when a warning should sound: its 10 Hz alert loop increments `alert.audio.play_seq`
 * at the configured interval for the current level, and Traffic Mode may hold back a repeat. This hook
 * only plays one pattern per new `play_seq`. That means:
 *   - no beep per incoming sensor packet (the sequence number moves at the alert interval, not the data rate),
 *   - no overlapping loops (one pattern at a time, the previous one is stopped before a new one starts),
 *   - a level change takes effect immediately (the backend bumps the sequence on any rise),
 *   - CRITICAL has priority: it pre-empts a playing lower-level pattern.
 * Muting only stops the sound. Detection, levels and the visual warnings are computed in the backend and
 * are unaffected.
 */
const PATTERN: Record<number, { freq: number[]; beats: number; gap: number }> = {
  1: { freq: [587], beats: 1, gap: 0.16 },          // WARNING  one soft note
  2: { freq: [740, 740], beats: 2, gap: 0.14 },     // DANGER   two quicker notes
  3: { freq: [988, 1245, 988], beats: 3, gap: 0.1 },// CRITICAL urgent triplet, highest pitch
};

export type AudioState = { ready: boolean; blocked: boolean; lastPlayed: number | null };

export function useAlertSound(alert: Alert, enabled: boolean, volume: number, beepMs = 90) {
  const ctxRef = useRef<AudioContext | null>(null);
  const nodesRef = useRef<{ osc: OscillatorNode; gain: GainNode }[]>([]);
  const lastSeq = useRef<number | null>(null);
  const [state, setState] = useState<AudioState>({ ready: false, blocked: true, lastPlayed: null });

  const ensureCtx = useCallback(() => {
    if (!ctxRef.current) {
      try { ctxRef.current = new AudioContext(); } catch { return null; }
    }
    const ctx = ctxRef.current;
    if (ctx.state === "suspended") void ctx.resume();
    setState((s) => ({ ...s, ready: true, blocked: ctx.state !== "running" }));
    return ctx;
  }, []);

  // Browsers block audio until the user interacts with the page: unlock on the first click or key.
  useEffect(() => {
    const unlock = () => ensureCtx();
    window.addEventListener("pointerdown", unlock);
    window.addEventListener("keydown", unlock);
    return () => { window.removeEventListener("pointerdown", unlock); window.removeEventListener("keydown", unlock); };
  }, [ensureCtx]);

  const stopAll = useCallback(() => {
    for (const n of nodesRef.current) {
      try { n.gain.gain.cancelScheduledValues(0); n.osc.stop(); } catch { /* already stopped */ }
    }
    nodesRef.current = [];
  }, []);

  const play = useCallback((level: number, vol: number, ms: number) => {
    const ctx = ctxRef.current;
    if (!ctx || ctx.state !== "running" || !PATTERN[level]) return false;
    stopAll();                                               // never overlap two patterns
    const p = PATTERN[level];
    const peak = 0.09 * Math.max(0, Math.min(1, vol)) * (level >= 3 ? 1.6 : 1);
    const dur = Math.max(0.02, ms / 1000);
    p.freq.forEach((f, i) => {
      const t = ctx.currentTime + i * (dur + p.gap);
      const osc = ctx.createOscillator(), gain = ctx.createGain();
      osc.type = level >= 3 ? "square" : "sine";             // square carries better for CRITICAL
      osc.frequency.value = f;
      gain.gain.setValueAtTime(0, t);
      gain.gain.linearRampToValueAtTime(peak, t + 0.012);
      gain.gain.setValueAtTime(peak, t + dur);
      gain.gain.exponentialRampToValueAtTime(0.0001, t + dur + 0.09);
      osc.connect(gain).connect(ctx.destination);
      osc.start(t); osc.stop(t + dur + 0.1);
      nodesRef.current.push({ osc, gain });
    });
    return true;
  }, [stopAll]);

  const audio = alert.audio;
  useEffect(() => {
    if (!audio) return;
    if (lastSeq.current === null) { lastSeq.current = audio.play_seq; return; }   // don't beep on page load
    if (audio.play_seq === lastSeq.current) return;
    lastSeq.current = audio.play_seq;
    if (!enabled || audio.level === 0) { stopAll(); return; }
    const ctx = ensureCtx();
    if (!ctx) return;
    if (play(audio.level, volume, beepMs)) setState((s) => ({ ...s, lastPlayed: Date.now(), blocked: false }));
    else setState((s) => ({ ...s, blocked: true }));
  }, [audio?.play_seq, audio?.level, enabled, volume, beepMs, play, ensureCtx, stopAll]); // eslint-disable-line react-hooks/exhaustive-deps

  // stop at once when the alert clears or sound is switched off
  useEffect(() => { if (!enabled || (audio?.level ?? 0) === 0) stopAll(); }, [enabled, audio?.level, stopAll]);

  /** Audio test button: plays one pattern of the chosen level without touching the alert state. */
  const test = useCallback((level = 1) => {
    const ctx = ensureCtx();
    if (!ctx) return false;
    const ok = play(level, volume, beepMs);
    setState((s) => ({ ...s, blocked: !ok, lastPlayed: ok ? Date.now() : s.lastPlayed }));
    return ok;
  }, [ensureCtx, play, volume, beepMs]);

  return { ...state, test, unlock: ensureCtx };
}
