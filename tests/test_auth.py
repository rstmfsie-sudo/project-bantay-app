"""Browser and mobile authentication: Argon2id passwords, sessions, roles, rate limiting, CSRF.

SOFTWARE TESTS through the FastAPI test client. No network interface is opened and nothing is exposed: the
tests assert, among other things, that LAN access is OFF by default.

A working login form is not security, so the tests here are mostly the negative kind - what a signed-out
client, a monitoring user, a stale token and a bootstrap password must NOT be able to do. The honest list of
what this login does not cover is itself asserted, so it cannot quietly disappear from the interface.
"""
import time

import pytest
from fastapi.testclient import TestClient

from backend import auth
from backend.app import COOKIE, _by_addr, _by_user, app, engine, sessions
from conftest import TEST_PASSWORD, sign_in


def _clear_limits():
    """The limiters are shared across the process; a test that fills the window must not affect the next."""
    for rl in (_by_addr, _by_user):
        rl._hits.clear()


@pytest.fixture()
def anon():
    """A client with no session at all."""
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def admin():
    with TestClient(app) as c:
        sign_in(c)
        yield c


@pytest.fixture()
def monitor():
    with TestClient(app) as c:
        sign_in(c, username="watcher", password="watcher-password", role=auth.MONITOR)
        yield c


# ----------------------------------------------------------------- hashing
def test_a_password_is_stored_only_as_a_hash():
    h = auth.hash_password("ride-blind-2026")
    assert "ride-blind-2026" not in h
    assert auth.verify_password(h, "ride-blind-2026") is True
    assert auth.verify_password(h, "ride-blind-2027") is False


def test_argon2id_is_used_where_the_library_is_present():
    """The brief asks for Argon2id when supported. If this fails, argon2-cffi is missing."""
    assert auth.ALGORITHM == "argon2id"
    assert auth.hash_password("x" * 12).startswith("$argon2id$")


def test_the_same_password_hashes_differently_every_time():
    a, b = auth.hash_password("x" * 12), auth.hash_password("x" * 12)
    assert a != b, "a per-password salt must be used"


def test_a_malformed_hash_is_refused_rather_than_raising():
    for bad in ("", "not-a-hash", "$argon2id$garbage", "$scrypt$1$2$3$zz$zz"):
        assert auth.verify_password(bad, "anything") is False


def test_an_empty_password_is_never_accepted():
    h = auth.hash_password("x" * 12)
    assert auth.verify_password(h, "") is False
    with pytest.raises(ValueError):
        auth.hash_password("")


def test_a_short_password_is_refused_and_a_reasonable_one_is_not():
    assert auth.password_problem("short") is not None
    assert auth.password_problem("a-long-enough-one") is None


