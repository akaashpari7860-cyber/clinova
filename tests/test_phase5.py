"""Automated tests for Clinova Phase 5 (Hospital Choice, Blood Matching, OSRM Fallback, Timeline)."""

from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app
from backend.matching import (
    fetch_travel_time,
    get_compatible_blood_groups,
    match_hospitals,
)
from backend.storage import DemoStore

GUINDY_ID = "11111111-1111-4111-8111-111111111101"
ADYAR_ID = "11111111-1111-4111-8111-111111111102"
ANNA_NAGAR_ID = "11111111-1111-4111-8111-111111111103"


@pytest.fixture()
def store_and_client() -> tuple[DemoStore, TestClient]:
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


# ---------------- Exact Red Cell Compatibility Rules ----------------

@pytest.mark.parametrize(
    "patient_group,expected_set",
    [
        ("O-", {"O-"}),
        ("O+", {"O+", "O-"}),
        ("A-", {"A-", "O-"}),
        ("A+", {"A+", "A-", "O+", "O-"}),
        ("B-", {"B-", "O-"}),
        ("B+", {"B+", "B-", "O+", "O-"}),
        ("AB-", {"AB-", "A-", "B-", "O-"}),
        ("AB+", {"O-", "O+", "A-", "A+", "B-", "B+", "AB-", "AB+"}),
        ("Unknown", {"O-"}),
    ],
)
def test_red_cell_compatibility_rules(patient_group: str, expected_set: set[str]) -> None:
    got = set(get_compatible_blood_groups(patient_group))
    assert got == expected_set


# ---------------- Filtering & Ranking Rules ----------------

def test_filters_out_hospitals_lacking_specialist_bed_or_safe_blood() -> None:
    store = DemoStore()
    hospitals = store.list_hospitals({"role": "ambulance"}, "")

    # 1. Severe Burns requires Burn Specialist -> ONLY Adyar has a Burn Specialist
    burn_case = {
        "injury_type": "Severe Burns",
        "final_severity": "high",
        "needs_blood": False,
        "blood_group": "O+",
        "pickup_lat": 13.0850,  # right at Anna Nagar!
        "pickup_lng": 80.2101,
    }
    res_burn = match_hospitals(burn_case, hospitals, use_osrm=False)
    assert res_burn["matched"] is True
    assert res_burn["recommended"]["hospital_id"] == ADYAR_ID
    assert "burn specialist" in res_burn["recommended"]["match_reason"].lower()

    # 2. Unknown blood + active bleeding right at Anna Nagar (Anna Nagar has 0 O- units)
    #    Anna Nagar MUST be filtered out despite being 0 km away!
    bleeding_unknown = {
        "injury_type": "Road Traffic Accident",
        "final_severity": "medium",
        "needs_blood": True,
        "blood_group": "Unknown",
        "pickup_lat": 13.0850,
        "pickup_lng": 80.2101,
    }
    res_blood = match_hospitals(bleeding_unknown, hospitals, use_osrm=False)
    assert res_blood["matched"] is True
    assert res_blood["recommended"]["hospital_id"] != ANNA_NAGAR_ID
    disq_ids = {d["hospital_id"] for d in res_blood["disqualified"]}
    assert ANNA_NAGAR_ID in disq_ids

    # 3. High severity requires ICU bed: set Guindy ICU to 0 (trauma beds still 5)
    #    Patient right outside Guindy must NOT get Guindy for HIGH severity
    for h in hospitals:
        if h["id"] == GUINDY_ID:
            h["icu_beds_available"] = 0
    high_case = {
        "injury_type": "Road Traffic Accident",
        "final_severity": "high",
        "needs_blood": False,
        "blood_group": "O+",
        "pickup_lat": 13.0067,
        "pickup_lng": 80.2206,
    }
    res_icu = match_hospitals(high_case, hospitals, use_osrm=False)
    assert res_icu["matched"] is True
    assert res_icu["recommended"]["hospital_id"] != GUINDY_ID
    assert any(d["hospital_id"] == GUINDY_ID for d in res_icu["disqualified"])


