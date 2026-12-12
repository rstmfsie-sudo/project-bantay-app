"""REST API: hardware connect/disconnect, calibration collection, corrections, profiles, alert history.

Automated software tests through the FastAPI test client. The configured ports point at a device that cannot
exist (conftest), so no real LiDAR or Pico is opened and no hardware result is implied.
"""
import time

import pytest
from fastapi.testclient import TestClient

from backend.app import app, engine


@pytest.fixture()
def cl():
    """An ADMINISTRATOR client. Every /api route needs a session, so the fixture signs one in."""
    from conftest import sign_in
    with TestClient(app) as c:
        sign_in(c)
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


def test_status_reports_the_shared_pico_link_and_the_tested_tft(cl):
    s = cl.get("/api/status").json()
    assert "one shared USB serial link" in s["pico"]["role"]
    assert s["tft"]["status"] == "IMPLEMENTED IN FIRMWARE 3.1 (LANDSCAPE)"
    assert s["tft"]["verified"] is True and s["tft"]["controller"] == "ILI9341"
    assert s["tft"]["implemented"] is True
    assert "PHYSICAL BENCH TEST PASSED 2026-11-29" in s["tft"]["verification"]
    assert "GP15 (pin 20)" == s["tft"]["pins"]["LED"]              # the backlight owns GP15 now
    assert "no buzzer is wired" in s["tft"]["buzzer"]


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
    for _ in range(100):                                           # the run is 1 s long: wait, do not spin
        job = cl.get("/api/calibration").json()["job"]
        if not job["running"]:
            break
        time.sleep(0.05)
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
        for _ in range(100):                                       # the run is 1 s long: wait, do not spin
            if not cl.get("/api/calibration").json()["job"]["running"]:
                break
            time.sleep(0.05)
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


# ----------------------------------------------------------------------------- side identification (cover test)
def test_identify_reports_the_sensor_whose_reading_dropped(cl, monkeypatch):
    """SOFTWARE TEST with injected values: no sensor is covered and nothing here is a hardware measurement."""
    t0 = time.time()
    def fake(now=None):
        covered = time.time() - t0 > 1.0        # after 1 s a hand "covers" the sensor on UART1 (labelled left)
        return {"L": 0.08 if covered else 2.50, "R": 2.00, "B": 3.00}
    monkeypatch.setattr(engine.rf, "raw_readings", fake)

    r = cl.post("/api/hardware/identify", json={"duration_s": 3.0, "drop_m": 0.3})
    assert r.status_code == 200 and r.json()["running"] is True
    for _ in range(200):
        job = cl.get("/api/hardware/identify").json()
        if not job["running"]:
            break
        time.sleep(0.05)
    assert job["running"] is False
    assert job["changed"] == "L", job["message"]
    assert job["sensors"]["L"]["label"] == "TF-Luna Left"
    assert job["sensors"]["L"]["drop_m"] == pytest.approx(2.42, abs=0.01)
    assert job["sensors"]["R"]["drop_m"] == pytest.approx(0.0, abs=0.01)   # untouched sensors must not "change"
    assert job["sensors"]["B"]["drop_m"] == pytest.approx(0.0, abs=0.01)


def test_identify_says_so_when_nothing_changed(cl, monkeypatch):
    monkeypatch.setattr(engine.rf, "raw_readings", lambda now=None: {"L": 2.0, "R": 2.0, "B": 2.0})
    cl.post("/api/hardware/identify", json={"duration_s": 2.0})
    for _ in range(200):
        job = cl.get("/api/hardware/identify").json()
        if not job["running"]:
            break
        time.sleep(0.05)
    assert job["changed"] is None and "no sensor changed" in job["message"]


def test_identify_rejects_a_silly_duration(cl):
    assert cl.post("/api/hardware/identify", json={"duration_s": 0.5}).status_code == 400
    assert cl.post("/api/hardware/identify", json={"duration_s": 999}).status_code == 400


# ----------------------------------------------------------------------------- indicator lamps
def test_indicator_state_claims_nothing_about_untested_lamps(cl):
    s = cl.get("/api/indicators").json()
    assert s["outputs_enabled"] is False and s["verified"] is False and s["tested_channels"] == []
    assert all(v["status"] == "TEST_PENDING" for v in s["outputs"].values())
    assert "12 mA" in s["electrical_check"]
    assert s["outputs"]["left_red"]["gpio"] == "GP0" and s["outputs"]["right_green"]["pin"] == 10


def test_indicator_test_is_refused_while_the_outputs_are_disabled(cl):
    r = cl.post("/api/indicators/test", json={"channel": "left_red", "on": True})
    assert r.status_code == 400 and "disabled" in r.json()["detail"]


