"""Automated tests for Clinova Phase 13 (Nurse Handover Notes)."""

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


def test_notes_page_serves_with_banner_and_theme(client: TestClient) -> None:
    r = client.get("/notes.html")
    assert r.status_code == 200
    assert PROTOTYPE_BANNER in r.text
    assert 'href="styles.css"' in r.text
    assert client.get("/notes.js").status_code == 200


def test_staff_can_view_and_add_nurse_handover_notes(client: TestClient) -> None:
    doc_h = login_headers(client, "doctor@clinova.demo")
    amb_h = login_headers(client, "ambulance@clinova.demo")

    # Seeded note loads cleanly
    r = client.get(f"/api/cases/{CASE_GUINDY}/nurse-notes", headers=doc_h)
    assert r.status_code == 200
    assert len(r.json()["notes"]) >= 1

    # Add a new Evening shift note
    add = client.post(
        f"/api/cases/{CASE_GUINDY}/nurse-notes",
        headers=doc_h,
        json={
            "shift": "Evening",
            "summary": "Patient resting comfortably after orthopedic splint.",
            "watch_items": "Check toes circulation every 30 minutes.",
        },
    )
    assert add.status_code == 201, add.text
    assert any(n["shift"] == "Evening" and "splint" in n["summary"] for n in add.json()["notes"])

    # Logged to event timeline
    detail = client.get(f"/api/cases/{CASE_GUINDY}", headers=amb_h).json()
    assert any(e["step_name"] == "NURSE_HANDOVER" for e in detail["events"])

    # Invalid shift or empty summary rejected
    assert (
        client.post(
            f"/api/cases/{CASE_GUINDY}/nurse-notes",
            headers=doc_h,
            json={"shift": "Midnight", "summary": "Invalid shift name"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/cases/{CASE_GUINDY}/nurse-notes",
            headers=doc_h,
            json={"shift": "Night", "summary": "ok"},
        ).status_code
        == 422
    )


def test_nurse_notes_role_and_hospital_isolation(client: TestClient) -> None:
    doc_h = login_headers(client, "doctor@clinova.demo")
    pt_h = login_headers(client, "patient@clinova.demo")

    # Patient blocked (403)
    assert client.get(f"/api/cases/{CASE_GUINDY}/nurse-notes", headers=pt_h).status_code == 403
    assert (
        client.post(
            f"/api/cases/{CASE_GUINDY}/nurse-notes",
            headers=pt_h,
            json={"shift": "Transfer", "summary": "Patient cannot write"},
        ).status_code
        == 403
    )

    # Guindy doctor blocked from T. Nagar's notes (404)
    assert client.get(f"/api/cases/{CASE_TNAGAR}/nurse-notes", headers=doc_h).status_code == 404
    assert (
        client.post(
            f"/api/cases/{CASE_TNAGAR}/nurse-notes",
            headers=doc_h,
            json={"shift": "Night", "summary": "Cross hospital blocked"},
        ).status_code
        == 404
    )


def test_nurse_notes_sql_has_rls_and_no_policy_recursion() -> None:
    sql = (ROOT / "sql" / "09_nurse_notes.sql").read_text(encoding="utf-8")
    assert "ALTER TABLE public.nurse_handover_notes ENABLE ROW LEVEL SECURITY;" in sql
    policies = re.findall(r"CREATE POLICY\s+\w+\s+ON\s+public\.(\w+)(.*?);", sql, re.S | re.I)
    assert len(policies) >= 2
    for table_name, body in policies:
        assert not re.findall(r"\bFROM\s+public\.(\w+)", body, re.I), (
            f"Direct cross-table subquery found in policy on {table_name}"
        )
