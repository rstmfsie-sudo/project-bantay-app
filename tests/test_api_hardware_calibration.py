"""REST API: hardware connect/disconnect, calibration collection, corrections, profiles, alert history.

Automated software tests through the FastAPI test client. The configured ports point at a device that cannot
exist (conftest), so no real LiDAR or Pico is opened and no hardware result is implied.
"""
import pytest
from fastapi.testclient import TestClient

from backend.app import app, engine


@pytest.fixture()
def cl():
    with TestClient(app) as c:
        yield c


# ----------------------------------------------------------------------------- hardware control
def test_lidar_disconnect_releases_the_port_and_connect_reopens_it(cl):
    assert cl.get("/api/config").json()["lidar_enabled"] is True
    r = cl.post("/api/lidar/disconnect").json()
    assert cl.get("/api/config").json()["lidar_enabled"] is False
    assert "enabled" in r
    # the rest of the app keeps answering while the LiDAR is disconnected
    assert cl.get("/api/status").status_code == 200
    cl.post("/api/lidar/connect", json={})
    assert cl.get("/api/config").json()["lidar_enabled"] is True


def test_pico_disconnect_and_reconnect_do_not_restart_the_app(cl):
    before = cl.get("/api/status").json()["uptime_s"]
    cl.post("/api/pico/disconnect")
    assert cl.get("/api/config").json()["rf_enabled"] is False
    cl.post("/api/pico/connect", json={})
    assert cl.get("/api/config").json()["rf_enabled"] is True
    assert cl.post("/api/pico/reconnect").json()["ok"] is True
    assert cl.get("/api/status").json()["uptime_s"] >= before      # same process, never restarted


def test_status_reports_the_shared_pico_link_and_the_planned_tft(cl):
    s = cl.get("/api/status").json()
    assert "one shared USB serial link" in s["pico"]["role"]
    assert s["tft"]["status"] == "PLANNED / NOT FUNCTIONAL"
    assert s["tft"]["verified"] is False and s["tft"]["controller"] == "not identified"
    assert "GP15" in s["tft"]["conflict"]                          # buzzer/backlight clash is recorded


def test_optimization_profiles_are_validated_and_reported(cl):
    assert cl.patch("/api/config", json={"opt_profile": "bogus"}).status_code == 400
    for p in ("performance", "balanced", "quality", "auto"):
        assert cl.patch("/api/config", json={"opt_profile": p}).status_code == 200
        o = cl.get("/api/status").json()["optimization"]
        assert o["profile"] == p and o["effective"] in ("performance", "balanced", "quality")
        assert o["budget"]["fps"] > 0
    m = cl.get("/api/status").json()["optimization"]["metrics"]
    assert "available" in m                                        # measured or explicitly unavailable


def test_traffic_mode_is_a_plain_setting(cl):
    assert cl.patch("/api/config", json={"traffic_mode": True}).status_code == 200
    assert cl.get("/api/status").json()["traffic_mode"] is True
    cl.patch("/api/config", json={"traffic_mode": False})


# ----------------------------------------------------------------------------- calibration
def test_calibration_collect_records_a_run_with_its_raw_readings(cl, monkeypatch):
    # feed the collector a fixed RAW value instead of a sensor; nothing here is a hardware measurement
    monkeypatch.setattr(engine.rf, "raw_readings", lambda now=None: {"L": 1.90, "R": None, "B": None})
    r = cl.post("/api/calibration/collect", json={"sensor": "L", "reference_m": 2.0, "duration_s": 1.0,
                                                  "environment": "indoor", "target_material": "cardboard"})
    assert r.status_code == 200 and r.json()["running"] is True
    for _ in range(100):                                           # the run is 1 s long
        job = cl.get("/api/calibration").json()["job"]
        if not job["running"]:
            break
    assert job["running"] is False and job["n"] > 0
    runs = cl.get("/api/calibration/runs?raw=true").json()
    row = next(x for x in runs if x["id"] == job["run_id"])
    assert row["sensor"] == "L" and row["reference_m"] == 2.0
    assert row["median_m"] == pytest.approx(1.90) and row["error_m"] == pytest.approx(-0.10)
    assert row["environment"] == "indoor" and len(row["raw"]) == row["n"]
    assert cl.get("/api/calibration/runs.csv").status_code == 200


