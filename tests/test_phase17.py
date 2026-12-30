"""Automated tests for Clinova Phase 17: Render Free Deploy Config, Docs & Demo Script E2E."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.config import PROTOTYPE_BANNER, Settings
from backend.main import create_app
from backend.storage import DemoStore

ROOT = Path(__file__).resolve().parent.parent
GUINDY_ID = "11111111-1111-4111-8111-111111111101"


@pytest.fixture()
def client() -> TestClient:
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
    return TestClient(app)


def login_headers(client: TestClient, email: str, password: str = "DemoPass123!") -> dict[str, str]:
    resp = client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_render_yaml_is_free_tier_and_contains_no_secrets() -> None:
    render_path = ROOT / "render.yaml"
    assert render_path.exists()
    text = render_path.read_text(encoding="utf-8")

    assert "plan: free" in text
    assert "pip install -r requirements.txt" in text
    assert "uvicorn backend.main:app --host 0.0.0.0 --port $PORT" in text
    assert "healthCheckPath: /api/health" in text
    assert "APP_ENV" in text and "production" in text
    assert "GEMINI_MODEL" in text and "gemini-3.5-flash-lite" in text

    # All secrets must use sync: false (never hardcoded!)
    for secret in ("SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_ROLE_KEY", "GEMINI_API_KEY"):
        assert secret in text
    assert text.count("sync: false") >= 4
    assert "eyJ" not in text  # No real JWTs
    assert "AIza" not in text  # No real Google API keys


def test_requirements_txt_pins_all_package_versions() -> None:
    req_path = ROOT / "requirements.txt"
    assert req_path.exists()
    lines = [
        line.strip()
        for line in req_path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert len(lines) >= 5
    for line in lines:
        assert "==" in line, f"Unpinned package in requirements.txt: {line}"


def test_docs_and_readme_cover_demo_how_it_works_limitations_and_render() -> None:
    demo_doc = (ROOT / "docs" / "DEMO_SCRIPT.md").read_text(encoding="utf-8")
    how_doc = (ROOT / "docs" / "HOW_IT_WORKS.md").read_text(encoding="utf-8")
    lim_doc = (ROOT / "docs" / "LIMITATIONS_AND_REAL_USE.md").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")

    for doc in (demo_doc, how_doc, lim_doc, readme):
        assert PROTOTYPE_BANNER in doc

    # Demo script covers the exact 5-step story
    assert "Simulate hospital full" in demo_doc
    assert "Accept & Reserve" in demo_doc
    assert "NEWS2" in demo_doc

    # How it works covers deterministic rules and RLS
    assert "Row Level Security" in how_doc
    assert "NEWS2" in how_doc
    assert "Shadow Mode" in how_doc

    # Limitations doc is honest about fake data, free hosting, and real medical requirements
    assert "NOT be used for real patients" in lim_doc
    assert "OSRM" in lim_doc
    assert "DPDP" in lim_doc

    # README covers all SQL files and Render free deploy
    for sql_name in (
        "01_schema.sql",
        "02_rls.sql",
        "03_seed_chennai.sql",
        "04_bootstrap_super_admin.sql",
        "06_atomic_booking.sql",
        "07_bed_map.sql",
        "08_patient_history.sql",
        "09_nurse_notes.sql",
        "10_discharge_summaries.sql",
        "11_medicine_stock.sql",
    ):
        assert sql_name in readme, f"README missing {sql_name}"
    assert "render.yaml" in readme
    assert "https://render.com" in readme


def test_end_to_end_demo_script_story(client: TestClient) -> None:
    """Runs the exact 5-step live presentation story end to end."""
    amb_h = login_headers(client, "ambulance@clinova.demo")
    ha_h = login_headers(client, "hospadmin@clinova.demo")  # Guindy Hospital Admin
    sa_h = login_headers(client, "superadmin@clinova.demo")

    # Step 1: Accident patient arrives near Guindy -> High severity -> Guindy picked
    created = client.post(
        "/api/cases",
        headers=amb_h,
        json={
            "patient_name": "Karthik Demo (Fake)",
            "age": 34,
            "sex": "male",
            "is_pregnant": False,
            "injury_type": "Road Traffic Accident",
            "injury_notes": "Demo script road accident patient.",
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
            "consciousness": "pain",
            "temperature_c": 36.8,
        },
    )
    assert created.status_code == 201, created.text
    payload = created.json()
    case_id = payload["case"]["id"]
    assert payload["case"]["final_severity"] == "high"
    assert payload["case"]["assigned_hospital_id"] == GUINDY_ID

    # Step 2 & 3: Guindy becomes full -> app automatically switches to another Chennai hospital
    sim = client.post(f"/api/hospitals/{GUINDY_ID}/simulate-full", headers=ha_h)
    assert sim.status_code == 200, sim.text
    assert sim.json()["rerouted_count"] >= 1

    detail = client.get(f"/api/cases/{case_id}", headers=sa_h).json()
    new_hospital_id = detail["case"]["assigned_hospital_id"]
    assert new_hospital_id is not None and new_hospital_id != GUINDY_ID

    pending_reqs = [r for r in detail["requests"] if r["status"] == "pending"]
    assert len(pending_reqs) == 1
    new_req_id = pending_reqs[0]["id"]
    assert pending_reqs[0]["hospital_id"] == new_hospital_id

    # Step 4: Doctor / Super Admin approves at the new hospital -> atomic booking succeeds
    acc = client.post(
        f"/api/requests/{new_req_id}/accept",
        headers=sa_h,
        json={"note": "ER bay ready for re-routed patient"},
    )
    assert acc.status_code == 200, acc.text
    assert acc.json()["bed_type_reserved"] == "icu"
    assert acc.json()["blood_units_reserved"] == 1

    # Step 5: Safe AI Handover Draft works cleanly (fallback template without key) + allergy warning
    draft = client.post(f"/api/cases/{case_id}/handover-draft", headers=sa_h)
    assert draft.status_code == 200
    assert draft.json()["allergy_info"]["has_allergy"] is True
    assert "Penicillin" in draft.json()["allergy_info"]["allergy_warning"]

    # Step 6: Discharge Summary closes case and frees bed
    dis = client.post(
        f"/api/cases/{case_id}/discharge-summary",
        headers=sa_h,
        json={
            "outcome": "Stable — Discharged Home",
            "summary_text": "Patient stabilized and cleared for discharge in demo script.",
            "follow_up_instructions": "Follow up at outpatient clinic in 7 days.",
        },
    )
    assert dis.status_code == 201, dis.text
    assert dis.json()["case"]["status"] == "discharged"
