"""FastAPI app: REST for control/history, one WebSocket for live frames. Serves the built frontend."""
from __future__ import annotations

import asyncio
import csv
import hmac
import io
import json
import logging
import time
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import auth, calibration
from .classify import CATEGORIES, ML_FEATURES
from .config import DATA, ROOT
from .engine import Engine

engine = Engine()
sessions = auth.Sessions()
_by_user = auth.RateLimiter()
_by_addr = auth.RateLimiter()
COOKIE = "bantay_session"
log = logging.getLogger("bantay.auth")


def _limits(cfg=None):
    """Keep the limiter and session lifetimes in step with Settings, without a restart."""
    cfg = cfg or engine.cfg.get()
    for rl in (_by_user, _by_addr):
        rl.limit, rl.window_s = int(cfg["web_login_attempts"]), float(cfg["web_login_window_s"])
    sessions.ttl_s = float(cfg["web_session_hours"]) * 3600
    sessions.idle_s = float(cfg["web_idle_hours"]) * 3600


def ensure_bootstrap_account() -> dict:
    """Create the single administrator on first run, from BANTAY_INITIAL_ADMIN_PASSWORD.

    The password is hashed immediately and `must_change` is set, so the bootstrap value cannot survive a
    first login. It is never stored in clear and never written to the log.
    """
    if engine.db.user_count():
        return {"created": False}
    pw, source = auth.initial_password(DATA)
    engine.db.add_user("admin", auth.hash_password(pw), auth.ADMIN, must_change=True)
    log.warning("Created the 'admin' account from %s. It must be changed at first login.", source)
    return {"created": True, "username": "admin", "source": source}


@asynccontextmanager
async def lifespan(_app):
    ensure_bootstrap_account()
    _limits()
    engine.start()
    yield


app = FastAPI(title="BANTAY LiDAR", docs_url="/api/docs", lifespan=lifespan)

# Reachable without a session. Everything else needs one, including the WebSocket.
PUBLIC = ("/api/auth/login", "/api/auth/state", "/api/auth/logout")
# Reachable while the bootstrap password still has to be changed.
DURING_MUST_CHANGE = ("/api/auth/password", "/api/auth/logout", "/api/auth/state")
# A MONITORING USER may read. Writing - hardware, calibration, thresholds, accounts, models - needs ADMIN.
READ_METHODS = ("GET", "HEAD", "OPTIONS")


def current(request: Request) -> dict | None:
    return sessions.get(request.cookies.get(COOKIE))


def require(request: Request) -> dict:
    s = current(request)
    if s is None:
        raise HTTPException(401, "Sign in to use BANTAY")
    return s


def require_admin(request: Request) -> dict:
    s = require(request)
    if s["role"] not in auth.WRITE_ROLES:
        raise HTTPException(403, "A monitoring user cannot change this. Sign in as an administrator.")
    return s


@app.middleware("http")
async def guard(request: Request, call_next):
    """ONE place decides who may reach what, so a new route cannot be left unprotected by accident."""
    path = request.url.path
    if not path.startswith("/api/") or path in PUBLIC or path.startswith("/api/docs") \
            or path.startswith("/api/openapi"):
        return await call_next(request)
    s = current(request)
    if s is None:
        return JSONResponse({"detail": "Sign in to use BANTAY"}, status_code=401)
    user = engine.db.user(s["username"])
    if user and user["must_change"] and path not in DURING_MUST_CHANGE:
        return JSONResponse({"detail": "Change the bootstrap password before using the rest of the app",
                             "must_change": True}, status_code=403)
    if request.method not in READ_METHODS:
        if s["role"] not in auth.WRITE_ROLES:
            return JSONResponse({"detail": "A monitoring user cannot change this."}, status_code=403)
        # CSRF: a browser sends the cookie by itself, so a state-changing request must also carry the
        # per-session token, which a cross-site page cannot read.
        sent = request.headers.get("x-bantay-csrf")
        if not sent:
            return JSONResponse({"detail": "Missing session token. Reload the page."}, status_code=403)
        if not hmac.compare_digest(sent, s["csrf"]):
            return JSONResponse({"detail": "Stale session token. Reload the page."}, status_code=403)
    return await call_next(request)


