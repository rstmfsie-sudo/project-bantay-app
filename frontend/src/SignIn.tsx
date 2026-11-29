import { useEffect, useState } from "react";
import { api, AuthState, setCsrf } from "./api";

/** The mark, inlined rather than imported from App.tsx, which imports this file. */
function Mark({ size = 26 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 256 256" aria-hidden>
      <path fill="#C96F4A" d="M36 204V144A92 92 0 0 1 220 144V204H176V144A48 48 0 0 0 80 144V204Z" />
      <circle fill="#E58A52" cx="128" cy="144" r="26" />
    </svg>
  );
}

/** Sign-in and the forced first password change.
 *
 * The shell renders this INSTEAD of the application whenever `/api/auth/state` says there is no session, or
 * says the bootstrap password still has to be changed. That is deliberate: the backend already refuses every
 * route in both cases, so showing a disabled-looking app would only invite the question of what is still
 * live behind it.
 *
 * It also shows, before anyone signs in, what this login does and does not protect. A working login form is
 * not security, and the gaps are worth reading while deciding whether to put the app on a network at all.
 */
export default function SignIn({ state, onDone }: { state: AuthState; onDone: (s: AuthState) => void }) {
  const mustChange = state.signed_in && state.must_change_password;
  const [username, setUsername] = useState(state.username ?? "admin");
  const [password, setPassword] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [showGaps, setShowGaps] = useState(false);

  useEffect(() => { setErr(null); }, [mustChange]);

  const refresh = async () => {
    const s = await api<AuthState>("/api/auth/state");
    setCsrf(s.csrf);
    onDone(s);
  };

  const submitLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setErr(null);
    try {
      const r = await api<{ csrf: string }>("/api/auth/login", { method: "POST", json: { username, password } });
      setCsrf(r.csrf);
      setPassword("");
      await refresh();
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };

  const submitChange = async (e: React.FormEvent) => {
    e.preventDefault();
    if (next !== again) { setErr("The two new passwords do not match"); return; }
    setBusy(true); setErr(null);
    try {
      const r = await api<{ csrf: string }>("/api/auth/password",
        { method: "POST", json: { current_password: password, new_password: next } });
      setCsrf(r.csrf);
      setPassword(""); setNext(""); setAgain("");
      await refresh();
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };

  const sec = state.security;
  return (
    <div className="auth-wrap">
      <div className="card auth-card">
        <div className="brand" style={{ marginBottom: 4 }}>
          <Mark size={26} /><span className="brand-name"><small>PROJECT</small>B.A.N.T.A.Y.</span>
        </div>
        <div className="faint" style={{ fontSize: 12, marginBottom: 16 }}>Never Ride Blind</div>

        {mustChange ? (
          <form onSubmit={submitChange}>
            <h3 style={{ marginTop: 0 }}>Choose a password</h3>
            <p className="muted" style={{ marginTop: 0, fontSize: 12.5 }}>
              This account still has its starting password, so the rest of the app is closed until you
              replace it. At least 8 characters, and not the starting one.
            </p>
            <div className="row">
              <label htmlFor="cur">Current password</label>
              <input id="cur" type="password" autoComplete="current-password" value={password}
                     onChange={(e) => setPassword(e.target.value)} required />
            </div>
            <div className="row">
              <label htmlFor="new">New password</label>
              <input id="new" type="password" autoComplete="new-password" value={next}
                     onChange={(e) => setNext(e.target.value)} required minLength={8} />
            </div>
            <div className="row">
              <label htmlFor="again">New password again</label>
              <input id="again" type="password" autoComplete="new-password" value={again}
                     onChange={(e) => setAgain(e.target.value)} required minLength={8} />
            </div>
            {err && <div className="chip bad" style={{ marginBottom: 10 }}>{err}</div>}
            <button className="btn primary" type="submit" disabled={busy} style={{ width: "100%" }}>
              {busy ? "Saving…" : "Save and continue"}
            </button>
          </form>
        ) : (
          <form onSubmit={submitLogin}>
            <h3 style={{ marginTop: 0 }}>Sign in</h3>
            <div className="row">
              <label htmlFor="user">Username</label>
              <input id="user" autoComplete="username" value={username}
                     onChange={(e) => setUsername(e.target.value)} required />
            </div>
            <div className="row">
              <label htmlFor="pw">Password</label>
              <input id="pw" type="password" autoComplete="current-password" value={password}
                     onChange={(e) => setPassword(e.target.value)} required />
            </div>
            {err && <div className="chip bad" style={{ marginBottom: 10 }}>{err}</div>}
            <button className="btn primary" type="submit" disabled={busy} style={{ width: "100%" }}>
              {busy ? "Signing in…" : "Sign in"}
            </button>
          </form>
        )}

        <hr style={{ margin: "16px 0", border: 0, borderTop: "1px solid var(--line)" }} />
        <div className="auth-note">
          <div><b>{sec.lan_enabled ? "Local network access is ON" : "This computer only"}</b> — {sec.bind}</div>
          {!!state.addresses.urls.length && (
            <div className="mono" style={{ marginTop: 4 }}>{state.addresses.urls.join("  ·  ")}</div>
          )}
          <div style={{ marginTop: 6 }}>
            Passwords are stored only as {sec.algorithm} hashes. Cookie: {sec.cookie}.
          </div>
          <button className="btn sm" style={{ marginTop: 8 }} onClick={() => setShowGaps(!showGaps)}>
            {showGaps ? "Hide" : "What this does not protect"}
          </button>
          {showGaps && (
            <div style={{ marginTop: 8 }}>
              <div style={{ marginBottom: 6 }}>{sec.note}</div>
              <b>Covered</b>
              <ul style={{ margin: "4px 0 8px", paddingLeft: 18 }}>
                {sec.covered.map((x) => <li key={x}>{x}</li>)}
              </ul>
              <b>Not covered</b>
              <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>
                {sec.not_covered.map((x) => <li key={x}>{x}</li>)}
              </ul>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
