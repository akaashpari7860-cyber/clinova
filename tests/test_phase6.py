"""Automated tests for Clinova Phase 6 (Requests, Accept/Reject, Atomic Booking, Timeout, Release)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.config import Settings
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


def create_high_guindy_case(client: TestClient, amb_h: dict[str, str], name: str, needs_blood: bool = True) -> dict:
    r = client.post(
        "/api/cases",
        headers=amb_h,
        json={
            "patient_name": name,
            "age": 35,
            "sex": "male",
            "is_pregnant": False,
            "injury_type": "Road Traffic Accident",
            "injury_notes": "Fake trauma test",
            "needs_blood": needs_blood,
            "blood_group": "O+",
            "allergies": "None",
            "pickup_address": "Kathipara Junction, Guindy, Chennai",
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
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_doctor_accept_reserves_bed_blood_and_doctor_and_discharge_releases(
    env: tuple[DemoStore, TestClient],
) -> None:
    store, client = env
    amb_h = login_headers(client, "ambulance@clinova.demo")
    doc_h = login_headers(client, "doctor@clinova.demo")
    pt_h = login_headers(client, "patient@clinova.demo")

    icu_before = store.state["hospitals"][GUINDY_ID]["icu_beds_available"]
    oplus_before = next(
        b["units_available"]
        for b in store.state["blood_inventory"]
        if b["hospital_id"] == GUINDY_ID and b["blood_group"] == "O+"
    )

    created = create_high_guindy_case(client, amb_h, "Booking Patient 1 (Fake)")
    case_id = created["case"]["id"]
    req_id = created["requests"][0]["id"]
    assert created["requests"][0]["hospital_id"] == GUINDY_ID
    assert created["requests"][0]["status"] == "pending"

    # Patient cannot view or accept requests
    assert client.get("/api/requests", headers=pt_h).status_code == 403
    assert client.post(f"/api/requests/{req_id}/accept", headers=pt_h, json={}).status_code == 403

    # Guindy doctor sees this request and accepts it
    doc_reqs = client.get("/api/requests", headers=doc_h).json()
    assert any(r["id"] == req_id for r in doc_reqs)

    acc = client.post(f"/api/requests/{req_id}/accept", headers=doc_h, json={"note": "ER bay 1 ready"})
    assert acc.status_code == 200, acc.text
    res = acc.json()
    assert res["bed_type_reserved"] == "icu"
    assert res["blood_group_reserved"] == "O+"
    assert res["blood_units_reserved"] == 1
    doc_reserved_id = res["doctor_id_reserved"]

    # Verify all 3 resources were decremented atomically
    assert store.state["hospitals"][GUINDY_ID]["icu_beds_available"] == icu_before - 1
    oplus_after = next(
        b["units_available"]
        for b in store.state["blood_inventory"]
        if b["hospital_id"] == GUINDY_ID and b["blood_group"] == "O+"
    )
    assert oplus_after == oplus_before - 1
    doc_row = next(d for d in store.state["doctors"] if d["id"] == doc_reserved_id)
    assert doc_row["is_available"] is False

    # Ambulance cannot discharge (403)
    assert client.post(f"/api/cases/{case_id}/discharge", headers=amb_h, json={}).status_code == 403

    # Doctor discharges -> all 3 resources restored atomically!
    dis = client.post(f"/api/cases/{case_id}/discharge", headers=doc_h, json={"reason": "Stabilized"})
    assert dis.status_code == 200
    assert dis.json()["released_reservations"] == 1
    assert store.state["hospitals"][GUINDY_ID]["icu_beds_available"] == icu_before
    oplus_restored = next(
        b["units_available"]
        for b in store.state["blood_inventory"]
        if b["hospital_id"] == GUINDY_ID and b["blood_group"] == "O+"
    )
    assert oplus_restored == oplus_before
    assert doc_row["is_available"] is True

    # Calling discharge a second time is idempotent (never double-adds beds/blood!)
    dis2 = client.post(f"/api/cases/{case_id}/discharge", headers=doc_h, json={})
    assert dis2.status_code == 200
    assert dis2.json()["released_reservations"] == 0
    assert store.state["hospitals"][GUINDY_ID]["icu_beds_available"] == icu_before


def test_atomic_double_booking_prevented_under_concurrent_accepts(
    env: tuple[DemoStore, TestClient],
) -> None:
    store, client = env
    amb_h = login_headers(client, "ambulance@clinova.demo")
    sa_h = login_headers(client, "superadmin@clinova.demo")

    # Give Guindy 2 Trauma Surgeons, plenty of blood, but ONLY 1 free ICU bed!
    store.state["hospitals"][GUINDY_ID]["icu_beds_available"] = 1
    store.state["doctors"].append(
        {
            "id": "22222222-2222-4222-8222-222222229999",
            "hospital_id": GUINDY_ID,
            "full_name": "Dr. Extra Trauma (Demo)",
            "specialty": "Trauma Surgeon",
            "is_available": True,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
    )

    c1 = create_high_guindy_case(client, amb_h, "Concurrent Patient A (Fake)", needs_blood=True)
    c2 = create_high_guindy_case(client, amb_h, "Concurrent Patient B (Fake)", needs_blood=True)
    req1 = c1["requests"][0]["id"]
    req2 = c2["requests"][0]["id"]
    assert c1["requests"][0]["hospital_id"] == GUINDY_ID
    assert c2["requests"][0]["hospital_id"] == GUINDY_ID

    # Fire BOTH accept requests concurrently
    def accept_one(rid: str) -> int:
        r = client.post(f"/api/requests/{rid}/accept", headers=sa_h, json={})
        return r.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(list(pool.map(accept_one, [req1, req2])))

    # Exactly ONE must succeed (200) and ONE must fail (409)!
    assert statuses == [200, 409]
    assert store.state["hospitals"][GUINDY_ID]["icu_beds_available"] == 0


def test_atomic_rollback_when_blood_runs_out_before_accept(
    env: tuple[DemoStore, TestClient],
) -> None:
    store, client = env
    amb_h = login_headers(client, "ambulance@clinova.demo")
    doc_h = login_headers(client, "doctor@clinova.demo")

    created = create_high_guindy_case(client, amb_h, "Rollback Test Patient (Fake)", needs_blood=True)
    req_id = created["requests"][0]["id"]
    icu_before = store.state["hospitals"][GUINDY_ID]["icu_beds_available"]
    avail_surgeons_before = sum(
        1
        for d in store.state["doctors"]
        if d["hospital_id"] == GUINDY_ID and d["specialty"] == "Trauma Surgeon" and d["is_available"]
    )

    # Drain compatible blood (O+ and O-) at Guindy right before Doctor clicks Accept
    for b in store.state["blood_inventory"]:
        if b["hospital_id"] == GUINDY_ID and b["blood_group"] in ("O+", "O-"):
            b["units_available"] = 0

    fail = client.post(f"/api/requests/{req_id}/accept", headers=doc_h, json={})
    assert fail.status_code == 409

    # ICU bed and Trauma Surgeon MUST NOT be partially booked!
    assert store.state["hospitals"][GUINDY_ID]["icu_beds_available"] == icu_before
    avail_surgeons_after = sum(
        1
        for d in store.state["doctors"]
        if d["hospital_id"] == GUINDY_ID and d["specialty"] == "Trauma Surgeon" and d["is_available"]
    )
    assert avail_surgeons_after == avail_surgeons_before


def test_doctor_reject_immediately_asks_next_hospital_and_blocks_other_hospital_doctor(
    env: tuple[DemoStore, TestClient],
) -> None:
    store, client = env
    amb_h = login_headers(client, "ambulance@clinova.demo")
    guindy_doc_h = login_headers(client, "doctor@clinova.demo")

    created = create_high_guindy_case(client, amb_h, "Reject Failover Patient (Fake)")
    case_id = created["case"]["id"]
    req_id = created["requests"][0]["id"]
    assert created["requests"][0]["hospital_id"] == GUINDY_ID

    rej = client.post(f"/api/requests/{req_id}/reject", headers=guindy_doc_h, json={"note": "ER flooded"})
    assert rej.status_code == 200, rej.text
    next_req = rej.json()["failover"]["next_request"]
    assert next_req is not None
    assert next_req["hospital_id"] != GUINDY_ID
    assert next_req["status"] == "pending"

    # Guindy doctor CANNOT see or accept/reject the next hospital's request!
    assert client.post(f"/api/requests/{next_req['id']}/accept", headers=guindy_doc_h, json={}).status_code == 403
    assert client.post(f"/api/requests/{next_req['id']}/reject", headers=guindy_doc_h, json={}).status_code == 403

    # Case timeline contains DOCTOR_DECISION and new REQUEST
    detail = client.get(f"/api/cases/{case_id}", headers=amb_h).json()
    steps = {e["step_name"] for e in detail["events"]}
    assert "DOCTOR_DECISION" in steps
    assert "REQUEST" in steps


def test_two_minute_timeout_automatically_escalates_to_next_hospital(
    env: tuple[DemoStore, TestClient],
) -> None:
    store, client = env
    amb_h = login_headers(client, "ambulance@clinova.demo")

    created = create_high_guindy_case(client, amb_h, "Timeout Patient (Fake)")
    case_id = created["case"]["id"]
    req_id = created["requests"][0]["id"]
    assert created["requests"][0]["hospital_id"] == GUINDY_ID

    # Fast-forward past 2-minute reply window
    store.state["requests"][req_id]["expires_at"] = (
        datetime.now(timezone.utc) - timedelta(seconds=5)
    ).isoformat()

    sweep = client.post("/api/requests/check-timeouts", headers=amb_h)
    assert sweep.status_code == 200
    assert sweep.json()["escalated_count"] == 1
    assert store.state["requests"][req_id]["status"] == "timed_out"

    # Verify case was automatically assigned to a different hospital with a fresh pending request
    detail = client.get(f"/api/cases/{case_id}", headers=amb_h).json()
    assert detail["case"]["assigned_hospital_id"] != GUINDY_ID
    assert detail["case"]["assigned_hospital_id"] is not None
    pending_reqs = [r for r in detail["requests"] if r["status"] == "pending"]
    assert len(pending_reqs) == 1
    assert pending_reqs[0]["hospital_id"] != GUINDY_ID
    assert any(e["step_name"] == "TIMEOUT" for e in detail["events"])


def test_ambulance_cancel_releases_reserved_resources(env: tuple[DemoStore, TestClient]) -> None:
    store, client = env
    amb_h = login_headers(client, "ambulance@clinova.demo")
    doc_h = login_headers(client, "doctor@clinova.demo")

    icu_before = store.state["hospitals"][GUINDY_ID]["icu_beds_available"]
    created = create_high_guindy_case(client, amb_h, "Cancel Release Patient (Fake)", needs_blood=False)
    case_id = created["case"]["id"]
    req_id = created["requests"][0]["id"]

    assert client.post(f"/api/requests/{req_id}/accept", headers=doc_h, json={}).status_code == 200
    assert store.state["hospitals"][GUINDY_ID]["icu_beds_available"] == icu_before - 1

    can = client.post(f"/api/cases/{case_id}/cancel", headers=amb_h, json={"reason": "Family chose another city"})
    assert can.status_code == 200
    assert can.json()["released_reservations"] == 1
    assert store.state["hospitals"][GUINDY_ID]["icu_beds_available"] == icu_before


def test_atomic_booking_sql_has_for_update_locks_and_role_guards() -> None:
    sql = (ROOT / "sql" / "06_atomic_booking.sql").read_text(encoding="utf-8")
    assert "accept_hospital_request_atomic" in sql
    assert "release_case_resources_atomic" in sql
    assert sql.count("FOR UPDATE") >= 5
    assert "public.current_user_role()" in sql
    assert "public.current_user_hospital_id()" in sql
    assert "GRANT EXECUTE ON FUNCTION public.accept_hospital_request_atomic" in sql
