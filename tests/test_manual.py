"""The offline manual (Phase 16).

SOFTWARE TESTS. These check the manual holds together and does not contradict the code: that every internal
link resolves, that every topic the brief lists is covered, and - the part that matters most - that the
manual states the same unverified facts the application does. A manual that claimed the lamp current had
been measured, or that a model had a real-world score, would be the most damaging file in the project,
because it is the one a reader would quote.
"""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MANUAL = ROOT / "docs" / "manual"


@pytest.fixture(scope="module")
def pages():
    assert MANUAL.is_dir(), "docs/manual/ is missing"
    return {f.name: f.read_text(encoding="utf-8") for f in sorted(MANUAL.glob("*.md"))}


@pytest.fixture(scope="module")
def joined(pages):
    """Every page, lowercased, with whitespace collapsed.

    The manual is wrapped prose, so a phrase can straddle a line break. Asserting exact wording against the
    raw text would fail on a reflow, which is not a defect worth a failing test.
    """
    return re.sub(r"\s+", " ", " ".join(pages.values())).lower()


# ----------------------------------------------------------------- structure
def test_the_manual_exists_and_has_an_index(pages):
    assert "index.md" in pages
    assert len(pages) >= 15, f"only {len(pages)} pages"


def test_every_page_starts_with_a_single_title(pages):
    for name, text in pages.items():
        heads = [ln for ln in text.splitlines() if ln.startswith("# ")]
        assert len(heads) == 1, f"{name} has {len(heads)} top-level headings"


def test_every_internal_link_resolves(pages):
    """A dead link in an offline manual cannot be noticed by a reader; it just goes nowhere."""
    for name, text in pages.items():
        for target in re.findall(r"\]\(([a-z0-9-]+\.md)\)", text):
            assert target in pages, f"{name} links to {target}, which does not exist"


def test_the_index_links_to_every_page(pages):
    linked = set(re.findall(r"\]\(([a-z0-9-]+\.md)\)", pages["index.md"]))
    missing = set(pages) - linked - {"index.md"}
    assert not missing, f"not reachable from the index: {sorted(missing)}"


def test_no_page_is_a_stub(pages):
    for name, text in pages.items():
        assert len(text.split()) >= 120, f"{name} has only {len(text.split())} words"


def test_the_manual_needs_no_internet(pages):
    """Phase 16 requires it to be readable offline, so an http link would be a dead end in use."""
    for name, text in pages.items():
        for url in re.findall(r"https?://[^\s)\]`]+", text):
            local = ("127.0.0.1" in url or "localhost" in url or "192.168." in url
                     or "10.0." in url or url.startswith("http://172."))
            allowed = "download.pytorch.org" in url     # the one documented pip index
            assert local or allowed, f"{name} points at {url}, which needs the internet"


# ----------------------------------------------------------------- coverage of the required topics
@pytest.mark.parametrize("topic,needle", [
    ("getting started", "getting-started.md"),
    ("system overview", "system-overview.md"),
    ("hardware setup", "hardware-setup.md"),
    ("pin configuration", "hardware-setup.md"),
    ("power and safety", "hardware-setup.md"),
    ("firmware installation", "firmware-installation.md"),
    ("application installation", "application-installation.md"),
    ("connecting sensors", "hardware-setup.md"),
    ("live monitoring", "live-monitoring.md"),
    ("lcd guide", "lcd-guide.md"),
    ("led indicator guide", "led-indicator-guide.md"),
    ("calibration guide", "calibration-guide.md"),
    ("field testing", "field-testing-guide.md"),
    ("traffic mode", "traffic-mode-guide.md"),
    ("simulation", "simulation-guide.md"),
    ("machine learning", "machine-learning-guide.md"),
    ("browser and mobile", "browser-and-mobile-guide.md"),
    ("security", "browser-and-mobile-guide.md"),
    ("data management", "data-management.md"),
    ("troubleshooting", "troubleshooting.md"),
    ("maintenance", "maintenance.md"),
    ("known limitations", "known-limitations.md"),
    ("version history", "version-history.md"),
])
def test_every_topic_the_brief_lists_has_a_home(pages, topic, needle):
    assert needle in pages, f"{topic} should be covered by {needle}"


