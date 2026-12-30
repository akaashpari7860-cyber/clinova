"""Automated tests for Clinova Phase 15: Low Blood & Medicine Stock Alerts."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.config import PROTOTYPE_BANNER, Settings
from backend.main import create_app
from backend.stock_alerts import LOW_BLOOD_THRESHOLD, compute_stock_alerts
from backend.storage import DemoStore

ROOT = Path(__file__).resolve().parent.parent
GUINDY_ID = "11111111-1111-4111-8111-111111111101"
ADYAR_ID = "11111111-1111-4111-8111-111111111102"
ANNA_NAGAR_ID = "11111111-1111-4111-8111-111111111103"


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


def test_stock_page_serves_with_banner_and_theme(client: TestClient) -> None:
    page = client.get("/stock.html")
    assert page.status_code == 200
    assert PROTOTYPE_BANNER in page.text
    assert 'href="styles.css"' in page.text
    assert 'src="stock.js"' in page.text

    js = client.get("/stock.js")
    assert js.status_code == 200
    assert "/api/stock-alerts" in js.text

    dash = client.get("/dashboard.html")
    assert dash.status_code == 200
    assert 'href="stock.html"' in dash.text
    assert "stockAlertsSection" in dash.text


def test_stock_alert_thresholds_blood_and_medicine() -> None:
    hospitals = [
        {"id": "h1", "name": "Hospital A", "area": "Chennai", "is_active": True},
        {"id": "h2", "name": "Hospital B", "area": "Chennai", "is_active": True},
    ]
    blood_rows = [
        {"hospital_id": "h1", "blood_group": "O-", "units_available": 0},
        {"hospital_id": "h1", "blood_group": "A-", "units_available": LOW_BLOOD_THRESHOLD},
        {"hospital_id": "h1", "blood_group": "O+", "units_available": LOW_BLOOD_THRESHOLD + 1},
        {"hospital_id": "h2", "blood_group": "B-", "units_available": 1},
    ]
    med_rows = [
        {
            "hospital_id": "h1",
            "medicine_name": "Oxygen Cylinders",
            "category": "Airway",
            "units_available": 0,
            "min_threshold": 8,
            "unit_label": "cylinders",
        },
        {
            "hospital_id": "h1",
            "medicine_name": "Trauma Gauze",
            "category": "Trauma",
            "units_available": 5,
            "min_threshold": 5,
            "unit_label": "packs",
        },
        {
            "hospital_id": "h1",
            "medicine_name": "Saline",
            "category": "Fluids",
            "units_available": 20,
            "min_threshold": 10,
            "unit_label": "bottles",
        },
    ]

    res = compute_stock_alerts(hospitals, blood_rows, med_rows)
    assert res["summary"]["low_blood_count"] == 3  # O-(0), A-(2), B-(1) — O+(3) excluded
    assert res["summary"]["low_medicine_count"] == 2  # Oxygen(0), Gauze(5<=5) — Saline(20) excluded
    assert res["summary"]["critical_count"] == 2  # O-(0) and Oxygen(0)
    assert res["summary"]["warning_count"] == 3
    # Critical alerts must come first
    assert res["all_alerts"][0]["level"] == "critical"
    assert res["all_alerts"][1]["level"] == "critical"

    # Hospital filter works cleanly
    filtered = compute_stock_alerts(hospitals, blood_rows, med_rows, hospital_id="h2")
    assert filtered["summary"]["total_alerts"] == 1
    assert filtered["blood_alerts"][0]["blood_group"] == "B-"


def test_stock_alerts_api_and_restock_clears_alert(client: TestClient) -> None:
    ha_headers = login_headers(client, "hospadmin@clinova.demo")  # Guindy Hospital Admin
    sa_headers = login_headers(client, "superadmin@clinova.demo")

    # Seeded citywide alerts include Anna Nagar critical items (O- = 0, Oxygen = 0)
    all_res = client.get("/api/stock-alerts", headers=sa_headers)
    assert all_res.status_code == 200
    all_data = all_res.json()
    assert all_data["summary"]["total_alerts"] > 0
    assert all_data["summary"]["critical_count"] >= 2
    assert any(
        a["hospital_id"] == ANNA_NAGAR_ID and a["item_type"] == "blood" and a["blood_group"] == "O-" and a["level"] == "critical"
        for a in all_data["blood_alerts"]
    )
    assert any(
        a["hospital_id"] == ANNA_NAGAR_ID and a["item_type"] == "medicine" and "Oxygen" in a["item_name"] and a["level"] == "critical"
        for a in all_data["medicine_alerts"]
    )

    # Guindy starts with low Gauze (6 <= 10) and low B- blood (1 <= 2)
    guindy_before = client.get(f"/api/stock-alerts?hospital_id={GUINDY_ID}", headers=ha_headers).json()
    assert any("Gauze" in a["item_name"] for a in guindy_before["medicine_alerts"])
    assert any(a["blood_group"] == "B-" for a in guindy_before["blood_alerts"])

    # Restock Guindy Gauze to 25 and B- blood to 8
    med_upd = client.put(
        f"/api/hospitals/{GUINDY_ID}/medicines",
        headers=ha_headers,
        json={
            "items": [
                {
                    "medicine_name": "Sterile Trauma Gauze Packs (Demo)",
                    "category": "Trauma",
                    "units_available": 25,
                    "min_threshold": 10,
                    "unit_label": "packs",
                }
            ]
        },
    )
    assert med_upd.status_code == 200, med_upd.text

    blood_upd = client.put(
        f"/api/hospitals/{GUINDY_ID}/blood/B-",
        headers=ha_headers,
        json={"units_available": 8},
    )
    assert blood_upd.status_code == 200, blood_upd.text

    guindy_after = client.get(f"/api/stock-alerts?hospital_id={GUINDY_ID}", headers=ha_headers).json()
    assert not any("Gauze" in a["item_name"] for a in guindy_after["medicine_alerts"])
    assert not any(a["blood_group"] == "B-" for a in guindy_after["blood_alerts"])

    # Super Admin adds a new low-stock supply at Adyar -> triggers alert immediately
    add_new = client.put(
        f"/api/hospitals/{ADYAR_ID}/medicines",
        headers=sa_headers,
        json={
            "items": [
                {
                    "medicine_name": "Airway Intubation Kits (Demo)",
                    "category": "Airway",
                    "units_available": 1,
                    "min_threshold": 5,
                    "unit_label": "kits",
                }
            ]
        },
    )
    assert add_new.status_code == 200
    adyar_alerts = client.get(f"/api/stock-alerts?hospital_id={ADYAR_ID}", headers=sa_headers).json()
    assert any("Airway Intubation Kits" in a["item_name"] for a in adyar_alerts["medicine_alerts"])


def test_stock_alerts_role_and_hospital_security(client: TestClient) -> None:
    patient_headers = login_headers(client, "patient@clinova.demo")
    doctor_headers = login_headers(client, "doctor@clinova.demo")
    amb_headers = login_headers(client, "ambulance@clinova.demo")
    ha_headers = login_headers(client, "hospadmin@clinova.demo")  # Guindy

    # Patient cannot access stock alerts or hospital medicine stock
    assert client.get("/api/stock-alerts", headers=patient_headers).status_code == 403
    assert client.get(f"/api/hospitals/{GUINDY_ID}/medicines", headers=patient_headers).status_code == 403
    assert (
        client.put(
            f"/api/hospitals/{GUINDY_ID}/medicines",
            headers=patient_headers,
            json={"items": [{"medicine_name": "Saline", "units_available": 10}]},
        ).status_code
        == 403
    )

    # Doctor and Ambulance can read alerts & medicines, but cannot edit medicine stock
    for h in (doctor_headers, amb_headers):
        assert client.get("/api/stock-alerts", headers=h).status_code == 200
        assert client.get(f"/api/hospitals/{GUINDY_ID}/medicines", headers=h).status_code == 200
        assert (
            client.put(
                f"/api/hospitals/{GUINDY_ID}/medicines",
                headers=h,
                json={"items": [{"medicine_name": "Saline", "units_available": 10}]},
            ).status_code
            == 403
        )

    # Guindy Hospital Admin cannot edit Adyar's medicine stock
    cross_hosp = client.put(
        f"/api/hospitals/{ADYAR_ID}/medicines",
        headers=ha_headers,
        json={"items": [{"medicine_name": "Saline", "units_available": 50}]},
    )
    assert cross_hosp.status_code == 403

    # Validation rejects negative units and empty items list
    assert (
        client.put(
            f"/api/hospitals/{GUINDY_ID}/medicines",
            headers=ha_headers,
            json={"items": [{"medicine_name": "Saline", "units_available": -2}]},
        ).status_code
        == 422
    )
    assert (
        client.put(
            f"/api/hospitals/{GUINDY_ID}/medicines",
            headers=ha_headers,
            json={"items": []},
        ).status_code
        == 422
    )


def test_medicine_stock_sql_has_rls_and_no_policy_recursion() -> None:
    sql_path = ROOT / "sql" / "11_medicine_stock.sql"
    assert sql_path.exists()
    text = sql_path.read_text(encoding="utf-8")
    assert "ENABLE ROW LEVEL SECURITY" in text
    assert "CREATE POLICY medicine_inventory_select" in text
    assert "CREATE POLICY medicine_inventory_write_hosp_admin" in text
    for suffix in ("101", "102", "103", "104", "105"):
        assert f"11111111-1111-4111-8111-111111111{suffix}" in text

    # Ensure zero cross-table SELECT ... FROM public. inside CREATE POLICY blocks
    policies = re.findall(r"CREATE POLICY[\s\S]*?;", text, flags=re.IGNORECASE)
    assert len(policies) >= 3
    for pol in policies:
        assert not re.search(r"\bFROM\s+public\.", pol, flags=re.IGNORECASE), (
            f"Potential RLS recursion in policy:\n{pol}"
        )
