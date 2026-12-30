"""Automated tests for Clinova Phase 11 (Patient History: visits, allergies, medicines)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.config import PROTOTYPE_BANNER, Settings
from backend.main import create_app
from backend.storage import DemoStore

ROOT = Path(__file__).resolve().parent.parent
CASE_GUINDY = "33333333-3333-4333-8333-333333333101"
CASE_TNAGAR = "33333333-3333-4333-8333-333333333102"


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


def test_history_page_serves_with_banner_and_theme(client: TestClient) -> None:
    r = client.get("/history.html")
    assert r.status_code == 200
    assert PROTOTYPE_BANNER in r.text
    assert 'href="styles.css"' in r.text
    assert client.get("/history.js").status_code == 200


def test_doctor_can_view_and_add_visits_allergies_medicines_for_own_hospital(
    client: TestClient,
) -> None:
    doc_h = login_headers(client, "doctor@clinova.demo")

    # Seeded entries load cleanly
    r = client.get(f"/api/cases/{CASE_GUINDY}/history", headers=doc_h)
    assert r.status_code == 200
    body = r.json()
    assert len(body["visits"]) >= 1
    assert len(body["allergies"]) >= 1
    assert len(body["medicines"]) >= 1

    # Add a new allergy, visit, and medicine
    for etype, title in (
        ("allergy", "Latex Allergy (Fake)"),
        ("visit", "Follow-up X-Ray Check (Fake)"),
        ("medicine", "Calcium Tablet — Reported (Fake)"),
    ):
        add = client.post(
            f"/api/cases/{CASE_GUINDY}/history",
            headers=doc_h,
            json={"entry_type": etype, "title": title, "recorded_at": "2026-12-30", "details": "Demo note"},
        )
        assert add.status_code == 201, add.text

    after = client.get(f"/api/cases/{CASE_GUINDY}/history", headers=doc_h).json()
    assert any(x["title"] == "Latex Allergy (Fake)" for x in after["allergies"])
    assert any(x["title"] == "Follow-up X-Ray Check (Fake)" for x in after["visits"])
    assert any(x["title"] == "Calcium Tablet — Reported (Fake)" for x in after["medicines"])

    # Invalid entry_type rejected
    bad = client.post(
        f"/api/cases/{CASE_GUINDY}/history",
        headers=doc_h,
        json={"entry_type": "diagnosis", "title": "Not allowed"},
    )
    assert bad.status_code == 422

    # Guindy doctor CANNOT view or add to T. Nagar's patient history
    assert client.get(f"/api/cases/{CASE_TNAGAR}/history", headers=doc_h).status_code == 404
    assert (
        client.post(
            f"/api/cases/{CASE_TNAGAR}/history",
            headers=doc_h,
            json={"entry_type": "visit", "title": "Cross-hospital blocked"},
        ).status_code
        == 404
    )


def test_patient_sees_only_own_linked_history_read_only(client: TestClient) -> None:
    pt_h = login_headers(client, "patient@clinova.demo")
    ha_h = login_headers(client, "hospadmin@clinova.demo")

    # Unlinked patient cannot read any case history
    assert client.get(f"/api/cases/{CASE_GUINDY}/history", headers=pt_h).status_code == 404

    # Link patient login to Guindy case
    link = client.post(
        "/api/admin/link-patient",
        headers=ha_h,
        json={"patient_email": "patient@clinova.demo", "case_id": CASE_GUINDY},
    )
    assert link.status_code == 200

    # Patient CAN read own linked history, CANNOT read other patient's history, CANNOT write (403)
    own = client.get(f"/api/cases/{CASE_GUINDY}/history", headers=pt_h)
    assert own.status_code == 200
    assert len(own.json()["visits"]) >= 1
    assert client.get(f"/api/cases/{CASE_TNAGAR}/history", headers=pt_h).status_code == 404
    assert (
        client.post(
            f"/api/cases/{CASE_GUINDY}/history",
            headers=pt_h,
            json={"entry_type": "visit", "title": "Patient cannot write"},
        ).status_code
        == 403
    )


def test_patient_history_sql_has_rls_and_no_policy_recursion() -> None:
    sql = (ROOT / "sql" / "08_patient_history.sql").read_text(encoding="utf-8")
    assert "ALTER TABLE public.patient_history_entries ENABLE ROW LEVEL SECURITY;" in sql
    policies = re.findall(r"CREATE POLICY\s+\w+\s+ON\s+public\.(\w+)(.*?);", sql, re.S | re.I)
    assert len(policies) >= 3
    for table_name, body in policies:
        assert not re.findall(r"\bFROM\s+public\.(\w+)", body, re.I), (
            f"Direct cross-table subquery found in policy on {table_name}"
        )
