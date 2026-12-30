"""Automated tests for Clinova Phase 16: Safety, Audit Log, Rate Limits & Full Regression."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.config import PROTOTYPE_BANNER, Settings
from backend.main import create_app
from backend.matching import get_compatible_blood_groups
from backend.news2 import calculate_news2
from backend.storage import DemoStore

ROOT = Path(__file__).resolve().parent.parent
GUINDY_ID = "11111111-1111-4111-8111-111111111101"
ADYAR_ID = "11111111-1111-4111-8111-111111111102"
CASE_GUINDY = "33333333-3333-4333-8333-333333333101"


def _make_settings() -> Settings:
    return Settings(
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


@pytest.fixture()
def client() -> TestClient:
    app = create_app(settings=_make_settings(), store_override=DemoStore())
    return TestClient(app)


def login_headers(client: TestClient, email: str, password: str = "DemoPass123!") -> dict[str, str]:
    resp = client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_audit_logs_record_views_and_changes_with_role_isolation(client: TestClient) -> None:
    amb_h = login_headers(client, "ambulance@clinova.demo")
    doc_h = login_headers(client, "doctor@clinova.demo")
    ha_h = login_headers(client, "hospadmin@clinova.demo")
    sa_h = login_headers(client, "superadmin@clinova.demo")
    pat_h = login_headers(client, "patient@clinova.demo")

    # 1. Ambulance creates a case (change) and views it (view)
    created = client.post(
        "/api/cases",
        headers=amb_h,
        json={
            "patient_name": "Audit Test Patient (Fake)",
            "age": 38,
            "sex": "male",
            "injury_type": "Road Traffic Accident",
            "needs_blood": False,
            "blood_group": "O+",
            "pickup_address": "Guindy, Chennai",
            "pickup_lat": 13.0067,
            "pickup_lng": 80.2206,
            "respiratory_rate": 16,
            "spo2": 98,
            "on_oxygen": False,
            "systolic_bp": 120,
            "heart_rate": 78,
            "consciousness": "alert",
            "temperature_c": 36.8,
        },
    )
    assert created.status_code == 201, created.text
    cid = created.json()["case"]["id"]
    assert client.get(f"/api/cases/{cid}", headers=amb_h).status_code == 200

    # 2. Hospital Admin updates blood stock (change)
    assert (
        client.put(
            f"/api/hospitals/{GUINDY_ID}/blood/O+",
            headers=ha_h,
            json={"units_available": 12},
        ).status_code
        == 200
    )

    # 3. Patient views own portal (view)
    assert client.get("/api/patient/me", headers=pat_h).status_code == 200

    # 4. Super Admin sees ALL audit logs (both views and changes)
    all_logs = client.get("/api/audit-logs", headers=sa_h)
    assert all_logs.status_code == 200
    actions = [row["action"] for row in all_logs.json()]
    assert "create_case" in actions
    assert "view_case" in actions
    assert "update_blood_stock" in actions
    assert "view_patient_portal" in actions

    # Filters work cleanly
    views_only = client.get("/api/audit-logs?filter_type=view", headers=sa_h).json()
    assert views_only and all(r["action"].startswith("view_") for r in views_only)
    changes_only = client.get("/api/audit-logs?filter_type=change", headers=sa_h).json()
    assert changes_only and all(not r["action"].startswith("view_") for r in changes_only)

    # 5. Hospital Admin sees ONLY their own actions (matches RLS audit_select)
    ha_logs = client.get("/api/audit-logs", headers=ha_h)
    assert ha_logs.status_code == 200
    ha_actions = [row["action"] for row in ha_logs.json()]
    assert "update_blood_stock" in ha_actions
    assert "create_case" not in ha_actions
    assert "view_patient_portal" not in ha_actions

    # 6. Ambulance, Doctor, and Patient are blocked with 403
    for h in (amb_h, doc_h, pat_h):
        assert client.get("/api/audit-logs", headers=h).status_code == 403


def test_rate_limiting_blocks_excess_auth_and_api_requests() -> None:
    app = create_app(
        settings=_make_settings(),
        store_override=DemoStore(),
        enable_rate_limit=True,
        rate_limit_auth=3,
        rate_limit_general=4,
    )
    c = TestClient(app)

    # Auth bucket allows 3 attempts, 4th returns 429 + Retry-After
    for _ in range(3):
        r = c.post("/api/auth/login", json={"email": "superadmin@clinova.demo", "password": "DemoPass123!"})
        assert r.status_code == 200
    blocked_auth = c.post(
        "/api/auth/login", json={"email": "superadmin@clinova.demo", "password": "DemoPass123!"}
    )
    assert blocked_auth.status_code == 429
    assert "Retry-After" in blocked_auth.headers
    assert "108" in blocked_auth.json()["detail"]

    # General API bucket allows 4 calls, 5th returns 429
    token = r.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    for _ in range(4):
        assert c.get("/api/hospitals", headers=headers).status_code == 200
    blocked_api = c.get("/api/hospitals", headers=headers)
    assert blocked_api.status_code == 429
    assert "Retry-After" in blocked_api.headers

    # Health and Manual Fallback stay reachable even when rate-limited
    assert c.get("/api/health").status_code == 200
    assert c.get("/api/safety/fallback").status_code == 200


def test_friendly_validation_error_manual_fallback_and_every_html_page(client: TestClient) -> None:
    # Public manual fallback guide
    fb = client.get("/api/safety/fallback")
    assert fb.status_code == 200
    data = fb.json()
    assert PROTOTYPE_BANNER == data["prototype_warning"]
    assert "108" in data["emergency_control_room"]
    assert len(data["steps"]) >= 4
    assert len(data["demo_chennai_er_desks"]) == 5

    # Friendly 422 message string on invalid input
    amb_h = login_headers(client, "ambulance@clinova.demo")
    bad = client.post("/api/cases", headers=amb_h, json={"patient_name": "A", "age": 999})
    assert bad.status_code == 422
    assert isinstance(bad.json()["detail"], str)
    assert len(bad.json()["detail"]) > 5

    # Every HTML page in frontend/ serves 200 and includes the prototype banner
    html_files = sorted((ROOT / "frontend").glob("*.html"))
    assert len(html_files) >= 12
    for html_file in html_files:
        res = client.get(f"/{html_file.name}")
        assert res.status_code == 200, f"Failed serving {html_file.name}"
        assert PROTOTYPE_BANNER in res.text, f"Missing banner on {html_file.name}"

    # Verify Audit Log UI on admin.html and Last Updated + Manual Fallback on dashboard.html
    admin_html = client.get("/admin.html").text
    assert "auditSection" in admin_html
    dash_html = client.get("/dashboard.html").text
    assert "dashLastUpdated" in dash_html
    assert "manualFallbackSection" in dash_html


def test_safety_regression_news2_boundaries_and_special_rules() -> None:
    # Low (0)
    low = calculate_news2(
        age=30, is_pregnant=False, respiratory_rate=16, spo2=98, on_oxygen=False,
        systolic_bp=120, heart_rate=72, consciousness="alert", temperature_c=37.0,
    )
    assert low["news2_score"] == 0 and low["calculated_severity"] == "low"

    # Single-3 forces at least Medium (score = 3 total, still Medium!)
    single3 = calculate_news2(
        age=30, is_pregnant=False, respiratory_rate=16, spo2=98, on_oxygen=False,
        systolic_bp=120, heart_rate=72, consciousness="confusion", temperature_c=37.0,
    )
    assert single3["news2_score"] == 3 and single3["calculated_severity"] == "medium"

    # Total 7+ -> High
    high = calculate_news2(
        age=45, is_pregnant=False, respiratory_rate=25, spo2=91, on_oxygen=True,
        systolic_bp=120, heart_rate=72, consciousness="alert", temperature_c=37.0,
    )
    assert high["news2_score"] == 8 and high["calculated_severity"] == "high"

    # Age < 16 or pregnant -> manual assessment + High
    child = calculate_news2(
        age=15, is_pregnant=False, respiratory_rate=16, spo2=99, on_oxygen=False,
        systolic_bp=115, heart_rate=80, consciousness="alert", temperature_c=36.8,
    )
    assert child["manual_assessment_required"] is True and child["calculated_severity"] == "high"

    preg = calculate_news2(
        age=26, is_pregnant=True, respiratory_rate=16, spo2=99, on_oxygen=False,
        systolic_bp=115, heart_rate=80, consciousness="alert", temperature_c=36.8,
    )
    assert preg["manual_assessment_required"] is True and preg["calculated_severity"] == "high"

    # Missing vitals -> never Low
    missing = calculate_news2(
        age=30, is_pregnant=False, respiratory_rate=16, spo2=98, on_oxygen=False,
        systolic_bp=None, heart_rate=72, consciousness="alert", temperature_c=37.0,
    )
    assert missing["calculated_severity"] != "low"


def test_safety_regression_all_9_blood_groups_and_double_booking_lock() -> None:
    expected = {
        "O-": {"O-"},
        "O+": {"O+", "O-"},
        "A-": {"A-", "O-"},
        "A+": {"A+", "A-", "O+", "O-"},
        "B-": {"B-", "O-"},
        "B+": {"B+", "B-", "O+", "O-"},
        "AB-": {"AB-", "A-", "B-", "O-"},
        "AB+": {"O-", "O+", "A-", "A+", "B-", "B+", "AB-", "AB+"},
        "Unknown": {"O-"},
    }
    for bg, allowed in expected.items():
        assert set(get_compatible_blood_groups(bg)) == allowed

    # Atomic double-booking lock: only 1 ICU bed left at Guindy -> two concurrent accepts cannot both win
    store = DemoStore()
    store.state["hospitals"][GUINDY_ID]["icu_beds_available"] = 1
    app = create_app(settings=_make_settings(), store_override=store)
    c = TestClient(app)

    amb_h = login_headers(c, "ambulance@clinova.demo")
    doc_h = login_headers(c, "doctor@clinova.demo")

    req_ids = []
    for idx in range(2):
        r = c.post(
            "/api/cases",
            headers=amb_h,
            json={
                "patient_name": f"Race Patient {idx} (Fake)",
                "age": 42,
                "sex": "male",
                "injury_type": "Road Traffic Accident",
                "needs_blood": False,
                "blood_group": "O+",
                "pickup_address": "Guindy, Chennai",
                "pickup_lat": 13.0067,
                "pickup_lng": 80.2206,
                "respiratory_rate": 28,
                "spo2": 89,
                "on_oxygen": True,
                "systolic_bp": 85,
                "heart_rate": 135,
                "consciousness": "pain",
                "temperature_c": 36.8,
            },
        )
        assert r.status_code == 201
        req_ids.append(r.json()["requests"][0]["id"])

    def accept_one(rid: str) -> int:
        return c.post(f"/api/requests/{rid}/accept", headers=doc_h, json={"note": "Race check"}).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = sorted(pool.map(accept_one, req_ids))

    assert codes == [200, 409]
    assert store.state["hospitals"][GUINDY_ID]["icu_beds_available"] == 0


def test_safety_regression_five_role_access_matrix(client: TestClient) -> None:
    amb_h = login_headers(client, "ambulance@clinova.demo")
    doc_h = login_headers(client, "doctor@clinova.demo")  # Guindy
    ha_h = login_headers(client, "hospadmin@clinova.demo")  # Guindy
    sa_h = login_headers(client, "superadmin@clinova.demo")
    pat_h = login_headers(client, "patient@clinova.demo")

    # Patient blocked from all staff endpoints
    for ep in ("/api/hospitals", "/api/queue", "/api/shadow-mode", "/api/stock-alerts", "/api/admin/users", "/api/audit-logs"):
        assert client.get(ep, headers=pat_h).status_code == 403, f"Patient should be blocked from {ep}"

    # Staff blocked from patient-only portal
    for h in (amb_h, doc_h, ha_h, sa_h):
        assert client.get("/api/patient/me", headers=h).status_code == 403

    # Only super_admin can create hospitals or staff users
    for h in (amb_h, doc_h, ha_h, pat_h):
        assert client.post("/api/admin/users", headers=h, json={
            "email": "x@clinova.demo", "password": "Password123!", "full_name": "X", "role": "ambulance"
        }).status_code == 403

    # Doctor cannot edit hospital capacity, blood, or medicines
    assert client.put(f"/api/hospitals/{GUINDY_ID}/blood/O+", headers=doc_h, json={"units_available": 10}).status_code == 403
    assert client.put(
        f"/api/hospitals/{GUINDY_ID}/medicines",
        headers=doc_h,
        json={"items": [{"medicine_name": "Saline", "units_available": 10}]},
    ).status_code == 403

    # Guindy Hospital Admin cannot touch Adyar
    assert client.put(f"/api/hospitals/{ADYAR_ID}/blood/O+", headers=ha_h, json={"units_available": 10}).status_code == 403
    assert client.post(f"/api/hospitals/{ADYAR_ID}/simulate-full", headers=ha_h).status_code == 403
