"""The Electron shell's startup health check (desktop/main.js).

SOFTWARE TEST, by reading the shell's source. It exists because of a real regression: Stage D put every
/api route behind the login, and the shell was health-checking /api/status and accepting only 200. That
returned false forever, so the shell tried to start a second server on a port that was already taken and
**never created the window** - the app simply did not open, with no error.

The shell is JavaScript and outside pytest, but the thing that broke is the agreement between it and the
backend's PUBLIC list, and that can be checked from here.
"""
import re
from pathlib import Path

import pytest

MAIN_JS = Path(__file__).resolve().parents[1] / "desktop" / "main.js"


@pytest.fixture(scope="module")
def shell():
    return MAIN_JS.read_text(encoding="utf-8")


def test_the_shell_health_check_uses_an_endpoint_that_needs_no_session(shell):
    from backend.app import PUBLIC
    paths = re.findall(r'http\.get\(URL \+ "([^"]+)"', shell)
    assert paths, "could not find the health check in desktop/main.js"
    for path in paths:
        assert path in PUBLIC, (
            f"desktop/main.js health-checks {path}, which requires a session. The shell would never show "
            f"its window. Use one of: {PUBLIC}")


def test_the_shell_still_requires_a_200_rather_than_accepting_any_reply(shell):
    """Accepting a 401 as "up" would paper over the bug instead of fixing it."""
    assert "res.statusCode === 200" in shell


def test_every_public_endpoint_really_answers_without_a_session():
    """The other half of the agreement: PUBLIC has to be true, not just declared."""
    from fastapi.testclient import TestClient
    from backend.app import PUBLIC, app
    with TestClient(app) as c:
        c.cookies.clear()
        for path in PUBLIC:
            if path == "/api/auth/login":
                continue                      # a POST with no body is a 422, which is still not a 401
            r = c.get(path) if path != "/api/auth/logout" else c.post(path)
            assert r.status_code != 401, f"{path} is in PUBLIC but still demands a session"

def test_the_startup_budget_is_long_enough_for_a_cold_server_start(shell):
    """60 s was too short. A measured cold start on the researcher's unit took 38 s: the bundled server is a
    PyInstaller bundle with torch and the install lives in a synced OneDrive folder, so the first start has to
    page in hundreds of megabytes. Too short a budget cost the window with no message at all."""
    m = re.search(r"const START_TIMEOUT_MS = (\d+);", shell)
    assert m, "desktop/main.js no longer declares START_TIMEOUT_MS"
    assert int(m.group(1)) >= 180000, (
        f"the startup budget is {int(m.group(1))} ms; a cold start here has been measured at 38 s and can be "
        f"slower, so anything under 3 minutes risks losing the window again")


def test_a_failed_server_start_is_reported_instead_of_leaving_no_window(shell):
    """THE BUG THIS FILE EXISTS FOR, in its second form.

    The shell used to end the failure path with a bare `if (!ok) return;`. The process then stayed alive with
    no window, no dialog and nothing in any log, and relaunching only hit the single-instance lock, so the app
    simply "would not open". The failure must be visible.
    """
    assert "if (!ok) return;" not in shell, (
        "the shell returns silently when the server does not come up, which leaves a running process with no "
        "window and no explanation")
    fail = shell.split("const deadline")[1].split("win = new BrowserWindow")[0]
    assert "showErrorBox" in fail, "a failed server start must tell the user why"
    assert "app.quit()" in fail, "a failed server start must quit, not linger without a window"