def _cookie(resp: Response, token: str, cfg: dict) -> None:
    resp.set_cookie(COOKIE, token, httponly=True, samesite="lax", secure=bool(cfg["web_https"]),
                    max_age=int(float(cfg["web_session_hours"]) * 3600), path="/")


class Login(BaseModel):
    username: str = "admin"
    password: str = ""


class NewPassword(BaseModel):
    current_password: str = ""
    new_password: str = ""


@app.get("/api/auth/state")
def auth_state(request: Request):
    """Who is signed in, and what this login does and does not protect. Safe without a session."""
    cfg = engine.cfg.get()
    s = current(request)
    user = engine.db.user(s["username"]) if s else None
    return {
        "signed_in": s is not None,
        "username": s["username"] if s else None,
        "role": s["role"] if s else None,
        "csrf": s["csrf"] if s else None,
        "must_change_password": bool(user and user["must_change"]),
        "security": auth.summary(cfg, engine.db.user_count(), sessions.count(),
                                 bool(user and user["must_change"])),
        "addresses": engine.lan_addresses(cfg),
    }


@app.post("/api/auth/login")
def login(b: Login, request: Request, response: Response):
    cfg = engine.cfg.get()
    _limits(cfg)
    addr = (request.client.host if request.client else "?") or "?"
    name = (b.username or "").strip().lower()[:64]
    for rl, key in ((_by_addr, addr), (_by_user, name)):
        ok, wait = rl.check(key)
        if not ok:
            raise HTTPException(429, f"Too many attempts. Try again in {int(wait) + 1} s.")
    user = engine.db.user(name)
    if user is None or not auth.verify_password(user["hash"], b.password):
        _by_addr.record_failure(addr)
        _by_user.record_failure(name)
        # One message for both cases: different wording would reveal whether the account exists.
        raise HTTPException(401, "Wrong username or password")
    _by_addr.clear(addr)
    _by_user.clear(name)
    engine.db.touch_login(name)
    token = sessions.create(name, user["role"])
    _cookie(response, token, cfg)
    return {"signed_in": True, "username": name, "role": user["role"],
            "csrf": sessions.get(token)["csrf"], "must_change_password": bool(user["must_change"])}


@app.post("/api/auth/logout")
def logout(request: Request, response: Response):
    sessions.drop(request.cookies.get(COOKIE))
    response.delete_cookie(COOKIE, path="/")
    return {"signed_in": False}


@app.post("/api/auth/password")
def change_password(b: NewPassword, request: Request, response: Response):
    s = require(request)
    user = engine.db.user(s["username"])
    if user is None:
        raise HTTPException(401, "Sign in again")
    if not auth.verify_password(user["hash"], b.current_password):
        raise HTTPException(401, "The current password is wrong")
    problem = auth.password_problem(b.new_password, user["hash"])
    if problem:
        raise HTTPException(400, problem)
    engine.db.set_password(s["username"], auth.hash_password(b.new_password))
    auth.clear_first_password(DATA)     # the generated-password file has served its purpose
    # Every session of this account goes, including this one: a password change must not leave an older
    # browser signed in.
    sessions.drop_user(s["username"])
    token = sessions.create(s["username"], user["role"])
    _cookie(response, token, engine.cfg.get())
    return {"changed": True, "username": s["username"], "csrf": sessions.get(token)["csrf"],
            "must_change_password": False}


@app.get("/api/auth/users")
def list_users(_s: dict = Depends(require_admin)):
    """Accounts without their hashes. Administrator only."""
    return engine.db.users()


def csv_response(rows: list[dict], cols: list[str], name: str):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader(); w.writerows(rows)
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ---------------------------------------------------------------- status / config
@app.get("/api/status")
def status():
    return engine.status()


@app.get("/api/config")
def get_config():
    return engine.cfg.get()


