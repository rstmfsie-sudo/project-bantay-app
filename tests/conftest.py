import os
import tempfile

# Keep tests out of the real data/ folder; must run before backend.config is imported.
os.environ.setdefault("BANTAY_DATA", tempfile.mkdtemp(prefix="bantay-test-"))

# Tests must never open the real LiDAR or Pico (they may be plugged in): point both at a port that cannot exist.
import json  # noqa: E402
from pathlib import Path  # noqa: E402
(Path(os.environ["BANTAY_DATA"]) / "config.json").write_text(json.dumps(
    {"port": "TEST-NO-HARDWARE", "rf_port": "TEST-NO-HARDWARE", "open_browser": False}))

# The web interface needs a session for every /api route, so the tests need one too. This fixes the
# password to a known value rather than disabling the guard: a switch that turned authentication off would
# be a hazard in the real app, and the tests would stop exercising the thing they are meant to protect.
TEST_PASSWORD = "bantay-test-password"


def sign_in(client, username="admin", password=TEST_PASSWORD, role=None):
    """Create or reset `username` with a known password, sign the client in, and set its CSRF header.

    Returns the session payload. The client keeps the cookie, so every later call is authenticated.
    """
    from backend import auth
    from backend.app import _by_addr, _by_user, engine, sessions
    # The limiters are module-level and shared by every test in the process, so a test that deliberately
    # exhausts the window would lock out every test after it. Clearing here keeps the limiter itself real -
    # test_auth.py exercises it directly - without letting it leak between tests.
    for _rl in (_by_addr, _by_user):
        _rl._hits.clear()
    rec = engine.db.user(username)
    if rec is None:
        engine.db.add_user(username, auth.hash_password(password), role or auth.ADMIN, must_change=False)
    else:
        engine.db.set_password(username, auth.hash_password(password))   # also clears must_change
        if role:
            engine.db.set_role(username, role)
    sessions.drop_user(username)
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    body = r.json()
    client.headers.update({"x-bantay-csrf": body["csrf"]})
    return body
