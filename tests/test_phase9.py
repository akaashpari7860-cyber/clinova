"""Automated tests for Clinova Phase 9 (Live Map, OSRM Route Fallback, Mass Accident Mode)."""

from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.config import PROTOTYPE_BANNER, Settings
from backend.main import create_app
from backend.matching import fetch_route_geometry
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


def test_map_page_serves_with_banner_theme_and_offline_fallback(client: TestClient) -> None:
    r = client.get("/map.html")
    assert r.status_code == 200
    assert PROTOTYPE_BANNER in r.text
    assert 'href="styles.css"' in r.text
    assert "leaflet" in r.text.lower()

    js = client.get("/map.js")
    assert js.status_code == 200
    assert 'typeof L === "undefined"' in js.text


def test_route_geometry_osrm_success_and_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    # 1. Mock OSRM GeoJSON polyline response
    class FakeResp:
        status_code = 200

        def json(self):
            return {
                "routes": [
                    {
                        "duration": 360.0,
                        "distance": 3100.0,
                        "geometry": {
                            "type": "LineString",
                            "coordinates": [[80.2055, 13.0076], [80.2130, 13.0071], [80.2206, 13.0067]],
                        },
                    }
                ]
            }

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
    ok = fetch_route_geometry(13.0076, 80.2055, 13.0067, 80.2206, use_osrm=True)
    assert ok["is_estimate"] is False
    assert ok["minutes"] == 6.0
    assert len(ok["coordinates"]) == 3
    assert ok["coordinates"][0] == [13.0076, 80.2055]  # converted to [lat, lng]

    # 2. Mock OSRM error -> straight-line 2-point estimate fallback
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
    fb = fetch_route_geometry(13.0076, 80.2055, 13.0850, 80.2101, use_osrm=True)
    assert fb["is_estimate"] is True
    assert "estimate" in fb["label"].lower()
    assert fb["coordinates"] == [[13.0076, 80.2055], [13.0850, 80.2101]]


def test_mass_accident_spreads_20_fake_patients_most_serious_first(client: TestClient) -> None:
    amb_h = login_headers(client, "ambulance@clinova.demo")
    r = client.post(
        "/api/mass-accident/simulate",
        headers=amb_h,
        json={
            "incident_name": "Kathipara Flyover Multi-Vehicle Accident (Fake)",
            "lat": 13.0076,
            "lng": 80.2055,
            "patient_count": 20,
        },
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["total_patients"] == 20
    assert body["by_severity"]["high"] > 0
    assert body["by_severity"]["medium"] > 0
    assert body["by_severity"]["low"] > 0

    # Strictly ordered MOST SERIOUS FIRST: high -> medium -> low
    sev_rank = {"high": 3, "medium": 2, "low": 1}
    ranks = [sev_rank[c["final_severity"]] for c in body["cases"]]
    assert ranks == sorted(ranks, reverse=True)

    # Spread across multiple hospitals (not all piled onto 1 hospital!)
    assert len(body["by_hospital"]) >= 3

    # Map overview shows hospitals, active cases, and Shadow Mode warnings triggered by real counts
    ov = client.get("/api/map/overview", headers=amb_h)
    assert ov.status_code == 200
    ov_data = ov.json()
    assert len(ov_data["hospitals"]) == 5
    assert len(ov_data["active_cases"]) >= 20
    assert ov_data["shadow_mode"]["warnings_count"] >= 1

    # Clear demo batch resets cleanly
    clr = client.post("/api/mass-accident/clear-demo", headers=amb_h)
    assert clr.status_code == 200
    assert clr.json()["cleared_count"] == 20


def test_phase9_map_and_mass_accident_role_security(client: TestClient) -> None:
    amb_h = login_headers(client, "ambulance@clinova.demo")
    doc_h = login_headers(client, "doctor@clinova.demo")
    ha_h = login_headers(client, "hospadmin@clinova.demo")
    pt_h = login_headers(client, "patient@clinova.demo")

    # Patient blocked from map and mass accident
    assert client.get("/api/map/overview", headers=pt_h).status_code == 403
    assert client.get("/api/map/route?from_lat=13&from_lng=80&to_lat=13.1&to_lng=80.2", headers=pt_h).status_code == 403
    assert client.post("/api/mass-accident/simulate", headers=pt_h, json={}).status_code == 403

    # Doctor and Hospital Admin cannot trigger or clear Mass Accident Mode
    for h in (doc_h, ha_h):
        assert client.post("/api/mass-accident/simulate", headers=h, json={}).status_code == 403
        assert client.post("/api/mass-accident/clear-demo", headers=h).status_code == 403

    # Invalid coordinates rejected on /api/map/route
    assert client.get("/api/map/route?from_lat=120&from_lng=80&to_lat=13&to_lng=80", headers=amb_h).status_code == 422

    # Doctor viewing /api/map/overview only sees their own hospital's active cases
    doc_ov = client.get("/api/map/overview", headers=doc_h).json()
    for c in doc_ov["active_cases"]:
        assert c["assigned_hospital_id"] == "11111111-1111-4111-8111-111111111101"