@app.patch("/api/config")
def patch_config(patch: dict):
    if "source" in patch and patch["source"] not in ("serial", "replay", "simulation"):
        raise HTTPException(400, "source must be serial, replay or simulation")
    if "classifier" in patch and patch["classifier"] not in ("rules", "ml", "nn"):
        raise HTTPException(400, "classifier must be rules, ml or nn")
    if "opt_profile" in patch and patch["opt_profile"] not in ("auto", "performance", "balanced", "quality"):
        raise HTTPException(400, "opt_profile must be auto, performance, balanced or quality")
    try:
        cfg = engine.cfg.update(patch)
    except (KeyError, ValueError, TypeError) as e:
        raise HTTPException(400, f"Invalid setting: {e}")
    if {"source", "port", "baud", "lidar_enabled"} & patch.keys():
        engine.driver.restart()
    if {"rf_enabled", "rf_port"} & patch.keys():
        engine.rf.reconnect()     # release the current port; the link thread reopens per the new settings
    if {"source", "replay_file"} & patch.keys():
        engine.replay.play()
    return cfg


@app.post("/api/lidar/reconnect")
def reconnect():
    engine.driver.restart()
    return {"ok": True}


# ---------------------------------------------------------------- hardware connect / disconnect
@app.post("/api/lidar/connect")
def lidar_connect(body: dict | None = None):
    """Open (or reopen) the YDLIDAR port. `port` is optional; "auto" picks the only non-Pico port."""
    patch = {"lidar_enabled": True}
    if body and body.get("port"):
        patch["port"] = str(body["port"])
    engine.cfg.update(patch)
    engine.driver.restart()
    return engine.status()["lidar"]


@app.post("/api/lidar/disconnect")
def lidar_disconnect():
    """Release the YDLIDAR serial port without stopping the app. Detection of the TF-Lunas keeps running."""
    engine.cfg.update({"lidar_enabled": False})
    engine.driver.restart()
    return engine.status()["lidar"]


@app.post("/api/pico/connect")
def pico_connect(body: dict | None = None):
    patch = {"rf_enabled": True}
    if body and body.get("port"):
        patch["rf_port"] = str(body["port"])
    engine.cfg.update(patch)
    engine.rf.reconnect()
    return {**engine.rf.status.__dict__, "sensors": engine.rf.views()}


@app.post("/api/pico/disconnect")
def pico_disconnect():
    """Release the Pico's USB serial port. All three TF-Lunas share it, so all three go offline."""
    engine.cfg.update({"rf_enabled": False})
    engine.rf.reconnect()
    return {**engine.rf.status.__dict__, "sensors": engine.rf.views()}


@app.post("/api/pico/reconnect")
def pico_reconnect():
    engine.rf.reconnect()
    return {"ok": True, "note": "Port closed; the link thread reopens it within a second."}


class Freq(BaseModel):
    hz: float


@app.post("/api/lidar/frequency")
def set_frequency(f: Freq):
    if not 6.0 <= f.hz <= 12.0:   # manufacturer range
        raise HTTPException(400, "T-mini Plus scan frequency range is 6-12 Hz")
    engine.driver.request_frequency(f.hz)
    return {"ok": True, "note": "Scanning restarts; the sensor only accepts frequency commands while idle."}


@app.post("/api/background/reset")
def reset_background():
    """Forget the scene and rebuild it (e.g. after moving the sensor). Takes ~10 s."""
    engine.bg.reset()
    return {"ok": True}


@app.get("/api/recordings")
def recordings():
    files = sorted((DATA / "recordings").glob("*.jsonl"), reverse=True)
    return [{"name": p.name, "bytes": p.stat().st_size, "modified": p.stat().st_mtime} for p in files]


@app.post("/api/replay/play")
def replay_play():
    engine.replay.play()
    return {"ok": True}


class ReplayCtl(BaseModel):
    action: str            # play | pause | step | seek | speed
    value: float = 1


@app.post("/api/replay/control")
def replay_control(c: ReplayCtl):
    r = engine.replay
    try:
        {"play": lambda: r.play(), "pause": lambda: r.pause(), "step": lambda: r.step(c.value),
         "seek": lambda: r.seek(c.value), "speed": lambda: r.set_speed(c.value)}[c.action]()
    except KeyError:
        raise HTTPException(400, "action must be play, pause, step, seek or speed")
    except ValueError as e:
        raise HTTPException(400, str(e))
    return r.state()


