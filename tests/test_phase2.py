"""Automated tests for Clinova Phase 2 (Public Home Page & Clean Blue Theme)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.config import PROTOTYPE_BANNER, Settings
from backend.main import create_app
from backend.storage import DemoStore

ROOT = Path(__file__).resolve().parent.parent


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


def test_public_home_page_structure_and_original_graphic(client: TestClient) -> None:
    r = client.get("/")
    assert r.status_code == 200
    html = r.text
    assert PROTOTYPE_BANNER in html
    assert 'href="login.html"' in html
    assert 'href="login.html?tab=signup"' in html
    assert "<svg" in html and "clnBlue3D" in html
    # No fake job openings or fake awards
    lower = html.lower()
    for forbidden in ("careers", "job opening", "we're hiring", "award-winning", "award winning"):
        assert forbidden not in lower


def test_login_page_and_all_pages_keep_banner_and_shared_theme(client: TestClient) -> None:
    for path in ("/", "/index.html", "/login.html", "/dashboard.html", "/admin.html", "/patient.html"):
        r = client.get(path)
        assert r.status_code == 200, f"Failed to load {path}"
        assert PROTOTYPE_BANNER in r.text, f"Missing banner on {path}"
        assert 'href="styles.css"' in r.text, f"Missing shared stylesheet on {path}"

    login_html = client.get("/login.html").text
    assert 'id="loginForm"' in login_html
    assert 'id="signupForm"' in login_html
    assert 'tab=signup' in login_html or 'get("tab")' in login_html


def test_clean_blue_theme_and_reduced_motion_support(client: TestClient) -> None:
    css = client.get("/styles.css").text
    assert "--accent: #1d4ed8;" in css
    assert "prefers-reduced-motion" in css
    assert "@media (max-width:" in css


def test_common_js_redirects_auth_to_login_html(client: TestClient) -> None:
    js = client.get("/common.js").text
    assert 'window.location.href = "login.html";' in js
