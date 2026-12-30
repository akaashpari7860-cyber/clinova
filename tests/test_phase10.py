"""Automated tests for Clinova Phase 10 (Bed Map: free, booked, cleaning)."""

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


def test_beds_page_serves_with_banner_and_theme(env: tuple[DemoStore, TestClient]) -> None:
    _, client = env
    r = client.get("/beds.html")
    assert r.status_code == 200
    assert PROTOTYPE_BANNER in r.text
    assert 'href="styles.css"' in r.text
    assert client.get("/beds.js").status_code == 200


def test_bed_map_lists_statuses_and_syncs_hospital_free_counts(
    env: tuple[DemoStore, TestClient],
) -> None:
    store, client = env
    ha_h = login_headers(client, "hospadmin@clinova.demo")
    doc_h = login_headers(client, "doctor@clinova.demo")

    r = client.get(f"/api/hospitals/{GUINDY_ID}/beds", headers=ha_h)
    assert r.status_code == 200
    data = r.json()
    assert data["counts"]["total"] == 16  # 6 ICU + 10 Trauma
    assert data["counts"]["icu_free"] == 3
    assert data["counts"]["cleaning"] >= 1

    # Flip one cleaning ICU bed -> free (ICU free should rise from 3 -> 4 and sync to hospital!)
    cleaning_icu = next(b for b in data["beds"] if b["bed_type"] == "icu" and b["status"] == "cleaning")
    upd = client.patch(
        f"/api/hospitals/{GUINDY_ID}/beds/{cleaning_icu['id']}",
        headers=ha_h,
        json={"status": "free"},
    )
    assert upd.status_code == 200
    assert upd.json()["counts"]["icu_free"] == 4
    assert store.state["hospitals"][GUINDY_ID]["icu_beds_available"] == 4

    # Doctor at own hospital can also mark a free bed -> booked (4 -> 3)
    upd2 = client.patch(
        f"/api/hospitals/{GUINDY_ID}/beds/{cleaning_icu['id']}",
        headers=doc_h,
        json={"status": "booked"},
    )
    assert upd2.status_code == 200
    assert upd2.json()["counts"]["icu_free"] == 3
    assert store.state["hospitals"][GUINDY_ID]["icu_beds_available"] == 3

    # Invalid bed status rejected
    bad = client.patch(
        f"/api/hospitals/{GUINDY_ID}/beds/{cleaning_icu['id']}",
        headers=ha_h,
        json={"status": "broken"},
    )
    assert bad.status_code == 422


def test_bed_map_role_and_hospital_security(env: tuple[DemoStore, TestClient]) -> None:
    _, client = env
    amb_h = login_headers(client, "ambulance@clinova.demo")
    ha_h = login_headers(client, "hospadmin@clinova.demo")
    doc_h = login_headers(client, "doctor@clinova.demo")
    pt_h = login_headers(client, "patient@clinova.demo")

    # Patient cannot read beds
    assert client.get(f"/api/hospitals/{GUINDY_ID}/beds", headers=pt_h).status_code == 403

    # Ambulance can read beds, cannot edit
    guindy_beds = client.get(f"/api/hospitals/{GUINDY_ID}/beds", headers=amb_h)
    assert guindy_beds.status_code == 200
    bed_id = guindy_beds.json()["beds"][0]["id"]
    assert client.patch(f"/api/hospitals/{GUINDY_ID}/beds/{bed_id}", headers=amb_h, json={"status": "cleaning"}).status_code == 403

    # Guindy hospital admin & doctor cannot edit Adyar's beds (403)
    adyar_bed_id = client.get(f"/api/hospitals/{ADYAR_ID}/beds", headers=amb_h).json()["beds"][0]["id"]
    assert client.patch(f"/api/hospitals/{ADYAR_ID}/beds/{adyar_bed_id}", headers=ha_h, json={"status": "cleaning"}).status_code == 403
    assert client.patch(f"/api/hospitals/{ADYAR_ID}/beds/{adyar_bed_id}", headers=doc_h, json={"status": "cleaning"}).status_code == 403


def test_bed_map_sql_has_rls_and_no_policy_recursion() -> None:
    sql = (ROOT / "sql" / "07_bed_map.sql").read_text(encoding="utf-8")
    assert "ALTER TABLE public.hospital_beds ENABLE ROW LEVEL SECURITY;" in sql
    policies = re.findall(r"CREATE POLICY\s+\w+\s+ON\s+public\.(\w+)(.*?);", sql, re.S | re.I)
    assert len(policies) >= 2
    for table_name, body in policies:
        assert not re.findall(r"\bFROM\s+public\.(\w+)", body, re.I), (
            f"Direct cross-table subquery found in policy on {table_name}"
        )