# ---------------------------------------------------------------- history / analytics
@app.get("/api/detections")
def detections(since: float | None = None, until: float | None = None, category: str | None = None,
               method: str | None = None, track_id: int | None = None, limit: int = 200, offset: int = 0):
    total, rows = engine.db.detections(since, until, category, method, track_id, min(limit, 5000), offset)
    return {"total": total, "rows": rows}


@app.get("/api/detections.csv")
def detections_csv(since: float | None = None, until: float | None = None, category: str | None = None,
                   method: str | None = None):
    from .db import DET_COLS
    _, rows = engine.db.detections(since, until, category, method, None, 10**7, 0)
    return csv_response(rows, DET_COLS, "bantay-detections.csv")


@app.get("/api/stats")
def stats(hours: float = 24):
    bucket = 60 if hours <= 2 else 600 if hours <= 48 else 3600
    return engine.db.stats(time.time() - hours * 3600, bucket) | {"bucket_s": bucket}


@app.get("/api/alerts")
def alert_history(since: float | None = None, min_level: int = 0, limit: int = 200, offset: int = 0):
    total, rows = engine.db.alerts(since, min_level, min(limit, 5000), offset)
    return {"total": total, "rows": rows}


@app.get("/api/alerts.csv")
def alerts_csv(since: float | None = None, min_level: int = 0):
    _, rows = engine.db.alerts(since, min_level, 10**7, 0)
    for r in rows:
        r["reasons"] = "; ".join(r["reasons"])
    return csv_response(rows, engine.db.ALERT_COLS, "bantay-alerts.csv")


# ---------------------------------------------------------------- calibration
@app.get("/api/calibration")
def calibration_status():
    return {"sensors": engine.calibration_status(), "job": {k: v for k, v in engine.cal_job.items()},
            "modes": list(calibration.MODES), "validate_tol_m": calibration.VALIDATE_TOL_M}


class CalRun(BaseModel):
    sensor: str                       # L | R | B
    kind: str = "calibration"         # calibration | field_test
    reference_m: float | None = None  # the measured, known distance to the target
    duration_s: float = 10.0
    environment: str = ""             # indoor | outdoor | other (free text, stored as metadata)
    lighting: str = ""
    target_material: str = ""
    surface: str = ""
    notes: str = ""
    result: str = ""


@app.post("/api/calibration/collect")
def calibration_collect(b: CalRun):
    if b.kind not in ("calibration", "field_test", "cross"):
        raise HTTPException(400, "kind must be calibration, field_test or cross")
    try:
        return engine.start_calibration(b.sensor, b.reference_m, b.duration_s, b.kind,
                                        b.model_dump(exclude={"sensor", "kind", "reference_m", "duration_s"}))
    except ValueError as e:
        raise HTTPException(409 if "already running" in str(e) else 400, str(e))


@app.get("/api/calibration/runs")
def calibration_runs(kind: str | None = None, sensor: str | None = None, raw: bool = False, limit: int = 200):
    return engine.db.calib_runs(kind, sensor, min(limit, 2000), with_raw=raw)


@app.get("/api/calibration/runs.csv")
def calibration_runs_csv(kind: str | None = None, sensor: str | None = None):
    rows = engine.db.calib_runs(kind, sensor, 10**6)
    return csv_response(rows, engine.db.CAL_COLS, "bantay-calibration.csv")


@app.delete("/api/calibration/runs/{rid}")
def delete_calibration_run(rid: int):
    engine.db.delete_calib_run(rid)
    return {"ok": True}


class Correction(BaseModel):
    sensor: str
    mode: str = "piecewise"                      # none | offset | piecewise
    points: list[list[float]] | None = None      # [[measured_m, reference_m], ...]; default: recorded runs


@app.post("/api/calibration/correction")
def set_correction(c: Correction):
    try:
        return engine.apply_correction(c.sensor, c.mode, c.points)
    except (ValueError, KeyError) as e:
        raise HTTPException(400, str(e))