def test_no_password_is_hardcoded_in_the_source():
    """Phase 14: no credential in a public source file. A known default is what guessing attacks need."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    assert not hasattr(auth, "BOOTSTRAP_PASSWORD")
    for f in sorted((root / "backend").glob("*.py")) + [root / ".env.example"]:
        assert "RSTMF123" not in f.read_text(encoding="utf-8"), f.name


def test_a_generated_first_password_is_written_outside_the_repository(tmp_path):
    import os
    os.environ.pop(auth.ENV_INITIAL, None)
    pw, where = auth.initial_password(tmp_path)
    assert len(pw) >= 12 and "generated" in where
    note = (tmp_path / auth.FIRST_PASSWORD_FILE).read_text(encoding="utf-8")
    assert pw in note and "admin" in note
    assert auth.clear_first_password(tmp_path) is True
    assert not (tmp_path / auth.FIRST_PASSWORD_FILE).exists()


def test_two_generated_first_passwords_differ(tmp_path):
    import os
    os.environ.pop(auth.ENV_INITIAL, None)
    a, _ = auth.initial_password(tmp_path)
    b, _ = auth.initial_password(tmp_path)
    assert a != b, "a generated password must not be predictable"


def test_the_environment_variable_wins_when_it_is_set(tmp_path, monkeypatch):
    monkeypatch.setenv(auth.ENV_INITIAL, "from-the-environment")
    pw, where = auth.initial_password(tmp_path)
    assert pw == "from-the-environment" and where == auth.ENV_INITIAL
    assert not (tmp_path / auth.FIRST_PASSWORD_FILE).exists(), "nothing to write when it was supplied"


def test_reusing_the_current_password_is_refused():
    h = auth.hash_password("the-current-one")
    assert auth.password_problem("the-current-one", h) is not None
    assert auth.password_problem("a-different-one", h) is None


# ----------------------------------------------------------------- the guard
def test_a_signed_out_client_cannot_read_anything(anon):
    anon.cookies.clear()
    for path in ("/api/status", "/api/config", "/api/diagnostics", "/api/display", "/api/auth/users"):
        assert anon.get(path).status_code == 401, path


def test_a_signed_out_client_cannot_change_anything(anon):
    anon.cookies.clear()
    assert anon.patch("/api/config", json={"traffic_mode": True}).status_code == 401
    assert anon.post("/api/lidar/disconnect").status_code == 401


def test_the_login_page_itself_is_reachable_without_a_session(anon):
    anon.cookies.clear()
    r = anon.get("/api/auth/state")
    assert r.status_code == 200 and r.json()["signed_in"] is False


def test_a_correct_password_signs_in_and_a_wrong_one_does_not(anon):
    _clear_limits()
    sign_in(anon)
    assert anon.get("/api/status").status_code == 200
    anon.cookies.clear()
    r = anon.post("/api/auth/login", json={"username": "admin", "password": "wrong"})
    assert r.status_code == 401


def test_the_failure_message_does_not_say_whether_the_account_exists(anon):
    _clear_limits()
    anon.cookies.clear()
    a = anon.post("/api/auth/login", json={"username": "admin", "password": "wrong"})
    b = anon.post("/api/auth/login", json={"username": "nobody-here", "password": "wrong"})
    assert a.json()["detail"] == b.json()["detail"] == "Wrong username or password"


def test_no_endpoint_ever_returns_a_password_or_a_hash(admin):
    sign_in(admin)
    for path in ("/api/auth/state", "/api/auth/users", "/api/status"):
        body = admin.get(path).text
        assert TEST_PASSWORD not in body, path
        assert "argon2" not in body.lower() or path == "/api/auth/state", path
    for row in admin.get("/api/auth/users").json():
        assert "hash" not in row


def test_logging_out_invalidates_the_session(admin):
    assert admin.get("/api/status").status_code == 200
    admin.post("/api/auth/logout")
    assert admin.get("/api/status").status_code == 401


def test_a_made_up_cookie_is_not_a_session(anon):
    anon.cookies.clear()
    anon.cookies.set(COOKIE, "pretend-token")
    assert anon.get("/api/status").status_code == 401


# ----------------------------------------------------------------- the bootstrap password
def test_the_bootstrap_account_must_change_its_password_before_anything_else(anon, monkeypatch):
    # Pinned through the environment variable so the test knows the password. Without it the app generates
    # one and writes it to the data directory, which test_a_generated_first_password_... covers instead.
    pw = "starting-password-for-this-test"
    monkeypatch.setenv(auth.ENV_INITIAL, pw)
    _clear_limits()
    # ensure_bootstrap_account() keys off whether ANY account exists, which is right for a first run but
    # means this test has to start from an empty table: other tests in this file create a monitoring user.
    for u in engine.db.users():
        engine.db.delete_user(u["username"])
    assert engine.db.user_count() == 0
    from backend.app import ensure_bootstrap_account
    created = ensure_bootstrap_account()
    assert created["created"] is True
    anon.cookies.clear()
    r = anon.post("/api/auth/login", json={"username": "admin", "password": pw})
    assert r.status_code == 200 and r.json()["must_change_password"] is True
    anon.headers.update({"x-bantay-csrf": r.json()["csrf"]})
    # signed in, but the rest of the app is closed until the password changes
    assert anon.get("/api/status").status_code == 403
    assert anon.get("/api/auth/state").status_code == 200
    ch = anon.post("/api/auth/password",
                   json={"current_password": pw, "new_password": "a-much-better-one"})
    assert ch.status_code == 200
    anon.headers.update({"x-bantay-csrf": ch.json()["csrf"]})
    assert anon.get("/api/status").status_code == 200


def test_the_new_password_may_not_be_the_one_already_in_use(admin):
    r = admin.post("/api/auth/password",
                   json={"current_password": TEST_PASSWORD, "new_password": TEST_PASSWORD})
    assert r.status_code == 400


def test_changing_a_password_needs_the_current_one(admin):
    r = admin.post("/api/auth/password",
                   json={"current_password": "not-it", "new_password": "a-much-better-one"})
    assert r.status_code == 401


def test_changing_a_password_signs_every_other_browser_out(admin):
    other = sessions.create("admin", auth.ADMIN)
    assert sessions.get(other) is not None
    admin.post("/api/auth/password",
               json={"current_password": TEST_PASSWORD, "new_password": "another-good-one"})
    assert sessions.get(other) is None, "an older browser must not stay signed in"
    sign_in(admin)                      # put the password back for the other tests


# ----------------------------------------------------------------- roles
def test_a_monitoring_user_may_read(monitor):
    assert monitor.get("/api/status").status_code == 200
    assert monitor.get("/api/diagnostics").status_code == 200


def test_a_monitoring_user_cannot_change_a_setting(monitor):
    assert monitor.patch("/api/config", json={"alert_warning_m": 9.0}).status_code == 403


def test_a_monitoring_user_cannot_touch_the_hardware_or_the_lamps(monitor):
    assert monitor.post("/api/lidar/disconnect").status_code == 403
    assert monitor.post("/api/indicators/test", json={"channel": "left_red", "on": True}).status_code == 403


def test_a_monitoring_user_cannot_list_accounts(monitor):
    assert monitor.get("/api/auth/users").status_code == 403


def test_a_monitoring_user_cannot_start_a_calibration_run(monitor):
    r = monitor.post("/api/calibration/collect",
                     json={"sensor": "L", "reference_m": 1.0, "duration_s": 1.0, "kind": "calibration"})
    assert r.status_code == 403


# ----------------------------------------------------------------- CSRF
def test_a_state_changing_request_needs_the_session_token(admin):
    admin.headers.pop("x-bantay-csrf", None)
    r = admin.patch("/api/config", json={"traffic_mode": True})
    assert r.status_code == 403 and "session token" in r.json()["detail"]


def test_a_wrong_session_token_is_refused(admin):
    admin.headers.update({"x-bantay-csrf": "not-the-right-one"})
    r = admin.patch("/api/config", json={"traffic_mode": True})
    assert r.status_code == 403


def test_reading_does_not_need_the_token(admin):
    admin.headers.pop("x-bantay-csrf", None)
    assert admin.get("/api/status").status_code == 200


# ----------------------------------------------------------------- rate limiting
def test_repeated_wrong_passwords_are_slowed_down(anon):
    _clear_limits()
    anon.cookies.clear()
    codes = [anon.post("/api/auth/login", json={"username": "admin", "password": "wrong"}).status_code
             for _ in range(12)]
    assert 429 in codes, "guessing must become slow"
    assert codes.count(401) >= 1


def test_a_correct_password_clears_the_window():
    rl = auth.RateLimiter(limit=3, window_s=60)
    for _ in range(3):
        rl.record_failure("admin")
    assert rl.check("admin")[0] is False
    rl.clear("admin")
    assert rl.check("admin")[0] is True


def test_attempts_expire_so_nobody_can_lock_the_researcher_out():
    """A permanent lockout would let a stranger take the vehicle monitor away from its owner."""
    rl = auth.RateLimiter(limit=2, window_s=10)
    t = 1000.0
    rl.record_failure("admin", t)
    rl.record_failure("admin", t)
    assert rl.check("admin", t)[0] is False
    assert rl.check("admin", t + 11)[0] is True


# ----------------------------------------------------------------- sessions
def test_a_session_expires_after_its_lifetime():
    st = auth.Sessions(ttl_s=10, idle_s=10)
    tok = st.create("admin", auth.ADMIN, now=1000.0)
    assert st.get(tok, now=1005.0) is not None
    assert st.get(tok, now=1011.0) is None


def test_a_session_idles_out_even_within_its_lifetime():
    st = auth.Sessions(ttl_s=10_000, idle_s=10)
    tok = st.create("admin", auth.ADMIN, now=1000.0)
    assert st.get(tok, now=1005.0) is not None       # refreshes the idle timer
    assert st.get(tok, now=1014.0) is not None
    assert st.get(tok, now=1030.0) is None


def test_the_cookie_carries_no_role_a_client_could_change():
    st = auth.Sessions()
    tok = st.create("watcher", auth.MONITOR)
    assert auth.MONITOR not in tok and "watcher" not in tok
    assert st.get(tok)["role"] == auth.MONITOR


def test_a_session_cookie_is_httponly_and_samesite(anon):
    _clear_limits()
    anon.cookies.clear()
    r = anon.post("/api/auth/login", json={"username": "admin", "password": TEST_PASSWORD})
    setcookie = r.headers.get("set-cookie", "")
    assert "HttpOnly" in setcookie and "SameSite=lax" in setcookie.replace("Lax", "lax")
    assert "Secure" not in setcookie, "plain HTTP by default: a Secure cookie would never be sent"


def test_purging_removes_only_the_expired():
    st = auth.Sessions(ttl_s=10, idle_s=10)
    old = st.create("a", auth.ADMIN, now=1000.0)
    new = st.create("b", auth.ADMIN, now=1_000_000.0)
    st.purge(now=1_000_001.0)
    assert st.get(old, now=1_000_001.0) is None
    assert st.get(new, now=1_000_001.0) is not None


# ----------------------------------------------------------------- the WebSocket
def test_the_live_stream_refuses_a_client_with_no_session(anon):
    anon.cookies.clear()
    with pytest.raises(Exception):
        with anon.websocket_connect("/ws"):
            pass


def test_the_live_stream_accepts_a_signed_in_client(admin):
    with admin.websocket_connect("/ws") as sock:
        msg = sock.receive_json()
        assert msg["type"] in ("frame", "alert", "rf", "status")


# ----------------------------------------------------------------- what it does NOT do
def test_local_network_access_is_off_until_the_researcher_turns_it_on():
    from backend.config import DEFAULTS
    assert DEFAULTS["web_lan_enabled"] is False
    lan = engine.lan_addresses(dict(DEFAULTS))
    assert lan["bind"] == "127.0.0.1"
    assert lan["urls"] == ["http://127.0.0.1:8765"]
    assert "this computer only" in lan["warning"]


def test_turning_lan_access_on_says_what_it_exposes_and_that_a_restart_is_needed():
    from backend.config import DEFAULTS
    lan = engine.lan_addresses(dict(DEFAULTS, web_lan_enabled=True))
    assert lan["bind"] == "0.0.0.0" and lan["restart_required"] is True
    assert "any device on the same network" in lan["warning"]
    assert "in clear" in lan["warning"]
    assert "firewall" in lan["note"] and "router" in lan["note"]


def test_the_security_summary_admits_what_is_not_covered(admin):
    sec = admin.get("/api/auth/state").json()["security"]
    assert sec["argon2id"] is True
    joined = " ".join(sec["not_covered"]).lower()
    assert "https is not configured" in joined
    assert "second factor" in joined
    assert "no independent security review" in joined
    assert "working login form is not security" in sec["note"]


def test_the_security_summary_does_not_claim_https_it_does_not_have(admin):
    sec = admin.get("/api/auth/state").json()["security"]
    assert "not Secure" in sec["cookie"]


def test_the_env_template_holds_no_real_secret():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    text = (root / ".env.example").read_text(encoding="utf-8")
    assert "BANTAY_INITIAL_ADMIN_PASSWORD" in text
    assert "PLACEHOLDER" in text.upper()
    assert "RSTMF123" not in text, "the template must not carry a real or default credential"


def test_real_env_files_are_ignored_by_git():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    ignore = (root / ".gitignore").read_text(encoding="utf-8")
    assert "\n.env\n" in ignore
    assert "!.env.example" in ignore