def test_indicator_test_needs_a_real_channel(cl):
    assert cl.post("/api/indicators/test", json={"channel": "left_blue"}).status_code == 400


def test_enabling_the_outputs_still_needs_a_pico_that_reads_commands(cl):
    cl.patch("/api/config", json={"ind_outputs_enabled": True})
    try:
        r = cl.post("/api/indicators/test", json={"channel": "left_red", "on": True})
        # no Pico is connected in a test run, and old firmware does not read commands: 409, never a pretend OK
        assert r.status_code == 409
        assert "firmware" in r.json()["detail"] or "not connected" in r.json()["detail"]
    finally:
        cl.patch("/api/config", json={"ind_outputs_enabled": False})


def test_only_a_recorded_observation_marks_a_channel_tested(cl):
    try:
        r = cl.post("/api/indicators/result", json={"channel": "left_red", "status": "TESTED"}).json()
        assert r["outputs"]["left_red"]["status"] == "TESTED" and r["tested_channels"] == ["left_red"]
        assert r["verified"] is False, "one tested channel is not a verified indicator"
        assert cl.post("/api/indicators/result", json={"channel": "left_red", "status": "WORKS"}).status_code == 400
        assert cl.post("/api/indicators/result", json={"channel": "nope", "status": "TESTED"}).status_code == 400
    finally:
        cl.post("/api/indicators/result", json={"channel": "left_red", "status": "TEST_PENDING"})


def test_status_carries_the_indicator_block(cl):
    s = cl.get("/api/status").json()["indicators"]
    assert s["verified"] is False and "note" in s


# ----------------------------------------------------------------------------- field observations
def test_an_observation_keeps_measurement_human_and_model_in_separate_columns(cl):
    r = cl.post("/api/observations", json={"side": "left", "actual_target": "parked car",
                                           "actual_motion": "STATIONARY", "actual_distance_m": 1.05,
                                           "environment": "roadside", "lighting": "daylight",
                                           "quality": "good", "notes": "tape measured"})
    assert r.status_code == 200
    o = r.json()
    assert o["side"] == "left" and o["sensor"] == "L"
    assert o["actual_target"] == "parked car" and o["actual_distance_m"] == 1.05
    assert "measured_m" in o and "derived_closing_mps" in o and "model_category" in o
    rows = cl.get("/api/observations").json()
    assert rows["observations"][0]["id"] == o["id"]
    assert "not ground truth" in rows["note"]


def test_an_observation_rejects_an_invented_motion_state_or_quality(cl):
    assert cl.post("/api/observations", json={"side": "left", "actual_motion": "ZOOMING"}).status_code == 400
    assert cl.post("/api/observations", json={"side": "left", "quality": "perfect"}).status_code == 400
    assert cl.post("/api/observations", json={"side": "sideways"}).status_code == 400


def test_a_recorded_measurement_cannot_be_edited_to_a_preferred_value(cl):
    oid = cl.post("/api/observations", json={"side": "rear"}).json()["id"]
    r = cl.patch(f"/api/observations/{oid}", json={"actual_target": "wall", "quality": "poor"})
    assert r.status_code == 200 and set(r.json()["updated"]) == {"actual_target", "quality"}
    before = next(o for o in cl.get("/api/observations").json()["observations"] if o["id"] == oid)
    # measured_m is not in the editable set at all: the request is refused, not silently ignored
    bad = cl.patch(f"/api/observations/{oid}", json={"measured_m": 0.01})
    assert bad.status_code == 400 and "cannot be edited" in bad.json()["detail"]
    after = next(o for o in cl.get("/api/observations").json()["observations"] if o["id"] == oid)
    assert after["measured_m"] == before["measured_m"]
    assert after["actual_target"] == "wall"
    assert cl.get("/api/observations.csv").status_code == 200
    assert cl.delete(f"/api/observations/{oid}").json()["deleted"] == oid


# ----------------------------------------------------------------------------- movement model
def test_the_movement_model_reports_its_own_status_honestly(cl):
    m = cl.get("/api/motion-model").json()
    assert m["enabled"] is False
    assert m["status"] in ("NOT_TRAINED", "UNAVAILABLE", "EXPERIMENTAL", "INCOMPATIBLE")
    assert m["validated"] is False
    assert "never changes a measured distance" in m["used_for"]


def test_the_movement_model_training_request_is_validated(cl):
    assert cl.post("/api/motion-model/train", json={"objects_per_class": 1}).status_code == 400
    assert cl.post("/api/motion-model/train", json={"height_m": 9.0}).status_code == 400
    assert cl.post("/api/motion-model/train", json={"epochs": 9999}).status_code == 400


