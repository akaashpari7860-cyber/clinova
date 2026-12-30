"""Automated tests for Clinova Phase 7 (Live Re-routing & Shadow Mode ICU Warnings)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app
from backend.shadow_mode import compute_shadow_mode
from backend.storage import DemoStore

GUINDY_ID = "11111111-1111-4111-8111-111111111101"
ADYAR_ID = "11111111-1111-4111-8111-111111111102"


@pytest.fixture()
def env() -> tuple[DemoStore, TestClient]:
    store = DemoStore()
    settings = Settings(
        supabase_url="",
        supabase_anon_key="",
        supabase_service_role_key="",
        gemini_api_key="",
        gemini_model="gemini-3.5-flash-lite",
        osrm_base_url="https://router.project-osrm.org",
        app_env="test",
        port=8000,
        demo_mode=True,
    )
    app = create_app(settings=settings, store_override=store)
    return store, TestClient(app)


def login_headers(client: TestClient, email: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"email": email, "password": "DemoPass123!"})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def create_high_guindy_case(client: TestClient, amb_h: dict[str, str], name: str) -> dict:
    r = client.post(
        "/api/cases",
        headers=amb_h,
        json={
            "patient_name": name,
            "age": 34,
            "sex": "male",
            "is_pregnant": False,
            "injury_type": "Road Traffic Accident",
            "injury_notes": "Fake trauma for Phase 7",
            "needs_blood": True,
            "blood_group": "O+",
            "allergies": "None",
            "pickup_address": "Kathipara Junction, Guindy, Chennai",
            "pickup_lat": 13.0076,
            "pickup_lng": 80.2055,
            "respiratory_rate": 26,
            "spo2": 90,
            "on_oxygen": True,
            "systolic_bp": 88,
            "heart_rate": 132,
            "consciousness": "alert",
            "temperature_c": 37.0,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_shadow_mode_real_counts_and_no_made_up_time_predictions() -> None:
    hospitals = [
        {"id": "h1", "name": "Hospital Normal", "area": "Chennai", "is_active": True, "icu_beds_available": 4, "icu_beds_total": 6},
        {"id": "h2", "name": "Hospital Shortage", "area": "Chennai", "is_active": True, "icu_beds_available": 1, "icu_beds_total": 4},
        {"id": "h3", "name": "Hospital Full", "area": "Chennai", "is_active": True, "icu_beds_available": 0, "icu_beds_total": 4},
    ]
    cases = [
        {"id": "c1", "assigned_hospital_id": "h1", "status": "awaiting_hospital", "final_severity": "high"},
        {"id": "c2", "assigned_hospital_id": "h2", "status": "awaiting_hospital", "final_severity": "high"},
        {"id": "c3", "assigned_hospital_id": "h3", "status": "en_route", "final_severity": "high"},
    ]
    report = compute_shadow_mode(hospitals, cases)
    assert report["warnings_count"] == 2
    by_id = {h["hospital_id"]: h for h in report["hospitals"]}

    assert by_id["h1"]["warning"] is False
    assert by_id["h1"]["level"] == "normal"

    assert by_id["h2"]["warning"] is True
    assert by_id["h2"]["level"] == "shortage"
    assert by_id["h2"]["icu_beds_available"] == 1
    assert by_id["h2"]["incoming_unreserved_critical"] == 1

    assert by_id["h3"]["warning"] is True
    assert by_id["h3"]["level"] == "exhausted"

    # Strictly NO made-up time prediction anywhere in Shadow Mode messages!
    import re

    for h in report["hospitals"]:
        msg = h["message"].lower()
        assert not re.search(r"\b(minute|minutes|min|mins|hour|hours)\b", msg)


def test_simulate_hospital_full_releases_booking_reroutes_and_alerts_staff(
    env: tuple[DemoStore, TestClient],
) -> None:
    store, client = env
    amb_h = login_headers(client, "ambulance@clinova.demo")
    doc_h = login_headers(client, "doctor@clinova.demo")
    ha_h = login_headers(client, "hospadmin@clinova.demo")

    oplus_before = next(
        b["units_available"]
        for b in store.state["blood_inventory"]
        if b["hospital_id"] == GUINDY_ID and b["blood_group"] == "O+"
    )

    # 1. Create case -> matched to Guindy -> Doctor accepts & reserves ICU + O+ blood + Dr. Karthik
    created = create_high_guindy_case(client, amb_h, "Reroute Demo Patient (Fake)")
    cid = created["case"]["id"]
    req_id = created["requests"][0]["id"]
    acc = client.post(f"/api/requests/{req_id}/accept", headers=doc_h, json={}).json()
    doc_reserved_id = acc["doctor_id_reserved"]

    # Confirm blood & doctor were reserved
    oplus_mid = next(
        b["units_available"]
        for b in store.state["blood_inventory"]
        if b["hospital_id"] == GUINDY_ID and b["blood_group"] == "O+"
    )
    assert oplus_mid == oplus_before - 1

    # 2. Hospital Admin triggers "Simulate hospital full" on Guindy
    sim = client.post(f"/api/hospitals/{GUINDY_ID}/simulate-full", headers=ha_h)
    assert sim.status_code == 200, sim.text
    body = sim.json()
    assert body["ok"] is True
    assert body["rerouted_count"] >= 1
    switched = next(x for x in body["rerouted_cases"] if x["case_id"] == cid)
    assert switched["new_hospital_id"] is not None
    assert switched["new_hospital_id"] != GUINDY_ID

    # 3. Guindy is now FULL (0 ICU, 0 trauma), AND old blood + doctor were released cleanly
    assert store.state["hospitals"][GUINDY_ID]["icu_beds_available"] == 0
    assert store.state["hospitals"][GUINDY_ID]["trauma_beds_available"] == 0
    oplus_after = next(
        b["units_available"]
        for b in store.state["blood_inventory"]
        if b["hospital_id"] == GUINDY_ID and b["blood_group"] == "O+"
    )
    assert oplus_after == oplus_before
    doc_row = next(d for d in store.state["doctors"] if d["id"] == doc_reserved_id)
    assert doc_row["is_available"] is True
    assert store.state["requests"][req_id]["status"] == "rerouted"

    # 4. Case now points to the new hospital with a fresh pending request and REROUTE_ALERT event
    detail = client.get(f"/api/cases/{cid}", headers=amb_h).json()
    assert detail["case"]["assigned_hospital_id"] == switched["new_hospital_id"]
    assert detail["case"]["status"] == "awaiting_hospital"
    assert any(e["step_name"] == "REROUTE_ALERT" for e in detail["events"])

    # 5. Live alerts feed alerts ambulance staff, and Shadow Mode flags Guindy as exhausted
    alerts = client.get("/api/alerts", headers=amb_h).json()
    assert any(a["step_name"] == "REROUTE_ALERT" and a["case_id"] == cid for a in alerts)

    shadow = client.get("/api/shadow-mode", headers=amb_h).json()
    guindy_shadow = next(h for h in shadow["hospitals"] if h["hospital_id"] == GUINDY_ID)
    assert guindy_shadow["warning"] is True
    assert guindy_shadow["level"] == "exhausted"


def test_manual_capacity_zero_auto_reroutes_pending_high_case(
    env: tuple[DemoStore, TestClient],
) -> None:
    store, client = env
    amb_h = login_headers(client, "ambulance@clinova.demo")
    ha_h = login_headers(client, "hospadmin@clinova.demo")

    created = create_high_guindy_case(client, amb_h, "Manual Zero ICU Patient (Fake)")
    cid = created["case"]["id"]
    assert created["case"]["assigned_hospital_id"] == GUINDY_ID

    # Hospital admin manually updates ICU available to 0
    upd = client.patch(
        f"/api/hospitals/{GUINDY_ID}/capacity",
        headers=ha_h,
        json={
            "icu_beds_total": 6,
            "icu_beds_available": 0,
            "trauma_beds_total": 10,
            "trauma_beds_available": 5,
            "operating_rooms_total": 4,
            "operating_rooms_available": 2,
            "ventilators_total": 8,
            "ventilators_available": 4,
        },
    )
    assert upd.status_code == 200
    assert any(c["case_id"] == cid for c in upd.json()["rerouted_cases"])

    detail = client.get(f"/api/cases/{cid}", headers=amb_h).json()
    assert detail["case"]["assigned_hospital_id"] != GUINDY_ID


def test_phase7_role_security(env: tuple[DemoStore, TestClient]) -> None:
    _, client = env
    ha_h = login_headers(client, "hospadmin@clinova.demo")
    doc_h = login_headers(client, "doctor@clinova.demo")
    amb_h = login_headers(client, "ambulance@clinova.demo")
    pt_h = login_headers(client, "patient@clinova.demo")

    # Hospital admin (Guindy) cannot simulate-full on Adyar
    assert client.post(f"/api/hospitals/{ADYAR_ID}/simulate-full", headers=ha_h).status_code == 403
    # Doctor, ambulance, patient cannot simulate-full
    for h in (doc_h, amb_h, pt_h):
        assert client.post(f"/api/hospitals/{GUINDY_ID}/simulate-full", headers=h).status_code == 403
    # Patient cannot view Shadow Mode or staff alerts
    assert client.get("/api/shadow-mode", headers=pt_h).status_code == 403
    assert client.get("/api/alerts", headers=pt_h).status_code == 403