def test_the_pin_table_names_every_connection(pages):
    hw = pages["hardware-setup.md"]
    for pin in ("GP16", "GP17", "GP8", "GP9", "GP4", "GP5",
                "GP0", "GP1", "GP2", "GP3", "GP6", "GP7",
                "GP10", "GP11", "GP12", "GP13", "GP14", "GP15"):
        assert pin in hw, f"{pin} is not documented"


def test_the_troubleshooting_page_covers_the_failures_the_brief_lists(pages):
    t = pages["troubleshooting.md"].lower()
    for symptom in ("pico w is not detected", "offline", "badframes", "disagree", "lcd is blank",
                    "lamp does not light", "no sound", "delayed", "websocket", "phone cannot reach",
                    "cannot sign in", "outdated", "model is unavailable"):
        assert symptom in t, f"troubleshooting does not cover: {symptom}"


# ----------------------------------------------------------------- it must not out-claim the code
def test_the_manual_says_the_lamp_current_was_never_measured(joined):
    assert "lamp current" in joined
    assert "never been measured" in joined or "never measured" in joined
    assert "12 ma" in joined, "the per-pin limit must be stated, not implied"


def test_the_manual_says_there_are_no_human_labels(joined):
    assert "no human labels" in joined
    assert "digital twin" in joined


def test_the_manual_does_not_claim_a_real_world_model_score(joined):
    assert "none of their scores is a real-world figure" in joined


def test_the_manual_says_the_distances_are_uncalibrated(joined):
    assert "zero runs" in joined or "zero calibration runs" in joined
    assert "6 cm" in joined, "the sensor's own tolerance must be stated"


def test_the_manual_says_no_road_testing_has_been_done(joined):
    assert "has not been performed" in joined or "has not been ridden" in joined


def test_the_manual_calls_itself_a_research_prototype_not_a_safety_device(pages, joined):
    assert "research prototype" in joined
    assert "not a certified safety device" in joined
    assert "research prototype" in pages["known-limitations.md"].lower()
    assert "research prototype" in pages["index.md"].lower()


def test_the_manual_says_the_lidar_is_two_dimensional(joined):
    assert "2-d" in joined
    assert "single" in joined and "plane" in joined


def test_the_manual_says_closing_speed_is_a_range_rate(joined):
    assert "range rate" in joined
    assert "not an object's velocity" in joined or "not the object" in joined


def test_the_manual_says_the_vehicles_own_movement_is_unknown(joined):
    assert "no gps" in joined
    assert "unknown" in joined


def test_the_manual_says_a_login_form_is_not_security(joined):
    assert "a working login form is not security" in joined
    assert "no https" in joined or "no hTTPS".lower() in joined


def test_the_manual_says_no_data_is_not_a_clear_road(joined):
    assert "not a clear road" in joined


def test_the_manual_says_simulation_is_not_validation(joined):
    assert "simulation is not validation" in joined or "never present a simulated result as a physical" in joined


def test_the_lcd_page_separates_what_was_verified_from_what_was_not(pages):
    lcd = pages["lcd-guide.md"]
    assert "Verified on 2026-11-29" in lcd
    assert "Not verified" in lcd


# ----------------------------------------------------------------- the version history must be real
def test_the_version_history_covers_every_release_and_invents_none(pages):
    v = pages["version-history.md"]
    for rel in ("1.0", "1.1", "1.2", "1.3.0"):
        assert rel in v, rel
    assert "1.4" not in v and "2.0" not in v, "no release that does not exist"


def test_the_version_history_still_lists_what_is_outstanding(pages):
    v = pages["version-history.md"].lower()
    assert "zero human labels" in v and "unmeasured" in v


# ----------------------------------------------------------------- served by the app
def test_the_app_serves_the_whole_manual_in_reading_order():
    from backend.app import manual
    m = manual()
    assert m["count"] == len(list(MANUAL.glob("*.md")))
    assert m["pages"][0]["name"] == "index.md", "the index comes first"
    assert all(p["title"] for p in m["pages"]), "every page needs a title for the navigation"
    names = [p["name"] for p in m["pages"]]
    assert names.index("getting-started.md") < names.index("troubleshooting.md"), \
        "reading order should follow the index, not the alphabet"


def test_the_manual_endpoint_needs_a_session(cl=None):
    """It sits behind the same guard as everything else; the files on disk are the way in when locked out."""
    from fastapi.testclient import TestClient
    from backend.app import app
    with TestClient(app) as c:
        c.cookies.clear()
        assert c.get("/api/manual").status_code == 401