# ---------------------------------------------------------------- indicator lamps
class IndicatorTest(BaseModel):
    channel: str                      # left_red | left_yellow | left_green | right_* | all
    on: bool = True


class IndicatorResult(BaseModel):
    channel: str
    status: str                       # WIRED | SOLDERED | TEST_PENDING | TESTED | FAULT | UNAVAILABLE


@app.get("/api/indicators")
def indicator_state():
    return engine.indicator_state()


@app.post("/api/indicators/test")
def indicator_test(b: IndicatorTest):
    """Physically drive one indicator output for a few seconds. Refused while the outputs are disabled."""
    try:
        return engine.test_indicator(b.channel, b.on)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except RuntimeError as e:
        raise HTTPException(409, str(e))


@app.post("/api/indicators/result")
def indicator_result(b: IndicatorResult):
    """Record what the researcher SAW. Nothing else may ever set a channel to TESTED."""
    try:
        return engine.record_indicator_result(b.channel, b.status)
    except ValueError as e:
        raise HTTPException(400, str(e))


class Identify(BaseModel):
    duration_s: float = 8.0
    drop_m: float = 0.3


@app.post("/api/hardware/identify")
def start_identify(b: Identify):
    """Cover-test helper: shows which TF-Luna's own reading changed while one sensor is covered by hand."""
    try:
        return engine.start_identify(b.duration_s, b.drop_m)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/hardware/identify")
def identify_status():
    return engine.ident_job


@app.delete("/api/calibration/correction/{sensor}")
def clear_correction(sensor: str):
    if sensor not in ("L", "R", "B"):
        raise HTTPException(400, "sensor must be L, R or B")
    return engine.clear_correction(sensor)


# ---------------------------------------------------------------- calibration profiles
PROFILE_KINDS = ("indoor", "outdoor", "controlled", "field", "custom")


class ProfileSave(BaseModel):
    name: str
    kind: str = "custom"
    note: str = ""


@app.get("/api/profiles")
def list_profiles():
    return {"profiles": engine.db.profiles(), "kinds": list(PROFILE_KINDS),
            "current": engine.profile_snapshot()}


@app.post("/api/profiles")
def save_profile(b: ProfileSave):
    """Saving an existing name adds a new VERSION, so an earlier version can always be restored."""
    if not b.name.strip():
        raise HTTPException(400, "name is required")
    if b.kind not in PROFILE_KINDS:
        raise HTTPException(400, f"kind must be one of {PROFILE_KINDS}")
    return engine.db.save_profile(b.name.strip(), b.kind, engine.profile_snapshot(), b.note)


@app.post("/api/profiles/{pid}/load")
def load_profile(pid: int):
    """Load one stored version. The version being replaced is saved first, so Undo is always possible."""
    p = engine.db.profile(pid)
    if not p:
        raise HTTPException(404, "No such profile version")
    engine.db.save_profile("Before load", "custom", engine.profile_snapshot(),
                           f"automatic backup before loading {p['name']} v{p['version']}")
    engine.apply_profile(p["data"])
    return {"ok": True, "loaded": {"name": p["name"], "version": p["version"]},
            "rollback": "A 'Before load' version was saved automatically."}


@app.get("/api/profiles/{pid}/export.json")
def export_profile(pid: int):
    p = engine.db.profile(pid)
    if not p:
        raise HTTPException(404, "No such profile version")
    body = json.dumps(p, indent=2)
    return StreamingResponse(iter([body]), media_type="application/json",
                             headers={"Content-Disposition": f'attachment; filename="bantay-profile-{p["name"]}.json"'})


@app.post("/api/profiles/import")
def import_profile(body: dict):
    """Import an exported profile file. It is stored as a new version; nothing is applied until loaded."""
    data = body.get("data") or body
    name = (body.get("name") or data.get("name") or "Imported").strip()
    if not isinstance(data, dict) or "settings" not in data:
        raise HTTPException(400, "Not a profile export: no 'settings' section")
    return engine.db.save_profile(name, body.get("kind", "custom"), data, "imported")