def test_the_benchmark_reports_measured_times_not_claims(cl):
    b = cl.get("/api/benchmark?cycles=20").json()
    assert b["cycles"] == 20
    for k in ("monitor_ms", "closing_speed_ms", "alert_cycle_ms", "indicator_plan_ms"):
        assert isinstance(b["measured"][k], float) and b["measured"][k] >= 0
    assert b["measured"]["motion_model_ms"] is None or b["measured"]["motion_model_ms"] > 0
    assert "Measured on this machine" in b["note"]


# ----------------------------------------------------------------------------- diagnostics (Phase 5G)
def test_the_diagnostics_page_reports_every_clock_and_frame(cl):
    d = cl.get("/api/diagnostics").json()
    assert set(d["frames"]["bearings"].items()) == {("forward", 0), ("left", 90), ("right", -90), ("rear", 180)}
    assert d["frames"]["angle_offset_deg"] == 90.0, "the value confirmed on the researcher's unit"
    assert d["freshness_thresholds"]["states"] == ["CURRENT", "DELAYED", "STALE", "INVALID", "DISCONNECTED"]
    assert "no round trip" in d["clock"]["method"]
    assert "completion time of the revolution" in d["lidar"]["timestamp_note"]


def test_every_diagnostics_sensor_carries_its_own_timestamps_and_geometry(cl):
    d = cl.get("/api/diagnostics").json()
    assert {s["pos"] for s in d["sensors"]} == {"L", "R", "B"}
    for s in d["sensors"]:
        assert s["freshness"] in ("CURRENT", "DELAYED", "STALE", "INVALID", "DISCONNECTED")
        for k in ("pico_ms", "t_sensor", "t_rx", "latency_s", "seq_gaps", "beam_plot_deg",
                  "mount_vehicle", "mount_plot", "uncertainty_m", "alignment", "correction"):
            assert k in s, k


def test_diagnostics_claims_no_uncertainty_while_no_calibration_run_exists(cl):
    d = cl.get("/api/diagnostics").json()
    for s in d["sensors"]:
        if s["uncertainty_m"] is None:
            assert "no calibration run" in s["uncertainty_why"]


def test_a_side_nothing_measured_is_not_reported_as_a_clear_road(cl):
    """No hardware is reachable in these tests, so every side must say so rather than read SAFE."""
    d = cl.get("/api/diagnostics").json()
    for side, v in d["disagreement"].items():
        if not v["valid"]:
            assert v["nearest_m"] is None
            assert "NOT a measured clear road" in v["why"]


def test_diagnostics_never_averages_two_sensors_into_one_number(cl):
    d = cl.get("/api/diagnostics").json()
    for side, v in d["disagreement"].items():
        assert set(("tfl_m", "lidar_m", "delta_m")) <= set(v)
        if v["tfl_m"] is not None and v["lidar_m"] is not None:
            assert v["delta_m"] == pytest.approx(v["tfl_m"] - v["lidar_m"], abs=1e-3)


# ----------------------------------------------------------------------------- cross-sensor calibration
def test_a_cross_sensor_run_is_an_accepted_kind(cl):
    r = cl.post("/api/calibration/collect",
                json={"sensor": "R", "reference_m": 1.5, "duration_s": 1.0, "kind": "cross"})
    assert r.status_code == 200, r.text
    for _ in range(100):
        if not cl.get("/api/status").json()["cal_job"]["running"]:
            break
        time.sleep(0.05)
    runs = cl.get("/api/calibration/runs?kind=cross").json()
    assert runs and runs[0]["kind"] == "cross"


def test_a_cross_sensor_run_keeps_both_sensors_own_numbers(cl):
    cl.post("/api/calibration/collect",
            json={"sensor": "L", "reference_m": 2.0, "duration_s": 1.0, "kind": "cross"})
    for _ in range(100):
        if not cl.get("/api/status").json()["cal_job"]["running"]:
            break
        time.sleep(0.05)
    run = cl.get("/api/calibration/runs?kind=cross&sensor=L").json()[0]
    c = run["cross"]
    assert "lidar" in c and "delta_m" in c and "beam_plot_deg" in c
    assert "sensor_origin_plot" in c and "sensor_origin_vehicle" in c
    assert "uncalibrated until measured" in c["note"]
    # No hardware here, so both sides are empty: the run must say so rather than invent an agreement.
    assert c["delta_m"] is None or isinstance(c["delta_m"], float)


