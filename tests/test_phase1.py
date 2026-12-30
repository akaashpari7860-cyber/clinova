"""Automated tests for Clinova Phase 1."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.config import PROTOTYPE_BANNER, Settings
from backend.main import create_app
from backend.storage import DemoStore

ROOT = Path(__file__).resolve().parent.parent
GUINDY_ID = "11111111-1111-4111-8111-111111111101"
ADYAR_ID = "11111111-1111-4111-8111-111111111102"
TNAGAR_ID = "11111111-1111-4111-8111-111111111105"
CASE_GUINDY = "33333333-3333-4333-8333-333333333101"
CASE_TNAGAR = "33333333-3333-4333-8333-333333333102"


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
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_health_and_unconfigured_mode() -> None:
    settings = Settings(
        supabase_url="",
        supabase_anon_key="",
        supabase_service_role_key="",
        gemini_api_key="",
        gemini_model="gemini-3.5-flash-lite",
        osrm_base_url="https://router.project-osrm.org",
        app_env="test",
        port=8000,
        demo_mode=False,
    )
    app = create_app(settings=settings)
    c = TestClient(app)
    r = c.get("/api/health")
    assert r.status_code == 200
    assert r.json()["mode"] == "unconfigured"
    assert r.json()["prototype_banner"] == PROTOTYPE_BANNER


def test_every_html_page_serves_and_shows_prototype_banner(client: TestClient) -> None:
    for path in ("/", "/index.html", "/dashboard.html", "/admin.html", "/patient.html"):
        r = client.get(path)
        assert r.status_code == 200, f"Failed to load {path}"
        assert PROTOTYPE_BANNER in r.text, f"Missing banner on {path}"


def test_public_signup_creates_patient_only_and_rejects_role_field(client: TestClient) -> None:
    # Attempting to pass role must be rejected
    bad = client.post(
        "/api/auth/signup",
        json={
            "email": "hacker@example.com",
            "password": "Password123!",
            "full_name": "Bad Actor",
            "role": "super_admin",
        },
    )
    assert bad.status_code == 422

    # Valid signup always creates patient
    ok = client.post(
        "/api/auth/signup",
        json={
            "email": "newpatient@example.com",
            "password": "Password123!",
            "full_name": "New Fake Patient",
        },
    )
    assert ok.status_code == 200
    data = ok.json()
    assert data["user"]["role"] == "patient"
    assert data["user"]["hospital_id"] is None


def test_unauthenticated_requests_blocked(client: TestClient) -> None:
    for ep in ("/api/auth/me", "/api/hospitals", "/api/cases", "/api/admin/users", "/api/patient/me"):
        assert client.get(ep).status_code == 401


def test_five_chennai_hospitals_seeded_with_capacity_fields(client: TestClient) -> None:
    headers = login_headers(client, "ambulance@clinova.demo")
    r = client.get("/api/hospitals", headers=headers)
    assert r.status_code == 200
    hospitals = r.json()
    assert len(hospitals) == 5
    for h in hospitals:
        assert "Chennai" in h["area"]
        for field in (
            "icu_beds_total",
            "icu_beds_available",
            "trauma_beds_total",
            "trauma_beds_available",
            "operating_rooms_total",
            "operating_rooms_available",
            "ventilators_total",
            "ventilators_available",
        ):
            assert field in h
        assert len(h["blood_inventory"]) == 8
        assert len(h["doctors"]) >= 3
        assert len(h["equipment"]) >= 2


def test_doctor_sees_only_own_hospital_cases_and_cannot_edit_capacity(client: TestClient) -> None:
    doc_headers = login_headers(client, "doctor@clinova.demo")
    cases = client.get("/api/cases", headers=doc_headers)
    assert cases.status_code == 200
    case_ids = {c["id"] for c in cases.json()}
    assert CASE_GUINDY in case_ids
    assert CASE_TNAGAR not in case_ids

    # Doctor cannot edit hospital capacity
    patch = client.patch(
        f"/api/hospitals/{GUINDY_ID}/capacity",
        headers=doc_headers,
        json={
            "icu_beds_total": 6,
            "icu_beds_available": 2,
            "trauma_beds_total": 10,
            "trauma_beds_available": 5,
            "operating_rooms_total": 4,
            "operating_rooms_available": 2,
            "ventilators_total": 8,
            "ventilators_available": 4,
        },
    )
    assert patch.status_code == 403


def test_hospital_admin_can_edit_only_own_hospital_and_validates_bounds(client: TestClient) -> None:
    ha_headers = login_headers(client, "hospadmin@clinova.demo")

    # Can edit Guindy (own hospital)
    ok = client.patch(
        f"/api/hospitals/{GUINDY_ID}/capacity",
        headers=ha_headers,
        json={
            "icu_beds_total": 6,
            "icu_beds_available": 2,
            "trauma_beds_total": 10,
            "trauma_beds_available": 4,
            "operating_rooms_total": 4,
            "operating_rooms_available": 1,
            "ventilators_total": 8,
            "ventilators_available": 3,
        },
    )
    assert ok.status_code == 200
    assert ok.json()["icu_beds_available"] == 2

    # Cannot edit Adyar (different hospital)
    forbidden = client.patch(
        f"/api/hospitals/{ADYAR_ID}/capacity",
        headers=ha_headers,
        json={
            "icu_beds_total": 8,
            "icu_beds_available": 1,
            "trauma_beds_total": 12,
            "trauma_beds_available": 1,
            "operating_rooms_total": 5,
            "operating_rooms_available": 1,
            "ventilators_total": 10,
            "ventilators_available": 1,
        },
    )
    assert forbidden.status_code == 403

    # Rejects available > total
    invalid = client.patch(
        f"/api/hospitals/{GUINDY_ID}/capacity",
        headers=ha_headers,
        json={
            "icu_beds_total": 4,
            "icu_beds_available": 5,
            "trauma_beds_total": 10,
            "trauma_beds_available": 4,
            "operating_rooms_total": 4,
            "operating_rooms_available": 1,
            "ventilators_total": 8,
            "ventilators_available": 3,
        },
    )
    assert invalid.status_code == 422

    # Can update blood, doctors, and equipment for own hospital
    b = client.put(
        f"/api/hospitals/{GUINDY_ID}/blood/O-",
        headers=ha_headers,
        json={"units_available": 7},
    )
    assert b.status_code == 200
    assert b.json()["units_available"] == 7

    d = client.post(
        f"/api/hospitals/{GUINDY_ID}/doctors",
        headers=ha_headers,
        json={"full_name": "Dr. Test Surgeon", "specialty": "Trauma Surgeon", "is_available": True},
    )
    assert d.status_code == 201
    doc_id = d.json()["id"]

    t = client.patch(
        f"/api/hospitals/{GUINDY_ID}/doctors/{doc_id}",
        headers=ha_headers,
        json={"is_available": False},
    )
    assert t.status_code == 200
    assert t.json()["is_available"] is False

    eq = client.put(
        f"/api/hospitals/{GUINDY_ID}/equipment",
        headers=ha_headers,
        json={"equipment_name": "Ultrasound", "total_count": 3, "available_count": 2},
    )
    assert eq.status_code == 200
    assert eq.json()["available_count"] == 2


def test_super_admin_manages_hospitals_and_staff(client: TestClient) -> None:
    sa_headers = login_headers(client, "superadmin@clinova.demo")

    # Add hospital
    h = client.post(
        "/api/hospitals",
        headers=sa_headers,
        json={
            "name": "Porur Demo Trauma Hospital",
            "area": "Porur, Chennai",
            "address": "Fake Rd, Porur",
            "phone": "044-0000-1099",
            "lat": 13.0359,
            "lng": 80.1567,
            "icu_beds_total": 5,
            "icu_beds_available": 5,
            "trauma_beds_total": 6,
            "trauma_beds_available": 6,
            "operating_rooms_total": 2,
            "operating_rooms_available": 2,
            "ventilators_total": 5,
            "ventilators_available": 5,
        },
    )
    assert h.status_code == 201
    new_hid = h.json()["id"]

    # Create a doctor at the new hospital
    staff = client.post(
        "/api/admin/users",
        headers=sa_headers,
        json={
            "full_name": "Dr. Porur Demo",
            "email": "porur.doc@clinova.demo",
            "password": "Password123!",
            "role": "doctor",
            "hospital_id": new_hid,
        },
    )
    assert staff.status_code == 201
    assert staff.json()["role"] == "doctor"

    # New doctor can log in
    new_doc_headers = login_headers(client, "porur.doc@clinova.demo", "Password123!")
    me = client.get("/api/auth/me", headers=new_doc_headers)
    assert me.status_code == 200
    assert me.json()["hospital_id"] == new_hid


def test_patient_linking_and_patient_portal_isolation(client: TestClient) -> None:
    pt_headers = login_headers(client, "patient@clinova.demo")
    ha_headers = login_headers(client, "hospadmin@clinova.demo")

    # Patient cannot access staff endpoints
    assert client.get("/api/hospitals", headers=pt_headers).status_code == 403
    assert client.get("/api/admin/users", headers=pt_headers).status_code == 403

    # Initially unlinked
    portal_before = client.get("/api/patient/me", headers=pt_headers)
    assert portal_before.status_code == 200
    assert portal_before.json()["linked"] is False

    # Hospital admin at Guindy cannot link T. Nagar case
    cross_link = client.post(
        "/api/admin/link-patient",
        headers=ha_headers,
        json={"patient_email": "patient@clinova.demo", "case_id": CASE_TNAGAR},
    )
    assert cross_link.status_code == 403

    # Cannot link a doctor login as a patient
    wrong_role = client.post(
        "/api/admin/link-patient",
        headers=ha_headers,
        json={"patient_email": "doctor@clinova.demo", "case_id": CASE_GUINDY},
    )
    assert wrong_role.status_code == 400

    # Valid link of patient login to Guindy case
    linked = client.post(
        "/api/admin/link-patient",
        headers=ha_headers,
        json={"patient_email": "patient@clinova.demo", "case_id": CASE_GUINDY},
    )
    assert linked.status_code == 200

    # Patient now sees ONLY their linked case + hospital + care timeline
    portal_after = client.get("/api/patient/me", headers=pt_headers)
    assert portal_after.status_code == 200
    body = portal_after.json()
    assert body["linked"] is True
    assert body["case"]["id"] == CASE_GUINDY
    assert body["hospital"]["id"] == GUINDY_ID
    step_names = [ev["step_name"] for ev in body["events"]]
    assert "PATIENT_LINK" in step_names
    assert "TRIAGE" in step_names

    # Patient calling /api/cases also sees ONLY their own linked case
    pt_cases = client.get("/api/cases", headers=pt_headers).json()
    assert len(pt_cases) == 1
    assert pt_cases[0]["id"] == CASE_GUINDY


def test_sql_files_have_schema_rls_and_five_chennai_hospitals() -> None:
    schema_sql = (ROOT / "sql" / "01_schema.sql").read_text(encoding="utf-8")
    rls_sql = (ROOT / "sql" / "02_rls.sql").read_text(encoding="utf-8")
    seed_sql = (ROOT / "sql" / "03_seed_chennai.sql").read_text(encoding="utf-8")
    boot_sql = (ROOT / "sql" / "04_bootstrap_super_admin.sql").read_text(encoding="utf-8")

    assert "handle_new_auth_user" in schema_sql
    assert "'patient'" in schema_sql
    for table in (
        "hospitals",
        "profiles",
        "blood_inventory",
        "doctors",
        "equipment",
        "emergency_cases",
        "hospital_requests",
        "case_events",
        "audit_logs",
    ):
        assert f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY;" in rls_sql
    assert seed_sql.count("Chennai") >= 5
    assert "super_admin" in boot_sql
    # Ensure guard_profile_role_change allows SQL Editor bootstrap via session_user (never current_user)
    for sql_text in (rls_sql, boot_sql):
        assert "session_user IN ('postgres', 'supabase_admin')" in sql_text
        assert "auth.uid() IS NULL" in sql_text
        assert "current_user IN" not in sql_text


def test_rls_policies_have_no_cross_table_subquery_recursion() -> None:
    """Ensure no CREATE POLICY body queries another RLS-protected table directly."""
    import re

    for rel in ("sql/02_rls.sql", "sql/05_fix_rls_recursion.sql"):
        sql = (ROOT / rel).read_text(encoding="utf-8")
        policies = re.findall(r"CREATE POLICY\s+\w+\s+ON\s+public\.(\w+)(.*?);", sql, re.S | re.I)
        assert policies, f"No policies parsed from {rel}"
        for table_name, body in policies:
            referenced = re.findall(r"\bFROM\s+public\.(\w+)", body, re.I)
            assert not referenced, (
                f"Policy on public.{table_name} in {rel} directly queries {referenced}; "
                "use a SECURITY DEFINER helper function to prevent RLS recursion."
            )