@app.delete("/api/profiles/{name}")
def delete_profile(name: str):
    engine.db.delete_profile(name)
    return {"ok": True}


# ---------------------------------------------------------------- dataset
class Label(BaseModel):
    track_id: int
    label: str
    notes: str = ""
    follow: bool = False   # keep capturing this object every 0.5 s until it leaves


@app.post("/api/dataset")
def add_sample(l: Label):
    if l.label not in CATEGORIES:
        raise HTTPException(400, f"Label must be one of {CATEGORIES}")
    try:
        return {"id": engine.label_track(l.track_id, l.label, l.notes, l.follow)}
    except KeyError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/dataset/follow/{track_id}")
def stop_follow(track_id: int):
    engine.stop_follow(track_id)
    return {"ok": True}


@app.get("/api/dataset")
def list_samples(label: str | None = None, points: bool = False):
    rows = engine.db.samples(label)
    if not points:
        for r in rows:
            r["n_points"] = len(r.pop("points"))
    return rows


@app.patch("/api/dataset/{sid}")
def relabel(sid: int, body: dict):
    if body.get("label") not in CATEGORIES:
        raise HTTPException(400, "bad label")
    engine.db.relabel_sample(sid, body["label"])
    return {"ok": True}


@app.delete("/api/dataset/{sid}")
def delete_sample(sid: int):
    engine.db.delete_sample(sid)
    return {"ok": True}


@app.get("/api/dataset/export.csv")
def export_dataset_csv():
    rows = [{"id": s["id"], "ts": s["ts"], "label": s["label"], "track_id": s["track_id"], **s["features"]}
            for s in engine.db.samples()]
    return csv_response(rows, ["id", "ts", "label", "track_id"] + ML_FEATURES, "bantay-dataset.csv")


@app.get("/api/dataset/export.json")
def export_dataset_json():
    body = json.dumps({"features": ML_FEATURES, "samples": engine.db.samples()})
    return StreamingResponse(iter([body]), media_type="application/json",
                             headers={"Content-Disposition": 'attachment; filename="bantay-dataset.json"'})


# ---------------------------------------------------------------- ML
class TrainJob(BaseModel):
    data: str = "twin"                 # real | twin | both
    models: list[str] = ["rf", "nn"]
    height_m: float = 0.6              # LiDAR scan-plane height used by the digital twin
    objects_per_class: int = 60
    activate: bool = True              # switch the app to the better model when done


@app.post("/api/ml/train")
def train(b: TrainJob):
    if b.data not in ("real", "twin", "both") or not set(b.models) <= {"rf", "nn"} or not b.models:
        raise HTTPException(400, "data must be real, twin or both; models from rf, nn")
    if not 0.1 <= b.height_m <= 1.8 or not 10 <= b.objects_per_class <= 300:
        raise HTTPException(400, "height 0.1-1.8 m, 10-300 objects per class")
    try:
        return engine.start_ml_job(b.data, b.models, b.height_m, b.objects_per_class, b.activate)
    except ValueError as e:
        raise HTTPException(409, str(e))


@app.get("/api/benchmark")
def benchmark(cycles: int = 200):
    """Time the measurement, alert, indicator and model paths as they are right now."""
    return engine.benchmark(cycles)


class DisplayPage(BaseModel):
    page: int = -1


@app.get("/api/display")
def display_state():
    """What the app may honestly say about the ILI9341 panel on the Pico."""
    return engine.display_state()


@app.post("/api/display/page")
def display_page(b: DisplayPage):
    """Choose a display page, or -1 for automatic rotation. There is no touchscreen on the panel."""
    if b.page < -1 or b.page > 3:
        raise HTTPException(400, "page must be -1 (automatic) or 0-3")
    engine.cfg.update({"lcd_page": int(b.page)})
    try:
        sent = engine.rf.send_page(int(b.page))
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    return {**engine.display_state(), "sent": sent}


class SimControl(BaseModel):
    action: str = "start"
    scenario: str | None = None
    speed: float | None = None


MANUAL = ROOT / "docs" / "manual"


