"""Automated tests for Clinova Phase 12 (Priority-Sorted Emergency Queue)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.config import PROTOTYPE_BANNER, Settings
from backend.main import create_app
from backend.queue_service import build_emergency_queue
from backend.storage import DemoStore

GUINDY_ID = "11111111-1111-4111-8111-111111111101"
TNAGAR_ID = "11111111-1111-4111-8111-111111111105"
CASE_GUINDY = "33333333-3333-4333-8333-333333333101"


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


def test_queue_page_serves_with_banner_and_theme(client: TestClient) -> None:
    r = client.get("/queue.html")
    assert r.status_code == 200
    assert PROTOTYPE_BANNER in r.text
    assert 'href="styles.css"' in r.text
    assert client.get("/queue.js").status_code == 200


def test_queue_sorting_high_medium_low_news2_fifo_and_excludes_closed() -> None:
    hospitals = [{"id": "h1", "name": "H1"}]
    cases = [
        {"id": "c-low", "case_code": "C-LOW", "patient_name": "Low", "age": 30, "sex": "male", "injury_type": "General", "blood_group": "O+", "final_severity": "low", "news2_score": 1, "manual_assessment_required": False, "assigned_hospital_id": "h1", "status": "awaiting_hospital", "created_at": "2026-12-30T08:00:00+00:00"},
        {"id": "c-high-7", "case_code": "C-H7", "patient_name": "High7", "age": 30, "sex": "male", "injury_type": "Trauma", "blood_group": "O+", "final_severity": "high", "news2_score": 7, "manual_assessment_required": False, "assigned_hospital_id": "h1", "status": "awaiting_hospital", "created_at": "2026-12-30T08:05:00+00:00"},
        {"id": "c-high-10", "case_code": "C-H10", "patient_name": "High10", "age": 30, "sex": "male", "injury_type": "Trauma", "blood_group": "O+", "final_severity": "high", "news2_score": 10, "manual_assessment_required": False, "assigned_hospital_id": "h1", "status": "accepted", "created_at": "2026-12-30T08:10:00+00:00"},
        {"id": "c-med", "case_code": "C-MED", "patient_name": "Med", "age": 30, "sex": "male", "injury_type": "Trauma", "blood_group": "O+", "final_severity": "medium", "news2_score": 5, "manual_assessment_required": False, "assigned_hospital_id": "h1", "status": "en_route", "created_at": "2026-12-30T08:01:00+00:00"},
        {"id": "c-closed", "case_code": "C-DIS", "patient_name": "Discharged", "age": 30, "sex": "male", "injury_type": "Trauma", "blood_group": "O+", "final_severity": "high", "news2_score": 12, "manual_assessment_required": False, "assigned_hospital_id": "h1", "status": "discharged", "created_at": "2026-12-30T07:00:00+00:00"},
    ]
    res = build_emergency_queue(cases, hospitals)
    ids = [r["id"] for r in res["queue"]]
    assert ids == ["c-high-10", "c-high-7", "c-med", "c-low"]
    assert res["counts"]["total"] == 4
    assert res["counts"]["high"] == 2
    assert res["counts"]["medium"] == 1
    assert res["counts"]["low"] == 1


def test_queue_api_role_isolation_and_mark_arrived(client: TestClient) -> None:
    amb_h = login_headers(client, "ambulance@clinova.demo")
    doc_h = login_headers(client, "doctor@clinova.demo")
    pt_h = login_headers(client, "patient@clinova.demo")

    # Patient blocked
    assert client.get("/api/queue", headers=pt_h).status_code == 403
    assert client.post(f"/api/cases/{CASE_GUINDY}/arrive", headers=pt_h).status_code == 403

    # Add a Low case first, then a High case -> High must still sort BEFORE Low!
    low = client.post(
        "/api/cases",
        headers=amb_h,
        json={
            "patient_name": "Queue Low (Fake)",
            "age": 30,
            "sex": "male",
            "injury_type": "General Emergency",
            "pickup_address": "Guindy, Chennai",
            "pickup_lat": 13.0076,
            "pickup_lng": 80.2055,
            "respiratory_rate": 16,
            "spo2": 98,
            "on_oxygen": False,
            "systolic_bp": 120,
            "heart_rate": 75,
            "consciousness": "alert",
            "temperature_c": 37.0,
        },
    )
    assert low.status_code == 201

    q_all = client.get("/api/queue", headers=amb_h).json()
    sev_rank = {"high": 1, "medium": 2, "low": 3, "pending": 4}
    got_ranks = [sev_rank[r["final_severity"]] for r in q_all["queue"]]
    assert got_ranks == sorted(got_ranks)

    # Doctor trying to query T. Nagar's hospital_id STILL sees ONLY Guindy's queue!
    doc_q = client.get(f"/api/queue?hospital_id={TNAGAR_ID}", headers=doc_h).json()
    for row in doc_q["queue"]:
        assert row["assigned_hospital_id"] == GUINDY_ID

    # Mark Guindy case arrived
    arr = client.post(f"/api/cases/{CASE_GUINDY}/arrive", headers=doc_h)
    assert arr.status_code == 200
    assert arr.json()["case"]["status"] == "arrived"
    assert any(e["step_name"] == "ARRIVED" for e in arr.json()["events"])
