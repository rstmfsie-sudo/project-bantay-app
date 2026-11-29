"""SQLite storage: detection history and the labeled research dataset."""
import json
import sqlite3
import threading
import time

from .config import DATA

DB_FILE = DATA / "bantay.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS detections (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, track_id INTEGER,
  category TEXT, method TEXT, confidence REAL, model_version TEXT,
  distance REAL, angle REAL, x REAL, y REAL, speed REAL, length REAL, n_points INTEGER, risk TEXT);
CREATE INDEX IF NOT EXISTS ix_det_ts ON detections(ts);
CREATE TABLE IF NOT EXISTS samples (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, label TEXT NOT NULL, track_id INTEGER,
  features TEXT NOT NULL, points TEXT NOT NULL, notes TEXT, source TEXT);

-- Alert history: one row per change of the overall level (not one per cycle).
CREATE TABLE IF NOT EXISTS alerts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, level INTEGER, label TEXT,
  side TEXT, nearest_m REAL, sensor TEXT, traffic_mode INTEGER, reasons TEXT, sides TEXT);
CREATE INDEX IF NOT EXISTS ix_alert_ts ON alerts(ts);

-- Web interface accounts. `hash` is an Argon2id (or stdlib scrypt) hash and is the ONLY form a password is
-- ever stored in: there is no clear-text column, and no endpoint returns this one. `must_change` is set on
-- the bootstrap account and blocks every route but the password change until it is cleared.
CREATE TABLE IF NOT EXISTS users (
  username TEXT PRIMARY KEY, hash TEXT NOT NULL, role TEXT NOT NULL,
  created REAL NOT NULL, changed REAL, last_login REAL, must_change INTEGER NOT NULL DEFAULT 0);

-- Calibration runs AND field tests (kind tells them apart). `raw` keeps every original reading: a
-- correction is never written back over a measurement.
CREATE TABLE IF NOT EXISTS calib_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, kind TEXT NOT NULL, sensor TEXT NOT NULL,
  reference_m REAL, n INTEGER, mean_m REAL, median_m REAL, stdev_m REAL, min_m REAL, max_m REAL,
  error_m REAL, corrected_m REAL, duration_s REAL, raw TEXT NOT NULL,
  environment TEXT, lighting TEXT, target_material TEXT, surface TEXT, notes TEXT, result TEXT);
CREATE INDEX IF NOT EXISTS ix_calib_ts ON calib_runs(ts);

-- Active correction model per TF-Luna. Raw measurements are untouched; this is applied on top.
-- `geom` is the sensor's mounting fingerprint when the correction was set: if the mounting values change
-- later, the correction is reported as OUTDATED instead of silently trusted.
CREATE TABLE IF NOT EXISTS corrections (
  sensor TEXT PRIMARY KEY, mode TEXT NOT NULL, points TEXT NOT NULL, updated REAL,
  status TEXT, note TEXT, geom TEXT);