@app.get("/api/manual")
def manual():
    """The whole offline manual in one response.

    All of it at once, deliberately: it is about 80 kB of Markdown, and sending it in one piece means the
    interface can search it without a round trip per page and keeps working with no network at all. The
    files are also readable on disk, which matters when the reason you need the manual is that you cannot
    sign in.
    """
    pages = []
    for f in sorted(MANUAL.glob("*.md")) if MANUAL.is_dir() else []:
        text = f.read_text(encoding="utf-8")
        first = next((ln for ln in text.splitlines() if ln.startswith("# ")), None)
        pages.append({"name": f.name, "title": (first[2:].strip() if first else f.stem), "text": text})
    # index.md first, then the rest in the order its own contents table lists them, so the reading order is
    # the one the manual itself sets rather than alphabetical.
    order = {}
    idx = next((p for p in pages if p["name"] == "index.md"), None)
    if idx:
        import re
        for i, m in enumerate(re.finditer(r"\(([a-z0-9-]+\.md)\)", idx["text"])):
            order.setdefault(m.group(1), i + 1)
    pages.sort(key=lambda p: (0 if p["name"] == "index.md" else order.get(p["name"], 10_000), p["name"]))
    return {"pages": pages, "count": len(pages), "path": str(MANUAL),
            "note": "Offline: nothing on these pages needs the internet."}


@app.get("/api/dataset/inspection")
def dataset_inspection():
    """Phase 10A, answered from the live database: what is actually in the store, and what it supports."""
    return engine.dataset_inspection()


@app.get("/api/simulation")
def simulation_state():
    """The scripted simulation: which scenario, where it is, its timeline, and the catalogue."""
    return engine.simulation_state()


@app.post("/api/simulation/control")
def simulation_control(b: SimControl):
    """Drive the scripted simulation. It cannot affect the live sensors or the real dataset."""
    try:
        return engine.simulation_control(b.action, b.scenario, b.speed)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/diagnostics")
def diagnostics():
    """Why two sensors disagree: every clock, timestamp, freshness state, coordinate frame and per-side
    difference, with nothing averaged and nothing hidden."""
    return engine.diagnostics()


# ---------------------------------------------------------------- field observations
class Observation(BaseModel):
    side: str
    actual_target: str | None = None        # what the researcher SAW: car, pedestrian, wall, ...
    actual_motion: str | None = None        # STATIONARY | APPROACHING | RECEDING | PASSING | PARALLEL | CROSSING | UNKNOWN
    actual_distance_m: float | None = None  # measured with a tape, if it was
    actual_behaviour: str | None = None
    environment: str | None = None
    lighting: str | None = None
    weather: str | None = None
    quality: str = "usable"                 # good | usable | poor | unusable
    notes: str | None = None


class ObservationEdit(BaseModel):
    actual_target: str | None = None
    actual_motion: str | None = None
    actual_distance_m: float | None = None
    actual_behaviour: str | None = None
    environment: str | None = None
    lighting: str | None = None
    weather: str | None = None
    quality: str | None = None
    notes: str | None = None


@app.get("/api/observations")
def list_observations(limit: int = 300):
    return {"observations": engine.db.observations(limit=limit),
            "quality": list(engine.OBS_QUALITY), "motion_states": list(engine.OBS_MOTION),
            "note": "measured_* is what the sensors reported, derived_* what the app computed, actual_* "
                    "what the researcher observed, model_* what a model predicted. A model prediction is "
                    "not ground truth and is never stored as one."}


@app.post("/api/observations")
def add_observation(b: Observation):
    """Capture the live measurement of one side together with the researcher's own observation."""
    try:
        return engine.capture_observation(b.side, b.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.patch("/api/observations/{oid}")
def edit_observation(oid: int, b: ObservationEdit):
    """Label or correct a record. Measured and derived columns are not editable, by design."""
    fields = {k: v for k, v in b.model_dump().items() if v is not None}
    if fields.get("quality") and fields["quality"] not in engine.OBS_QUALITY:
        raise HTTPException(400, f"quality must be one of {engine.OBS_QUALITY}")
    if fields.get("actual_motion") and fields["actual_motion"] not in engine.OBS_MOTION:
        raise HTTPException(400, f"actual_motion must be one of {engine.OBS_MOTION}")
    try:
        engine.db.update_observation(oid, fields)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"id": oid, "updated": sorted(fields)}