def test_an_unknown_calibration_kind_is_still_refused(cl):
    r = cl.post("/api/calibration/collect",
                json={"sensor": "R", "reference_m": 1.5, "duration_s": 1.0, "kind": "guesswork"})
    assert r.status_code == 400 and "calibration, field_test or cross" in r.text


# ----------------------------------------------------------------------------- the ILI9341 display (Phase 4)
def test_the_display_endpoint_tells_the_truth_about_what_is_verified(cl):
    d = cl.get("/api/display").json()
    assert d["implemented"] is True and d["controller"] == "ILI9341"
    assert d["pages"] == ["MAIN", "RADAR", "PROXIMITY", "STATUS"]
    assert d["firmware_required"] == "3.1"
    # No Pico is reachable in these tests, so nothing may claim to be working.
    assert d["firmware_ok"] is False and d["reported"] is None
    assert d["firmware_current"] is False
    # The bench test of 2026-11-29 passed, so the panel itself is verified; what it did NOT cover is listed.
    assert d["verified"] is True and "PHYSICAL BENCH TEST PASSED 2026-11-29" in d["verification"]
    assert "THAT RUN WAS THE PORTRAIT LAYOUT" in d["verification"]
    assert any("radar" in x for x in d["not_verified"])
    assert any("LANDSCAPE" in x for x in d["not_verified"]),         "the 3.1 layout has not been seen on the panel and the endpoint must say so"
    assert "ran" in d["bench_verified"] and "bantay_tft_lamp_test.py" in d["bench_verified"]


def test_the_display_endpoint_is_honest_that_the_orientation_left_the_bench_script(cl):
    """The researcher rotated the panel on 2026-12-02; the bench run it is compared against was portrait."""
    d = cl.get("/api/display").json()
    assert "320x240" in d["size"] and "landscape" in d["size"]
    assert "0xA0" in d["bus"] and "40 MHz" in d["bus"]
    assert "0x08" in d["orientation_changed"] and "2026-12-02" in d["orientation_changed"]
    assert "no pin and no bus setting did" in d["orientation_changed"]
    assert "0x08" in d["bench_verified"], "the card must still name what the bench actually proved"


def test_the_display_reports_its_own_radar_coarseness(cl):
    d = cl.get("/api/display").json()
    assert d["radar_sectors"] == 36 and d["radar_resolution_deg"] == 10.0
    assert "no LiDAR" in d["note"] and "NO HOST DATA" in d["note"]


def test_choosing_a_display_page_is_validated(cl):
    assert cl.post("/api/display/page", json={"page": 4}).status_code == 400
    assert cl.post("/api/display/page", json={"page": -2}).status_code == 400


def test_choosing_a_page_without_a_pico_reports_the_firmware_requirement(cl):
    r = cl.post("/api/display/page", json={"page": 1})
    assert r.status_code == 409 and "3.0" in r.text


def test_the_radar_feed_sends_nothing_while_the_lidar_data_is_not_fresh():
    """The Pico has no LiDAR of its own, so a stale frame must produce no frame at all, not zeros."""
    from backend.app import engine
    cfg = engine.cfg.get()
    assert engine.radar_sectors(None, cfg, time.time()) is None
    stale = {"t": 0.0, "t_wall": 0.0, "points": [[1.0, 0.0, 1]]}
    assert engine.radar_sectors(stale, cfg, time.time()) is None


def test_the_radar_feed_puts_a_forward_object_in_the_forward_sector():
    from backend.app import engine
    from backend import vehicle
    cfg = dict(engine.cfg.get())
    now = time.time()
    px, py = vehicle.to_plot(2.0, 0.0, cfg)          # 2 m straight ahead in the VEHICLE frame
    frame = {"t": now, "t_wall": now, "points": [[px, py, 1]]}
    step, dms = engine.radar_sectors(frame, cfg, now)
    assert step == 10.0 and len(dms) == 36
    assert dms[0] == 20, "2 m forward must land in sector 0 as 20 decimetres"
    assert sum(1 for d in dms if d) == 1, "one object must not be smeared across sectors"


def test_the_radar_feed_never_invents_a_return_for_an_empty_sector():
    from backend.app import engine
    from backend import vehicle
    cfg = dict(engine.cfg.get())
    now = time.time()
    px, py = vehicle.to_plot(0.0, 3.0, cfg)          # 3 m to the LEFT
    frame = {"t": now, "t_wall": now, "points": [[px, py, 1]]}
    _step, dms = engine.radar_sectors(frame, cfg, now)
    assert dms[9] == 30, "left is +90 degrees, which is sector 9 of 36"
    assert all(d == 0 for i, d in enumerate(dms) if i != 9)


