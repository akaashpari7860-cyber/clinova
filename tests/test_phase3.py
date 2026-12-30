"""Automated tests for Clinova Phase 3 (Ambulance Intake Form & Validation)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.config import PROTOTYPE_BANNER, Settings
from backend.main import create_app
from backend.storage import DemoStore


@pytest.fixture()
def client() -> TestClient:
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
    app = create_app(settings=settings, store_override=DemoStore())
    return TestClient(app)


def login_headers(client: TestClient, email: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"email": email, "password": "DemoPass123!"})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def valid_payload(**overrides) -> dict:
    base = {
        "patient_name": "Arun Prasad (Fake)",
        "age": 35,
        "sex": "male",
        "is_pregnant": False,
        "injury_type": "Road Traffic Accident",
        "injury_notes": "Fake leg fracture and bleeding",
        "needs_blood": True,
        "blood_group": "O+",
        "allergies": "Penicillin",
        "pickup_address": "Kathipara Junction, Guindy, Chennai",
        "pickup_lat": 13.0076,
        "pickup_lng": 80.2055,
        "respiratory_rate": 22,
        "spo2": 94,
        "on_oxygen": True,
        "systolic_bp": 98,
        "heart_rate": 115,
        "consciousness": "alert",
        "temperature_c": 37.1,
    }
    base.update(overrides)
    return base


def test_ambulance_page_serves_with_banner_and_theme(client: TestClient) -> None:
    r = client.get("/ambulance.html")
    assert r.status_code == 200
    assert PROTOTYPE_BANNER in r.text
    assert 'href="styles.css"' in r.text
    assert client.get("/ambulance.js").status_code == 200


def test_ambulance_creates_case_and_starts_event_timeline(client: TestClient) -> None:
    amb_h = login_headers(client, "ambulance@clinova.demo")
    r = client.post("/api/cases", headers=amb_h, json=valid_payload())
    assert r.status_code == 201, r.text
    body = r.json()
    case = body["case"]
    assert case["case_code"].startswith("CLN-")
    assert case["patient_name"] == "Arun Prasad (Fake)"
    assert case["status"] in ("created", "awaiting_hospital", "manual_control_room")
    assert len(body["events"]) >= 2
    intake_ev = next(e for e in body["events"] if e["step_name"] == "INTAKE")
    assert intake_ev["status"] == "ok"

    # Detail endpoint returns the case + timeline
    detail = client.get(f"/api/cases/{case['id']}", headers=amb_h)
    assert detail.status_code == 200
    assert detail.json()["case"]["id"] == case["id"]
    assert len(detail.json()["events"]) >= 2


def test_missing_vitals_allowed_and_logged_as_warning(client: TestClient) -> None:
    amb_h = login_headers(client, "ambulance@clinova.demo")
    r = client.post(
        "/api/cases",
        headers=amb_h,
        json=valid_payload(respiratory_rate=None, spo2=None, temperature_c=None),
    )
    assert r.status_code == 201
    ev = next(e for e in r.json()["events"] if e["step_name"] == "INTAKE")
    assert ev["status"] == "warn"
    assert "Missing vitals" in ev["message"]


@pytest.mark.parametrize(
    "bad_fields",
    [
        {"age": -1},
        {"age": 135},
        {"sex": "male", "is_pregnant": True},
        {"sex": "female", "age": 7, "is_pregnant": True},
        {"respiratory_rate": 0},
        {"respiratory_rate": 95},
        {"spo2": 105},
        {"spo2": 20},
        {"systolic_bp": 10},
        {"systolic_bp": 340},
        {"heart_rate": 5},
        {"heart_rate": 300},
        {"temperature_c": 98.6},  # Fahrenheit mistake
        {"temperature_c": 18.0},
        {"pickup_lat": 0.0, "pickup_lng": 0.0},
        {"pickup_lat": 95.0},
        {"blood_group": "Z+"},
        {"consciousness": "sleepy"},
    ],
)
def test_impossible_values_are_rejected(client: TestClient, bad_fields: dict) -> None:
    amb_h = login_headers(client, "ambulance@clinova.demo")
    r = client.post("/api/cases", headers=amb_h, json=valid_payload(**bad_fields))
    assert r.status_code == 422, f"Expected 422 for {bad_fields}, got {r.status_code}: {r.text}"


def test_only_ambulance_and_super_admin_can_create_cases(client: TestClient) -> None:
    for email in ("doctor@clinova.demo", "hospadmin@clinova.demo", "patient@clinova.demo"):
        h = login_headers(client, email)
        r = client.post("/api/cases", headers=h, json=valid_payload())
        assert r.status_code == 403, f"{email} should not be able to create cases"

    # Super admin CAN create a case (in Anna Nagar so it routes away from Guindy)
    sa_h = login_headers(client, "superadmin@clinova.demo")
    ok = client.post(
        "/api/cases",
        headers=sa_h,
        json=valid_payload(
            pickup_address="Anna Nagar Tower, Chennai",
            pickup_lat=13.0858,
            pickup_lng=80.2102,
            needs_blood=False,
        ),
    )
    assert ok.status_code == 201
    new_case_id = ok.json()["case"]["id"]

    # Guindy doctor cannot view a case assigned to another hospital
    doc_h = login_headers(client, "doctor@clinova.demo")
    assert client.get(f"/api/cases/{new_case_id}", headers=doc_h).status_code == 404
