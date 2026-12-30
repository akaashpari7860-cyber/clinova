"""Automated tests for Clinova Phase 4 (Deterministic NEWS2 Severity Score)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app
from backend.news2 import (
    calculate_news2,
    score_consciousness,
    score_heart_rate,
    score_on_oxygen,
    score_respiratory_rate,
    score_spo2,
    score_systolic_bp,
    score_temperature_c,
)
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


def base_case(**overrides) -> dict:
    payload = {
        "patient_name": "NEWS2 Test Patient (Fake)",
        "age": 30,
        "sex": "female",
        "is_pregnant": False,
        "injury_type": "Road Traffic Accident",
        "injury_notes": "Fake NEWS2 test case",
        "needs_blood": False,
        "blood_group": "O+",
        "allergies": "None",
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
    }
    payload.update(overrides)
    return payload


# ---------------- Exact Boundary Unit Tests ----------------

@pytest.mark.parametrize("val,expected", [(7, 3), (8, 3), (9, 1), (11, 1), (12, 0), (20, 0), (21, 2), (24, 2), (25, 3), (30, 3)])
def test_respiratory_rate_boundaries(val: int, expected: int) -> None:
    assert score_respiratory_rate(val) == expected


@pytest.mark.parametrize("val,expected", [(90, 3), (91, 3), (92, 2), (93, 2), (94, 1), (95, 1), (96, 0), (100, 0)])
def test_spo2_boundaries(val: int, expected: int) -> None:
    assert score_spo2(val) == expected


def test_oxygen_scoring() -> None:
    assert score_on_oxygen(True) == 2
    assert score_on_oxygen(False) == 0


@pytest.mark.parametrize("val,expected", [(85, 3), (90, 3), (91, 2), (100, 2), (101, 1), (110, 1), (111, 0), (219, 0), (220, 3), (240, 3)])
def test_systolic_bp_boundaries(val: int, expected: int) -> None:
    assert score_systolic_bp(val) == expected


@pytest.mark.parametrize("val,expected", [(39, 3), (40, 3), (41, 1), (50, 1), (51, 0), (90, 0), (91, 1), (110, 1), (111, 2), (130, 2), (131, 3), (160, 3)])
def test_heart_rate_boundaries(val: int, expected: int) -> None:
    assert score_heart_rate(val) == expected


@pytest.mark.parametrize(
    "level,expected",
    [("alert", 0), ("confusion", 3), ("voice", 3), ("pain", 3), ("unresponsive", 3)],
)
def test_consciousness_scoring(level: str, expected: int) -> None:
    assert score_consciousness(level) == expected


@pytest.mark.parametrize(
    "val,expected",
    [(34.9, 3), (35.0, 3), (35.1, 1), (36.0, 1), (36.1, 0), (38.0, 0), (38.1, 1), (39.0, 1), (39.1, 2), (40.5, 2)],
)
def test_temperature_boundaries(val: float, expected: int) -> None:
    assert score_temperature_c(val) == expected


# ---------------- Clinical Rules Tests ----------------

def test_total_thresholds_low_medium_high() -> None:
    # Score 0 -> Low
    low0 = calculate_news2(
        age=25, respiratory_rate=16, spo2=98, on_oxygen=False,
        systolic_bp=120, heart_rate=72, consciousness="alert", temperature_c=37.0,
    )
    assert low0["news2_score"] == 0
    assert low0["calculated_severity"] == "low"

    # Score 4 (no single 3) -> Low: RR 21 (+2) + O2 (+2) = 4
    low4 = calculate_news2(
        age=25, respiratory_rate=21, spo2=98, on_oxygen=True,
        systolic_bp=120, heart_rate=72, consciousness="alert", temperature_c=37.0,
    )
    assert low4["news2_score"] == 4
    assert low4["calculated_severity"] == "low"

    # Score 5 -> Medium: RR 21 (+2) + O2 (+2) + Temp 38.5 (+1) = 5
    med5 = calculate_news2(
        age=25, respiratory_rate=21, spo2=98, on_oxygen=True,
        systolic_bp=120, heart_rate=72, consciousness="alert", temperature_c=38.5,
    )
    assert med5["news2_score"] == 5
    assert med5["calculated_severity"] == "medium"

    # Score 6 -> Medium: RR 21 (+2) + SpO2 92 (+2) + O2 (+2) = 6
    med6 = calculate_news2(
        age=25, respiratory_rate=21, spo2=92, on_oxygen=True,
        systolic_bp=120, heart_rate=72, consciousness="alert", temperature_c=37.0,
    )
    assert med6["news2_score"] == 6
    assert med6["calculated_severity"] == "medium"

    # Score 7 -> High: RR 21 (+2) + SpO2 92 (+2) + O2 (+2) + HR 95 (+1) = 7
    high7 = calculate_news2(
        age=25, respiratory_rate=21, spo2=92, on_oxygen=True,
        systolic_bp=120, heart_rate=95, consciousness="alert", temperature_c=37.0,
    )
    assert high7["news2_score"] == 7
    assert high7["calculated_severity"] == "high"


def test_single_three_forces_at_least_medium() -> None:
    # Total is only 3 (single red score: new confusion = 3), must be Medium, not Low
    res = calculate_news2(
        age=40, respiratory_rate=16, spo2=98, on_oxygen=False,
        systolic_bp=120, heart_rate=75, consciousness="confusion", temperature_c=37.0,
    )
    assert res["news2_score"] == 3
    assert res["has_single_three"] is True
    assert res["calculated_severity"] == "medium"


def test_age_under_16_or_pregnant_needs_manual_assessment_and_high() -> None:
    child = calculate_news2(
        age=15, respiratory_rate=16, spo2=98, on_oxygen=False,
        systolic_bp=120, heart_rate=75, consciousness="alert", temperature_c=37.0,
    )
    assert child["manual_assessment_required"] is True
    assert child["calculated_severity"] == "high"
    assert child["news2_score"] is None
    assert "manual assessment" in child["summary"].lower()

    pregnant = calculate_news2(
        age=28, is_pregnant=True, respiratory_rate=16, spo2=98, on_oxygen=False,
        systolic_bp=120, heart_rate=75, consciousness="alert", temperature_c=37.0,
    )
    assert pregnant["manual_assessment_required"] is True
    assert pregnant["calculated_severity"] == "high"
    assert pregnant["news2_score"] is None
    assert "manual assessment" in pregnant["summary"].lower()

    # Age 16 exactly and not pregnant IS eligible
    age16 = calculate_news2(
        age=16, is_pregnant=False, respiratory_rate=16, spo2=98, on_oxygen=False,
        systolic_bp=120, heart_rate=75, consciousness="alert", temperature_c=37.0,
    )
    assert age16["eligible"] is True
    assert age16["calculated_severity"] == "low"


def test_missing_vitals_never_allows_low() -> None:
    # All recorded vitals are normal (score 0), but temperature is missing -> must be Medium
    partial = calculate_news2(
        age=30, respiratory_rate=16, spo2=98, on_oxygen=False,
        systolic_bp=120, heart_rate=75, consciousness="alert", temperature_c=None,
    )
    assert partial["news2_score"] == 0
    assert partial["calculated_severity"] == "medium"
    assert "temperature_c" in partial["missing_vitals"]

    # All vitals missing -> Medium + manual assessment, never Low
    empty = calculate_news2(age=30)
    assert empty["calculated_severity"] == "medium"
    assert empty["manual_assessment_required"] is True


# ---------------- API & Role Security Tests ----------------

def test_api_case_creation_calculates_news2_and_logs_triage_event(client: TestClient) -> None:
    amb_h = login_headers(client, "ambulance@clinova.demo")

    # High severity case: RR 26 (+3) + SpO2 90 (+3) + O2 (+2) = 8 -> High
    r = client.post(
        "/api/cases",
        headers=amb_h,
        json=base_case(respiratory_rate=26, spo2=90, on_oxygen=True),
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["case"]["news2_score"] == 8
    assert body["case"]["calculated_severity"] == "high"
    assert body["case"]["final_severity"] == "high"
    steps = [e["step_name"] for e in body["events"]]
    assert "INTAKE" in steps
    assert "TRIAGE" in steps


def test_staff_can_raise_severity_never_lower_it_and_patient_blocked(client: TestClient) -> None:
    amb_h = login_headers(client, "ambulance@clinova.demo")
    pt_h = login_headers(client, "patient@clinova.demo")

    # Create a LOW severity case (score 0, all vitals normal)
    r = client.post("/api/cases", headers=amb_h, json=base_case())
    assert r.status_code == 201
    cid = r.json()["case"]["id"]
    assert r.json()["case"]["final_severity"] == "low"

    # Patient CANNOT raise severity
    assert (
        client.patch(
            f"/api/cases/{cid}/severity",
            headers=pt_h,
            json={"new_severity": "high", "reason": "Patient cannot override"},
        ).status_code
        == 403
    )

    # Setting same level (low -> low) rejected
    same = client.patch(
        f"/api/cases/{cid}/severity",
        headers=amb_h,
        json={"new_severity": "low", "reason": "No change"},
    )
    assert same.status_code == 400

    # Raising low -> medium works and logs TRIAGE_OVERRIDE
    up1 = client.patch(
        f"/api/cases/{cid}/severity",
        headers=amb_h,
        json={"new_severity": "medium", "reason": "Worsening chest discomfort"},
    )
    assert up1.status_code == 200
    assert up1.json()["case"]["final_severity"] == "medium"
    assert any(e["step_name"] == "TRIAGE_OVERRIDE" for e in up1.json()["events"])

    # Lowering medium -> low MUST be rejected
    down1 = client.patch(
        f"/api/cases/{cid}/severity",
        headers=amb_h,
        json={"new_severity": "low", "reason": "Trying to lower"},
    )
    assert down1.status_code == 400
    assert "never lower" in down1.json()["detail"].lower()

    # Raising medium -> high works
    up2 = client.patch(
        f"/api/cases/{cid}/severity",
        headers=amb_h,
        json={"new_severity": "high", "reason": "Sudden collapse in ambulance"},
    )
    assert up2.status_code == 200
    assert up2.json()["case"]["final_severity"] == "high"

    # Lowering high -> medium MUST be rejected
    down2 = client.patch(
        f"/api/cases/{cid}/severity",
        headers=amb_h,
        json={"new_severity": "medium", "reason": "Trying to lower from high"},
    )
    assert down2.status_code == 400