@app.delete("/api/observations/{oid}")
def delete_observation(oid: int):
    engine.db.delete_observation(oid)
    return {"deleted": oid}


@app.get("/api/observations.csv")
def observations_csv():
    rows = engine.db.observations(limit=100000)
    return csv_response(rows, engine.db.OBS_COLS, "bantay-field-observations.csv")


# ---------------------------------------------------------------- movement model (PyTorch GRU)
class MotionTrainJob(BaseModel):
    height_m: float = 0.6
    objects_per_class: int = 30
    epochs: int = 60


@app.get("/api/motion-model")
def motion_model():
    return engine.motion_model_state()


@app.post("/api/motion-model/train")
def train_motion_model(b: MotionTrainJob):
    """Train on SIMULATED movement from the digital twin. The database has no real movement labels."""
    try:
        return engine.start_motion_training(b.height_m, b.objects_per_class, b.epochs)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/motion-model/validated")
def set_motion_validated(body: dict):
    """Only the researcher may mark it validated, after independent real-world field testing."""
    try:
        engine.motionnet.set_validated(bool(body.get("value")))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return engine.motion_model_state()


@app.get("/api/dataset/synthetic.csv")
def export_synthetic_csv():
    from .twin import load_dataset
    ds = load_dataset()
    if not ds:
        raise HTTPException(404, "No synthetic dataset yet: generate it on the Digital Twin page")
    rows = [{"object": g, "label": lab, **dict(zip(ML_FEATURES, x))} for x, lab, g in zip(ds["X"], ds["y"], ds["groups"])]
    return csv_response(rows, ["object", "label"] + ML_FEATURES, "bantay-synthetic-dataset.csv")


@app.get("/api/twin/preview")
def twin_preview(height_m: float = 0.6):
    from .twin import preview
    return preview(max(0.05, min(height_m, 1.8)))


@app.post("/api/ml/validated")
def set_validated(body: dict):
    try:
        m = engine.nn if body.get("model") == "nn" else engine.ml
        m.set_validated(bool(body.get("value")))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return m.meta


# ---------------------------------------------------------------- live
@app.websocket("/ws")
async def ws(sock: WebSocket):
    # The live stream is the whole application, so it needs the same session as every other route. A
    # WebSocket cannot send a 401 before accepting, so the close code says why.
    s = sessions.get(sock.cookies.get(COOKIE))
    if s is None:
        await sock.close(code=4401)          # 4401: application-level "unauthenticated"
        return
    user = engine.db.user(s["username"])
    if user and user["must_change"]:
        await sock.close(code=4403)          # 4403: signed in, but the bootstrap password must change first
        return
    await sock.accept()
    seq, last_status, alert_seq, last_rf = -1, 0.0, -1, 0.0
    try:
        while True:
            await asyncio.sleep(0.04)
            if engine.seq != seq and engine.frame is not None:
                seq = engine.seq
                await sock.send_text(json.dumps({"type": "frame", "frame": engine.frame}))
            if engine.alert_seq != alert_seq:
                alert_seq = engine.alert_seq
                await sock.send_text(json.dumps({"type": "alert", "alert": engine.alert}))
            if time.time() - last_rf > 0.1:
                last_rf = time.time()
                await sock.send_text(json.dumps({"type": "rf", "rf": engine.rf_frame()}))
            if time.time() - last_status > 1:
                last_status = time.time()
                st = await asyncio.to_thread(engine.status)   # port enumeration can block
                await sock.send_text(json.dumps({"type": "status", "status": st}, default=str))
    except (WebSocketDisconnect, RuntimeError):
        pass


DIST = ROOT / "frontend" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        f = DIST / path
        return FileResponse(f if path and f.is_file() and DIST in f.resolve().parents else DIST / "index.html")