def test_two_runs_then_a_piecewise_correction_changes_the_reported_distance(cl, monkeypatch):
    for raw, ref in ((0.95, 1.0), (2.80, 3.0)):
        monkeypatch.setattr(engine.rf, "raw_readings", lambda now=None, v=raw: {"L": v})
        cl.post("/api/calibration/collect", json={"sensor": "L", "reference_m": ref, "duration_s": 1.0})
        for _ in range(100):
            if not cl.get("/api/calibration").json()["job"]["running"]:
                break
    r = cl.post("/api/calibration/correction", json={"sensor": "L", "mode": "piecewise"})
    assert r.status_code == 200
    st = r.json()
    assert st["correction"]["mode"] == "piecewise" and len(st["correction"]["points"]) >= 2
    assert st["status"] == "NEEDS_VALIDATION"                      # applied, not yet validated
    assert engine.rf.corrections["L"]["mode"] == "piecewise"       # live link picked it up, no restart
    cl.request("DELETE", "/api/calibration/correction/L")
    assert "L" not in engine.rf.corrections


def test_a_correction_cannot_be_applied_without_calibration_runs(cl):
    assert cl.post("/api/calibration/correction", json={"sensor": "R", "mode": "piecewise"}).status_code == 400
    assert cl.post("/api/calibration/correction", json={"sensor": "R", "mode": "bogus"}).status_code == 400
    assert cl.post("/api/calibration/collect", json={"sensor": "X"}).status_code == 400
    assert cl.post("/api/calibration/collect", json={"sensor": "L", "duration_s": 999}).status_code == 400


def test_calibration_status_lists_every_sensor(cl):
    d = cl.get("/api/calibration").json()
    assert set(d["sensors"]) == {"L", "R", "B"}
    assert all("status" in v and "reason" in v for v in d["sensors"].values())
    assert d["modes"] == ["none", "offset", "piecewise"]


# ----------------------------------------------------------------------------- profiles
def test_profile_save_load_export_import_and_rollback(cl):
    cl.patch("/api/config", json={"alert_danger_m": 1.0})
    v1 = cl.post("/api/profiles", json={"name": "Indoor", "kind": "indoor"}).json()
    cl.patch("/api/config", json={"alert_danger_m": 0.6})
    v2 = cl.post("/api/profiles", json={"name": "Indoor", "kind": "indoor", "note": "tighter"}).json()
    assert (v1["version"], v2["version"]) == (1, 2)

    # loading v1 restores the older threshold, and keeps a rollback point for the state it replaced
    assert cl.post(f"/api/profiles/{v1['id']}/load").status_code == 200
    assert cl.get("/api/config").json()["alert_danger_m"] == pytest.approx(1.0)
    names = {p["name"] for p in cl.get("/api/profiles").json()["profiles"]}
    assert "Before load" in names

    exported = cl.get(f"/api/profiles/{v2['id']}/export.json").json()
    assert exported["data"]["settings"]["alert_danger_m"] == pytest.approx(0.6)
    imp = cl.post("/api/profiles/import", json={"name": "FromFile", "data": exported["data"]}).json()
    assert imp["name"] == "FromFile"
    # importing stores it without applying anything
    assert cl.get("/api/config").json()["alert_danger_m"] == pytest.approx(1.0)
    assert cl.post(f"/api/profiles/{imp['id']}/load").status_code == 200
    assert cl.get("/api/config").json()["alert_danger_m"] == pytest.approx(0.6)

    assert cl.post("/api/profiles/import", json={"nope": 1}).status_code == 400
    assert cl.post("/api/profiles", json={"name": "  ", "kind": "indoor"}).status_code == 400
    assert cl.post("/api/profiles", json={"name": "x", "kind": "bogus"}).status_code == 400
    assert cl.post("/api/profiles/999999/load").status_code == 404
    cl.request("DELETE", "/api/profiles/FromFile")
    assert "FromFile" not in {p["name"] for p in cl.get("/api/profiles").json()["profiles"]}


def test_a_profile_carries_geometry_thresholds_and_corrections(cl):
    snap = cl.get("/api/profiles").json()["current"]
    for k in ("alert_warning_m", "alert_danger_m", "alert_critical_m", "tfl_L_yaw_deg", "lidar_mount_x_m",
              "angle_offset_deg", "dbscan_eps_m", "geometry_calibrated"):
        assert k in snap["settings"], k
    assert "corrections" in snap


# ----------------------------------------------------------------------------- alert history
def test_alert_history_endpoint(cl):
    engine.db.add_alert(1000.0, {"level": 3, "label": "CRITICAL", "reasons": ["left 0.20 m"],
                                 "sides": {"left": {"side": "left", "level": 3, "nearest_m": 0.2}},
                                 "monitor": {"sides": {"left": {"source": "TF-Luna Left"}}},
                                 "traffic": {"enabled": False}})
    d = cl.get("/api/alerts?min_level=3").json()
    assert d["total"] >= 1 and d["rows"][0]["label"] == "CRITICAL"
    assert cl.get("/api/alerts.csv").status_code == 200