-- Calibration profiles, versioned: saving the same name adds a version, so rollback is just loading an
-- older version. `data` is the full settings snapshot (JSON).
CREATE TABLE IF NOT EXISTS profiles (
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, kind TEXT, version INTEGER NOT NULL,
  created REAL NOT NULL, note TEXT, data TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_profile_name ON profiles(name, version);

-- FIELD OBSERVATIONS: one recorded real-world event, with the five kinds of information kept in SEPARATE
-- columns so they can never be confused with one another:
--   measured_*  what the sensors reported (raw, never edited afterwards)
--   derived_*   what the app computed from those measurements (closing speed, motion state, risk, track)
--   actual_*    what the RESEARCHER saw with their own eyes: the ground truth
--   model_*     what a model predicted at the time, which is NOT ground truth
--   quality / notes  the researcher's judgement of the record
CREATE TABLE IF NOT EXISTS observations (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, sensor TEXT, side TEXT,
  measured_m REAL, measured_raw_m REAL, measured_prev_m REAL, measured_source TEXT,
  derived_closing_mps REAL, derived_motion TEXT, derived_risk TEXT, derived_level INTEGER,
  derived_ttc_s REAL, track_id INTEGER,
  actual_target TEXT, actual_motion TEXT, actual_distance_m REAL, actual_behaviour TEXT,
  model_category TEXT, model_method TEXT, model_confidence REAL, model_motion TEXT, model_version TEXT,
  environment TEXT, lighting TEXT, weather TEXT, quality TEXT, notes TEXT, snapshot TEXT);
CREATE INDEX IF NOT EXISTS ix_obs_ts ON observations(ts);
"""
DET_COLS = ["id", "ts", "track_id", "category", "method", "confidence", "model_version",
            "distance", "angle", "x", "y", "speed", "length", "n_points", "risk", "range_fused"]


class _Result:
    def __init__(self, rows, lastrowid, rowcount=-1):
        self.rows, self.lastrowid, self.rowcount = rows, lastrowid, rowcount

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


class DB:
    def __init__(self, path=DB_FILE):
        self.lock = threading.Lock()
        self.con = sqlite3.connect(path, check_same_thread=False)
        self.con.execute("PRAGMA journal_mode=WAL")
        self.con.executescript(SCHEMA)
        try:   # added later: groups samples of one physical object (track ids restart each run)
            self.con.execute("ALTER TABLE samples ADD COLUMN session REAL")
        except sqlite3.OperationalError:
            pass
        try:   # added later: TF-Luna-confirmed distance of the object (NULL when no beam crossed it)
            self.con.execute("ALTER TABLE detections ADD COLUMN range_fused REAL")
        except sqlite3.OperationalError:
            pass
        try:   # 1.3.0: the LiDAR side of a cross-sensor run (kind "cross"), as JSON. NULL on every other kind.
            self.con.execute("ALTER TABLE calib_runs ADD COLUMN cross TEXT")
        except sqlite3.OperationalError:
            pass

    def _q(self, sql, args=()):
        """Run one statement and fetch its rows INSIDE the lock: the connection is shared by several threads, and
        reading a cursor after releasing the lock let another thread's statement wipe the result."""
        with self.lock:
            cur = self.con.execute(sql, args)
            rows = cur.fetchall()
            self.con.commit()
            return _Result(rows, cur.lastrowid, cur.rowcount)

    def add_detection(self, d: dict):
        self._q(f"INSERT INTO detections ({','.join(DET_COLS[1:])}) VALUES ({','.join('?' * (len(DET_COLS) - 1))})",
                [d.get(k) for k in DET_COLS[1:]])

    def detections(self, since=None, until=None, category=None, method=None, track_id=None,
                   limit=500, offset=0):
        where, args = [], []
        for col, op, v in (("ts", ">=", since), ("ts", "<=", until), ("category", "=", category),
                           ("method", "=", method), ("track_id", "=", track_id)):
            if v not in (None, ""):
                where.append(f"{col} {op} ?"); args.append(v)
        w = f"WHERE {' AND '.join(where)}" if where else ""
        total = self._q(f"SELECT COUNT(*) FROM detections {w}", args).fetchone()[0]
        rows = self._q(f"SELECT {','.join(DET_COLS)} FROM detections {w} ORDER BY ts DESC LIMIT ? OFFSET ?",
                       args + [limit, offset]).fetchall()
        return total, [dict(zip(DET_COLS, r)) for r in rows]

    def stats(self, since: float, bucket_s: int):
        by_cat = self._q("SELECT category, method, COUNT(DISTINCT track_id) FROM detections WHERE ts >= ? "
                         "GROUP BY category, method", (since,)).fetchall()
        series = self._q("SELECT CAST(ts / ? AS INTEGER) * ?, category, COUNT(DISTINCT track_id) "
                         "FROM detections WHERE ts >= ? GROUP BY 1, 2 ORDER BY 1",
                         (bucket_s, bucket_s, since)).fetchall()
        dist = self._q("SELECT CAST(distance AS INTEGER), COUNT(*) FROM detections WHERE ts >= ? "
                       "GROUP BY 1 ORDER BY 1", (since,)).fetchall()
        return {"by_category": [{"category": c, "method": m, "objects": n} for c, m, n in by_cat],
                "series": [{"t": t, "category": c, "objects": n} for t, c, n in series],
                "distance_hist": [{"m": m, "count": n} for m, n in dist]}

    def purge(self, retention_days: int):
        self._q("DELETE FROM detections WHERE ts < ?", (time.time() - retention_days * 86400,))

    # ---------------------------------------------------------------- dataset
    def add_sample(self, label, track_id, features, points, notes="", source="live", session=None):
        cur = self._q("INSERT INTO samples (ts, label, track_id, features, points, notes, source, session) "
                      "VALUES (?,?,?,?,?,?,?,?)",
                      (time.time(), label, track_id, json.dumps(features), json.dumps(points), notes, source, session))
        return cur.lastrowid

    def samples(self, label=None):
        sql = "SELECT id, ts, label, track_id, features, points, notes, source, session FROM samples"
        rows = self._q(sql + (" WHERE label = ?" if label else "") + " ORDER BY ts DESC",
                       (label,) if label else ()).fetchall()
        return [{"id": r[0], "ts": r[1], "label": r[2], "track_id": r[3], "features": json.loads(r[4]),
                 "points": json.loads(r[5]), "notes": r[6], "source": r[7],
                 "object": f"{r[8]}:{r[3]}"} for r in rows]

    def relabel_sample(self, sid, label):
        self._q("UPDATE samples SET label = ? WHERE id = ?", (label, sid))

    def relabel_object(self, session, track_id, label):
        self._q("UPDATE samples SET label = ? WHERE session = ? AND track_id = ?", (label, session, track_id))

    def dataset_summary(self):
        rows = self._q("SELECT label, COUNT(*), COUNT(DISTINCT session || ':' || track_id) "
                       "FROM samples GROUP BY label").fetchall()
        return {label: {"samples": n, "objects": o} for label, n, o in rows}

    def delete_sample(self, sid):
        self._q("DELETE FROM samples WHERE id = ?", (sid,))

    # ---------------------------------------------------------------- alert history
    def add_alert(self, ts: float, a: dict):
        """One row per change of the overall level. Records which side and sensor was nearest."""
        worst = max(a.get("sides", {}).values(), key=lambda s: (s["level"], -(s["nearest_m"] or 1e9)),
                    default=None) if a.get("sides") else None
        mon_side = (a.get("monitor") or {}).get("sides", {}).get(worst["side"]) if worst else None
        self._q("INSERT INTO alerts (ts, level, label, side, nearest_m, sensor, traffic_mode, reasons, sides) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (ts, a.get("level", a.get("S", 0)), a.get("label", ""), worst["side"] if worst else None,
                 worst["nearest_m"] if worst else None, (mon_side or {}).get("source"),
                 int(bool(a.get("traffic", {}).get("enabled"))), json.dumps(a.get("reasons", [])),
                 json.dumps(a.get("sides", {}))))

    ALERT_COLS = ["id", "ts", "level", "label", "side", "nearest_m", "sensor", "traffic_mode", "reasons"]

    def alerts(self, since=None, min_level=0, limit=500, offset=0):
        where, args = ["level >= ?"], [min_level]
        if since is not None:
            where.append("ts >= ?"); args.append(since)
        w = "WHERE " + " AND ".join(where)
        total = self._q(f"SELECT COUNT(*) FROM alerts {w}", args).fetchone()[0]
        rows = self._q(f"SELECT {','.join(self.ALERT_COLS)} FROM alerts {w} ORDER BY ts DESC LIMIT ? OFFSET ?",
                       args + [limit, offset]).fetchall()
        out = [dict(zip(self.ALERT_COLS, r)) for r in rows]
        for r in out:
            r["reasons"] = json.loads(r["reasons"] or "[]")
        return total, out

    def purge_alerts(self, retention_days: int):
        self._q("DELETE FROM alerts WHERE ts < ?", (time.time() - retention_days * 86400,))

    # ---------------------------------------------------------------- calibration
    CAL_COLS = ["id", "ts", "kind", "sensor", "reference_m", "n", "mean_m", "median_m", "stdev_m", "min_m",
                "max_m", "error_m", "corrected_m", "duration_s", "environment", "lighting",
                "target_material", "surface", "notes", "result", "cross"]

    def add_calib_run(self, row: dict) -> int:
        """`cross` holds the LiDAR side of a cross-sensor comparison; it is stored as JSON so that the
        comparison keeps BOTH sensors' own numbers instead of one reconciled value."""
        cols = self.CAL_COLS[1:] + ["raw"]
        row = dict(row)
        if isinstance(row.get("cross"), (dict, list)):
            row["cross"] = json.dumps(row["cross"])
        vals = [row.get(k) for k in self.CAL_COLS[1:]] + [json.dumps(row.get("raw", []))]
        return self._q(f"INSERT INTO calib_runs ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                       vals).lastrowid

    def calib_runs(self, kind=None, sensor=None, limit=500, with_raw=False):
        where, args = [], []
        for col, v in (("kind", kind), ("sensor", sensor)):
            if v:
                where.append(f"{col} = ?"); args.append(v)
        w = f"WHERE {' AND '.join(where)}" if where else ""
        cols = self.CAL_COLS + (["raw"] if with_raw else [])
        rows = self._q(f"SELECT {','.join(cols)} FROM calib_runs {w} ORDER BY ts DESC LIMIT ?",
                       args + [limit]).fetchall()
        out = [dict(zip(cols, r)) for r in rows]
        for r in out:
            if with_raw:
                r["raw"] = json.loads(r["raw"])
            if r.get("cross"):
                try:
                    r["cross"] = json.loads(r["cross"])
                except (TypeError, ValueError):
                    pass
        return out

    # ---------------------------------------------------------------- web accounts
    USER_COLS = ["username", "role", "created", "changed", "last_login", "must_change"]

    def user_count(self) -> int:
        return int(self._q("SELECT COUNT(*) FROM users").fetchone()[0])

    def add_user(self, username: str, pw_hash: str, role: str, must_change: bool = False) -> None:
        self._q("INSERT INTO users (username, hash, role, created, must_change) VALUES (?, ?, ?, ?, ?)",
                (username, pw_hash, role, time.time(), 1 if must_change else 0))

    def user(self, username: str) -> dict | None:
        """The full record INCLUDING the hash. Only auth code may call this; no endpoint returns it."""
        row = self._q("SELECT username, hash, role, created, changed, last_login, must_change "
                      "FROM users WHERE username = ?", (username,)).fetchone()
        if row is None:
            return None
        rec = dict(zip(["username", "hash", "role", "created", "changed", "last_login", "must_change"], row))
        rec["must_change"] = bool(rec["must_change"])
        return rec

    def users(self) -> list[dict]:
        """Every account WITHOUT its hash, which is what the interface is allowed to see."""
        rows = self._q(f"SELECT {','.join(self.USER_COLS)} FROM users ORDER BY created").fetchall()
        out = [dict(zip(self.USER_COLS, r)) for r in rows]
        for r in out:
            r["must_change"] = bool(r["must_change"])
        return out

    def set_password(self, username: str, pw_hash: str) -> None:
        self._q("UPDATE users SET hash = ?, changed = ?, must_change = 0 WHERE username = ?",
                (pw_hash, time.time(), username))

    def touch_login(self, username: str) -> None:
        self._q("UPDATE users SET last_login = ? WHERE username = ?", (time.time(), username))

    def set_role(self, username: str, role: str) -> None:
        self._q("UPDATE users SET role = ? WHERE username = ?", (role, username))

    def delete_user(self, username: str) -> int:
        return self._q("DELETE FROM users WHERE username = ?", (username,)).rowcount

    # ---------------------------------------------------------------- field observations
    OBS_COLS = ["id", "ts", "sensor", "side", "measured_m", "measured_raw_m", "measured_prev_m",
                "measured_source", "derived_closing_mps", "derived_motion", "derived_risk", "derived_level",
                "derived_ttc_s", "track_id", "actual_target", "actual_motion", "actual_distance_m",
                "actual_behaviour", "model_category", "model_method", "model_confidence", "model_motion",
                "model_version", "environment", "lighting", "weather", "quality", "notes"]

    def add_observation(self, row: dict) -> int:
        cols = self.OBS_COLS[1:] + ["snapshot"]
        vals = [row.get(k) for k in self.OBS_COLS[1:]] + [json.dumps(row.get("snapshot") or {})]
        return self._q(f"INSERT INTO observations ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                       vals).lastrowid

    def observations(self, limit=500, with_snapshot=False):
        cols = self.OBS_COLS + (["snapshot"] if with_snapshot else [])
        rows = self._q(f"SELECT {','.join(cols)} FROM observations ORDER BY ts DESC LIMIT ?",
                       (limit,)).fetchall()
        out = [dict(zip(cols, r)) for r in rows]
        for r in out:
            if with_snapshot:
                r["snapshot"] = json.loads(r["snapshot"] or "{}")
        return out

    def update_observation(self, oid: int, fields: dict) -> int:
        """Label or correct a record. Only the researcher's own columns may be changed: a measured value
        and anything the app derived from it are never rewritten to match a preferred result."""
        allowed = [c for c in ("actual_target", "actual_motion", "actual_distance_m", "actual_behaviour",
                               "environment", "lighting", "weather", "quality", "notes") if c in fields]
        if not allowed:
            raise ValueError("nothing to update: measured and derived values cannot be edited")
        self._q(f"UPDATE observations SET {','.join(f'{c} = ?' for c in allowed)} WHERE id = ?",
                [fields[c] for c in allowed] + [oid])
        return oid

    def delete_observation(self, oid: int):
        self._q("DELETE FROM observations WHERE id = ?", (oid,))

    def delete_calib_run(self, rid: int):
        self._q("DELETE FROM calib_runs WHERE id = ?", (rid,))

    # ---------------------------------------------------------------- corrections
    def set_correction(self, sensor: str, mode: str, points: list, status: str, note="", geom=""):
        self._q("INSERT INTO corrections (sensor, mode, points, updated, status, note, geom) "
                "VALUES (?,?,?,?,?,?,?) "
                "ON CONFLICT(sensor) DO UPDATE SET mode=excluded.mode, points=excluded.points, "
                "updated=excluded.updated, status=excluded.status, note=excluded.note, geom=excluded.geom",
                (sensor, mode, json.dumps(points), time.time(), status, note, geom))

    def corrections(self) -> dict:
        rows = self._q("SELECT sensor, mode, points, updated, status, note, geom FROM corrections").fetchall()
        return {r[0]: {"sensor": r[0], "mode": r[1], "points": json.loads(r[2]), "updated": r[3],
                       "status": r[4], "note": r[5], "geom": r[6]} for r in rows}

    def delete_correction(self, sensor: str):
        self._q("DELETE FROM corrections WHERE sensor = ?", (sensor,))

    # ---------------------------------------------------------------- profiles
    def save_profile(self, name: str, kind: str, data: dict, note="") -> dict:
        v = (self._q("SELECT MAX(version) FROM profiles WHERE name = ?", (name,)).fetchone()[0] or 0) + 1
        pid = self._q("INSERT INTO profiles (name, kind, version, created, note, data) VALUES (?,?,?,?,?,?)",
                      (name, kind, v, time.time(), note, json.dumps(data))).lastrowid
        return {"id": pid, "name": name, "kind": kind, "version": v}

    def profiles(self) -> list:
        """Newest version of each profile, with the version list for rollback."""
        rows = self._q("SELECT id, name, kind, version, created, note FROM profiles "
                       "ORDER BY name, version DESC").fetchall()
        out: dict[str, dict] = {}
        for pid, name, kind, ver, created, note in rows:
            p = out.setdefault(name, {"name": name, "kind": kind, "id": pid, "version": ver,
                                      "created": created, "note": note, "versions": []})
            p["versions"].append({"id": pid, "version": ver, "created": created, "note": note})
        return list(out.values())

    def profile(self, pid: int) -> dict | None:
        r = self._q("SELECT id, name, kind, version, created, note, data FROM profiles WHERE id = ?",
                    (pid,)).fetchone()
        if not r:
            return None
        return {"id": r[0], "name": r[1], "kind": r[2], "version": r[3], "created": r[4], "note": r[5],
                "data": json.loads(r[6])}

    def latest_profile(self, name: str) -> dict | None:
        r = self._q("SELECT id FROM profiles WHERE name = ? ORDER BY version DESC LIMIT 1", (name,)).fetchone()
        return self.profile(r[0]) if r else None

    def delete_profile(self, name: str):
        self._q("DELETE FROM profiles WHERE name = ?", (name,))
