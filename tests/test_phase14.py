"""Automated tests for Clinova Phase 14 (Discharge Summary that frees the bed)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.config import PROTOTYPE_BANNER, Settings
from backend.main import create_app
from backend.storage import DemoStore

ROOT = Path(__file__).resolve().parent.parent
GUINDY_ID = "11111111-1111-4111-8111-111111111101"
CASE_TNAGAR = "33333333-3333-4333-8333-333333333102"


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


def test_discharge_page_serves_with_banner_and_theme(env: tuple[DemoStore, TestClient]) -> None:
    _, client = env
    r = client.get("/discharge.html")
    assert r.status_code == 200
    assert PROTOTYPE_BANNER in r.text
    assert 'href="styles.css"' in r.text
    assert client.get("/discharge.js").status_code == 200


def test_discharge_summary_closes_case_frees_bed_and_shows_in_patient_portal(
    env: tuple[DemoStore, TestClient],
) -> None:
    store, client = env
    amb_h = login_headers(client, "ambulance@clinova.demo")
    doc_h = login_headers(client, "doctor@clinova.demo")
    ha_h = login_headers(client, "hospadmin@clinova.demo")
    pt_h = login_headers(client, "patient@clinova.demo")

    icu_before = store.state["hospitals"][GUINDY_ID]["icu_beds_available"]

    # 1. Ambulance creates high-severity case near Guindy
    cr = client.post(
        "/api/cases",
        headers=amb_h,
        json={
            "patient_name": "Discharge Flow Patient (Fake)",
            "age": 36,
            "sex": "male",
            "injury_type": "Road Traffic Accident",
            "needs_blood": True,
            "blood_group": "O+",
            "allergies": "None",
            "pickup_address": "Guindy, Chennai",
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
    ).json()
    cid = cr["case"]["id"]
    rid = cr["requests"][0]["id"]

    # Link patient account so we can verify discharge summary shows on My Care
    assert (
        client.post(
            "/api/admin/link-patient",
            headers=ha_h,
            json={"patient_email": "patient@clinova.demo", "case_id": cid},
        ).status_code
        == 200
    )

    # 2. Doctor accepts -> ICU drops by 1 and 1 Bed Map tile becomes booked for cid
    acc = client.post(f"/api/requests/{rid}/accept", headers=doc_h, json={})
    assert acc.status_code == 200
    assert store.state["hospitals"][GUINDY_ID]["icu_beds_available"] == icu_before - 1
    booked_tiles = [b for b in store.state["beds"] if b.get("case_id") == cid]
    assert len(booked_tiles) == 1 and booked_tiles[0]["status"] == "booked"

    # 3. Doctor writes Discharge Summary -> automatically frees bed, blood, doctor, and Bed Map tile!
    ds = client.post(
        f"/api/cases/{cid}/discharge-summary",
        headers=doc_h,
        json={
            "outcome": "Stable — Discharged Home",
            "summary_text": "Stabilized in trauma ICU, bleeding controlled, vitals normal for 24h.",
            "follow_up_instructions": "Return to orthopedic OPD in 7 days.",
        },
    )
    assert ds.status_code == 201, ds.text
    body = ds.json()
    assert body["ok"] is True
    assert body["case"]["status"] == "discharged"
    assert body["summary"]["bed_freed"] is True
    assert body["release"]["released_reservations"] == 1

    # Verify bed count AND Bed Map tile are freed!
    assert store.state["hospitals"][GUINDY_ID]["icu_beds_available"] == icu_before
    assert booked_tiles[0]["status"] == "free"
    assert booked_tiles[0]["case_id"] is None

    # Discharged case no longer appears in active Emergency Queue
    q = client.get("/api/queue", headers=doc_h).json()
    assert all(row["id"] != cid for row in q["queue"])

    # Linked patient sees their Discharge Summary on /api/patient/me
    portal = client.get("/api/patient/me", headers=pt_h).json()
    assert portal["discharge_summary"] is not None
    assert "Stabilized in trauma ICU" in portal["discharge_summary"]["summary_text"]


def test_discharge_summary_role_security_and_validation(env: tuple[DemoStore, TestClient]) -> None:
    _, client = env
    amb_h = login_headers(client, "ambulance@clinova.demo")
    doc_h = login_headers(client, "doctor@clinova.demo")
    pt_h = login_headers(client, "patient@clinova.demo")

    valid_body = {
        "outcome": "Stable — Discharged Home",
        "summary_text": "Patient recovered well and discharged safely.",
        "follow_up_instructions": "Rest at home.",
    }
    # Ambulance and Patient cannot write discharge summaries
    assert client.post(f"/api/cases/{CASE_TNAGAR}/discharge-summary", headers=amb_h, json=valid_body).status_code == 403
    assert client.post(f"/api/cases/{CASE_TNAGAR}/discharge-summary", headers=pt_h, json=valid_body).status_code == 403

    # Guindy doctor cannot access T. Nagar's case
    assert client.post(f"/api/cases/{CASE_TNAGAR}/discharge-summary", headers=doc_h, json=valid_body).status_code == 404

    # Validation rejects short summary
    assert (
        client.post(
            "/api/cases/33333333-3333-4333-8333-333333333101/discharge-summary",
            headers=doc_h,
            json={"outcome": "Stable — Discharged Home", "summary_text": "ok"},
        ).status_code
        == 422
    )


def test_discharge_summary_sql_has_rls_and_no_policy_recursion() -> None:
    sql = (ROOT / "sql" / "10_discharge_summaries.sql").read_text(encoding="utf-8")
    assert "ALTER TABLE public.discharge_summaries ENABLE ROW LEVEL SECURITY;" in sql
    policies = re.findall(r"CREATE POLICY\s+\w+\s+ON\s+public\.(\w+)(.*?);", sql, re.S | re.I)
    assert len(policies) >= 3
    for table_name, body in policies:
        assert not re.findall(r"\bFROM\s+public\.(\w+)", body, re.I), (
            f"Direct cross-table subquery found in policy on {table_name}"
        )