def test_ranks_by_travel_time_first_then_capacity() -> None:
    h_fast_small = {
        "id": "h-fast",
        "name": "Fast Small Hospital",
        "area": "Chennai",
        "phone": "044-1",
        "lat": 13.0,
        "lng": 80.2,
        "is_active": True,
        "icu_beds_available": 1,
        "trauma_beds_available": 1,
        "ventilators_available": 1,
        "doctors": [{"id": "d1", "full_name": "Dr A", "specialty": "Trauma Surgeon", "is_available": True}],
        "blood_inventory": [{"blood_group": "O-", "units_available": 1}],
    }
    h_slow_big = {
        "id": "h-slow",
        "name": "Slow Big Hospital",
        "area": "Chennai",
        "phone": "044-2",
        "lat": 13.1,
        "lng": 80.3,
        "is_active": True,
        "icu_beds_available": 10,
        "trauma_beds_available": 10,
        "ventilators_available": 10,
        "doctors": [{"id": "d2", "full_name": "Dr B", "specialty": "Trauma Surgeon", "is_available": True}],
        "blood_inventory": [{"blood_group": "O-", "units_available": 10}],
    }
    case = {
        "injury_type": "Road Traffic Accident",
        "final_severity": "high",
        "needs_blood": True,
        "blood_group": "O-",
        "pickup_lat": 13.0,
        "pickup_lng": 80.2,
    }

    # Travel time differs: 5 min beats 12 min even with smaller capacity
    def fake_travel_diff(_la1, _lo1, la2, _lo2):
        mins = 5.0 if la2 == 13.0 else 12.0
        return {"minutes": mins, "distance_km": 2.0, "is_estimate": False, "label": f"{int(mins)} minutes away"}

    r1 = match_hospitals(case, [h_slow_big, h_fast_small], travel_fn=fake_travel_diff)
    assert r1["recommended"]["hospital_id"] == "h-fast"
    assert "5 minutes away" in r1["recommended"]["match_reason"]

    # Same travel time (8 min both): higher capacity wins!
    def fake_travel_tie(_la1, _lo1, _la2, _lo2):
        return {"minutes": 8.0, "distance_km": 4.0, "is_estimate": False, "label": "8 minutes away"}

    r2 = match_hospitals(case, [h_fast_small, h_slow_big], travel_fn=fake_travel_tie)
    assert r2["recommended"]["hospital_id"] == "h-slow"


def test_osrm_success_and_fallback_estimate(monkeypatch: pytest.MonkeyPatch) -> None:
    # 1. Mock OSRM HTTP 200 success (480 seconds = 8 minutes)
    class FakeResp:
        status_code = 200

        def json(self):
            return {"routes": [{"duration": 480.0, "distance": 4200.0}]}

    class FakeClientOK:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def get(self, *args, **kwargs):
            return FakeResp()

    monkeypatch.setattr(httpx, "Client", FakeClientOK)
    ok = fetch_travel_time(13.0076, 80.2055, 13.0067, 80.2206, use_osrm=True)
    assert ok["is_estimate"] is False
    assert ok["minutes"] == 8.0
    assert ok["label"] == "8 minutes away"

    # 2. Mock OSRM connection error -> falls back cleanly to straight-line "estimate"
    class FakeClientFail:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def get(self, *args, **kwargs):
            raise httpx.ConnectError("OSRM offline")

    monkeypatch.setattr(httpx, "Client", FakeClientFail)
    fb = fetch_travel_time(13.0076, 80.2055, 13.0850, 80.2101, use_osrm=True)
    assert fb["is_estimate"] is True
    assert "estimate" in fb["label"].lower()
    assert fb["minutes"] >= 2.0


def test_api_case_creation_logs_triage_bed_blood_doctor_routing_and_control_room_fallback(
    store_and_client: tuple[DemoStore, TestClient],
) -> None:
    store, client = store_and_client
    amb_h = login_headers(client, "ambulance@clinova.demo")
    doc_h = login_headers(client, "doctor@clinova.demo")

    # Create high-severity bleeding case near Guindy
    r = client.post(
        "/api/cases",
        headers=amb_h,
        json={
            "patient_name": "Karthik Match Test (Fake)",
            "age": 34,
            "sex": "male",
            "is_pregnant": False,
            "injury_type": "Road Traffic Accident",
            "injury_notes": "Fake accident",
            "needs_blood": True,
            "blood_group": "O+",
            "allergies": "Penicillin",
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
    body = r.json()
    assert body["case"]["assigned_hospital_id"] == GUINDY_ID
    assert body["case"]["status"] == "awaiting_hospital"
    assert "icu free" in body["case"]["match_reason"].lower()
    assert "trauma surgeon" in body["case"]["match_reason"].lower()

    step_names = {e["step_name"] for e in body["events"]}
    for required_step in ("INTAKE", "TRIAGE", "BED", "BLOOD", "DOCTOR", "ROUTING"):
        assert required_step in step_names

    # Doctor cannot trigger match endpoint (403)
    assert client.post(f"/api/cases/{body['case']['id']}/match", headers=doc_h).status_code == 403

    # Now empty ALL ICU beds across all 5 hospitals -> nothing qualifies -> loud control room warning!
    for h in store.state["hospitals"].values():
        h["icu_beds_available"] = 0

    rematch = client.post(f"/api/cases/{body['case']['id']}/match", headers=amb_h)
    assert rematch.status_code == 200
    rm = rematch.json()
    assert rm["match"]["matched"] is False
    assert rm["match"]["control_room_alert"] is True
    assert rm["case"]["status"] == "manual_control_room"
    assert rm["case"]["assigned_hospital_id"] is None
    assert "control room" in rm["case"]["match_reason"].lower()