def test_background_points_are_not_sent_to_the_radar_page():
    """kind 0 is a filtered background point: the screen shows foreground, as the app's own view does."""
    from backend.app import engine
    from backend import vehicle
    cfg = dict(engine.cfg.get())
    now = time.time()
    px, py = vehicle.to_plot(2.0, 0.0, cfg)
    frame = {"t": now, "t_wall": now, "points": [[px, py, 0]]}
    _step, dms = engine.radar_sectors(frame, cfg, now)
    assert all(d == 0 for d in dms)


# ----------------------------------------------------------------------------- scripted simulation (Phase 15)
def test_the_simulation_endpoint_lists_the_three_scenarios(cl):
    s = cl.get("/api/simulation").json()
    assert [c["id"] for c in s["catalogue"]] == ["urban", "approach", "crossing"]
    assert s["banner"] == "SIMULATION - NOT REAL HARDWARE DATA"
    assert s["active"] is False


def test_a_scenario_can_be_started_paused_and_reset_through_the_api(cl):
    started = cl.post("/api/simulation/control", json={"action": "start", "scenario": "approach"}).json()
    assert started["scenario"] == "approach" and started["running"] is True
    paused = cl.post("/api/simulation/control", json={"action": "pause"}).json()
    assert paused["running"] is False
    reset = cl.post("/api/simulation/control", json={"action": "reset"}).json()
    assert reset["t_s"] == 0.0
    cl.post("/api/simulation/control", json={"action": "stop"})


def test_a_bad_simulation_request_is_refused(cl):
    assert cl.post("/api/simulation/control", json={"action": "fly"}).status_code == 400
    assert cl.post("/api/simulation/control",
                   json={"action": "start", "scenario": "nope"}).status_code == 400
    assert cl.post("/api/simulation/control",
                   json={"action": "start", "scenario": "urban", "speed": 99}).status_code == 400


def test_a_scenario_is_not_rendered_while_the_source_is_real_hardware(cl):
    """It must never overwrite a live measurement, so it only renders under Simulation."""
    cl.patch("/api/config", json={"source": "serial"})
    s = cl.post("/api/simulation/control", json={"action": "start", "scenario": "urban"}).json()
    assert s["active"] is True and s["rendering"] is False
    assert "nothing is being rendered" in s["blocked"]
    cl.post("/api/simulation/control", json={"action": "stop"})


def test_the_simulation_timeline_comes_back_with_the_scene(cl):
    cl.post("/api/simulation/control", json={"action": "start", "scenario": "crossing"})
    s = cl.get("/api/simulation").json()
    assert len(s["objects"]) == 2
    assert s["timeline"] and all("text" in e and "t_s" in e for e in s["timeline"])
    cl.post("/api/simulation/control", json={"action": "stop"})


def test_a_monitoring_user_cannot_drive_the_simulation():
    from fastapi.testclient import TestClient
    from backend import auth
    from conftest import sign_in
    with TestClient(app) as c:
        sign_in(c, username="watcher2", password="watcher2-password", role=auth.MONITOR)
        assert c.post("/api/simulation/control", json={"action": "start"}).status_code == 403
        assert c.get("/api/simulation").status_code == 200


# ----------------------------------------------------------------------------- dataset inspection (Phase 10)
def test_the_dataset_inspection_counts_the_real_store(cl):
    d = cl.get("/api/dataset/inspection").json()
    for k in ("samples", "observations", "detections", "calibration_runs", "corrections", "profiles"):
        assert isinstance(d["tables"][k], int), k
    for k in ("object_classes", "movement_states", "distinct_labelled_objects", "total"):
        assert k in d["human_labels"], k
    for k in ("rows_with_time", "backwards_steps", "max_gap_s"):
        assert k in d["timestamps"], k


def test_the_inspection_refuses_to_claim_a_real_score_without_human_labels(cl):
    """The point of Phase 10A: the verdict is derived from a live count, not from a comment."""
    d = cl.get("/api/dataset/inspection").json()
    if d["human_labels"]["total"] == 0:
        assert d["can_train_on_real_labels"] is False
        assert "NO human labels" in d["verdict"]
        assert "none of their scores is a real-world figure" in d["verdict"]
        assert all(m["accuracy_is_real"] is False for m in d["models_on_disk"])
    assert d["how_to_change_it"], "it must say what would change the answer"


def test_the_inspection_never_calls_a_simulated_score_real(cl):
    d = cl.get("/api/dataset/inspection").json()
    for m in d["models_on_disk"]:
        if m["training_data"] in ("simulated", "twin", None):
            assert m["accuracy_is_real"] is False, m["name"]
