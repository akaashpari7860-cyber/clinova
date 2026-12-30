"""Automated tests for Clinova Phase 8 (Safe AI Handover Draft, Privacy, Guardrails, Fallback)."""

from __future__ import annotations

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.ai_handover import (
    AI_LABEL,
    build_sanitized_ai_payload,
    contains_forbidden_medical_advice,
    extract_allergy_warning,
    generate_handover_draft,
)
from backend.config import Settings
from backend.main import create_app
from backend.storage import DemoStore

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


def sample_case_with_pii() -> dict:
    return {
        "patient_name": "SecretName Rajeshwari",
        "age": 41,
        "sex": "female",
        "injury_type": "Road Traffic Accident",
        "injury_notes": "Call family at +91 98400 55555 immediately",
        "needs_blood": True,
        "blood_group": "B+",
        "allergies": "Penicillin, Sulfa",
        "pickup_address": "123 Secret Street, Adyar, Chennai",
        "respiratory_rate": 24,
        "spo2": 92,
        "on_oxygen": True,
        "systolic_bp": 94,
        "heart_rate": 122,
        "consciousness": "alert",
        "temperature_c": 37.2,
        "news2_score": 8,
        "final_severity": "high",
        "manual_assessment_required": False,
    }


def test_pii_is_never_sent_to_ai(monkeypatch: pytest.MonkeyPatch) -> None:
    case = sample_case_with_pii()
    safe = build_sanitized_ai_payload(case)
    safe_str = json.dumps(safe)
    assert "SecretName" not in safe_str
    assert "Rajeshwari" not in safe_str
    assert "98400" not in safe_str
    assert "55555" not in safe_str
    assert "Secret Street" not in safe_str
    assert "Penicillin" not in safe_str  # allergies come from stored data, not AI

    captured: dict = {}

    class FakeResp:
        status_code = 200

        def json(self):
            return {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": (
                                        "- Road traffic trauma with active bleeding.\n"
                                        "- Tachypnea (24/min), SpO2 92% on O2, BP 94, HR 122.\n"
                                        "- Prepare trauma bay and immediate bedside assessment."
                                    )
                                }
                            ]
                        }
                    }
                ]
            }

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def post(self, url, headers=None, json=None):
            captured["url"] = url
            captured["headers"] = headers or {}
            captured["body"] = json
            return FakeResp()

    monkeypatch.setattr(httpx, "Client", FakeClient)
    res = generate_handover_draft(
        case,
        api_key="fake-test-key-123",
        model="gemini-3.5-flash-lite",
        allow_remote=True,
    )
    assert res["is_fallback"] is False
    assert res["label"] == AI_LABEL
    assert res["draft"].startswith(AI_LABEL)
    assert "gemini-3.5-flash-lite" in captured["url"]
    assert "fake-test-key-123" not in captured["url"]  # key goes in header, never URL
    assert captured["headers"].get("x-goog-api-key") == "fake-test-key-123"

    sent_body_str = json.dumps(captured["body"])
    for secret in ("SecretName", "Rajeshwari", "98400", "55555", "Secret Street"):
        assert secret not in sent_body_str


def test_medicine_or_dose_in_ai_output_is_blocked_and_falls_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert contains_forbidden_medical_advice("Administer 5 mg morphine IV") is True
    assert contains_forbidden_medical_advice("Give paracetamol 500mg") is True
    assert contains_forbidden_medical_advice("Prepare trauma bay and monitor SpO2 92%.") is False

    class UnsafeResp:
        status_code = 200

        def json(self):
            return {
                "candidates": [
                    {"content": {"parts": [{"text": "Start 5 mg morphine IV and give aspirin."}]}}
                ]
            }

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def post(self, *args, **kwargs):
            return UnsafeResp()

    monkeypatch.setattr(httpx, "Client", FakeClient)
    res = generate_handover_draft(
        sample_case_with_pii(),
        api_key="fake-test-key",
        model="gemini-3.5-flash-lite",
        allow_remote=True,
    )
    assert res["is_fallback"] is True
    assert "morphine" not in res["draft"].lower()
    assert "aspirin" not in res["draft"].lower()
    assert "not a diagnosis" in res["draft"].lower()


def test_ai_network_failure_and_missing_key_fall_back_to_plain_template(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    case = sample_case_with_pii()
    # Missing key
    no_key = generate_handover_draft(case, api_key="", allow_remote=True)
    assert no_key["is_fallback"] is True
    assert "not a diagnosis" in no_key["draft"].lower()
    assert "Road Traffic Accident" in no_key["draft"]

    # Network failure
    class FailClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def post(self, *args, **kwargs):
            raise httpx.ConnectError("Gemini unreachable")

    monkeypatch.setattr(httpx, "Client", FailClient)
    err_res = generate_handover_draft(case, api_key="fake-key", allow_remote=True)
    assert err_res["is_fallback"] is True
    assert "not a diagnosis" in err_res["draft"].lower()


def test_stored_allergy_warnings() -> None:
    a1 = extract_allergy_warning("Penicillin, Latex")
    assert a1["has_allergy"] is True
    assert "Penicillin, Latex" in a1["allergy_warning"]

    for empty in ("", "None", "None known", "NKDA", None):
        a = extract_allergy_warning(empty)
        assert a["has_allergy"] is False
        assert a["allergy_warning"] == ""


def test_handover_api_endpoint_and_role_security(client: TestClient) -> None:
    amb_h = login_headers(client, "ambulance@clinova.demo")
    doc_h = login_headers(client, "doctor@clinova.demo")
    pt_h = login_headers(client, "patient@clinova.demo")

    # Patient blocked (403)
    assert client.post(f"/api/cases/{CASE_GUINDY}/handover-draft", headers=pt_h).status_code == 403

    # Guindy doctor blocked from T. Nagar case (404)
    assert client.post(f"/api/cases/{CASE_TNAGAR}/handover-draft", headers=doc_h).status_code == 404

    # Guindy doctor CAN generate handover draft for Guindy's case (falls back cleanly in test mode)
    ok = client.post(f"/api/cases/{CASE_GUINDY}/handover-draft", headers=doc_h)
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["allergy_info"]["has_allergy"] is True
    assert "Penicillin" in body["allergy_info"]["allergy_warning"]
    assert "not a diagnosis" in body["case"]["ai_handover_draft"].lower()
    assert any(e["step_name"] == "HANDOVER_DRAFT" for e in body["events"])

    # Ambulance staff can also generate/view it
    amb_ok = client.post(f"/api/cases/{CASE_GUINDY}/handover-draft", headers=amb_h)
    assert amb_ok.status_code == 200
