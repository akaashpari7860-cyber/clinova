"""Data access layer for Clinova.

Two backends implement the exact same interface:
1. SupabaseStore: connects to Supabase Auth + Postgres REST (PostgREST).
   Every user query passes the user's own JWT so Postgres Row Level Security
   runs on every request in addition to FastAPI role checks.
2. DemoStore: in-memory store seeded with the exact same 5 fake Chennai
   hospitals and enforcing the same role/hospital scoping rules. Used ONLY
   for automated pytest suites or when CLINOVA_DEMO_MODE=true.
"""

from __future__ import annotations

import copy
import hashlib
import secrets
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import httpx
from fastapi import HTTPException

from backend.ai_handover import extract_allergy_warning, generate_handover_draft
from backend.config import Settings
from backend.mass_casualty import build_mass_accident_plan
from backend.matching import get_compatible_blood_groups, get_needed_specialty, match_hospitals
from backend.news2 import calculate_news2, can_raise_severity
from backend.shadow_mode import ACTIVE_INCOMING_STATUSES, compute_shadow_mode
from backend.stock_alerts import compute_stock_alerts

REQUEST_TIMEOUT_SECONDS = 120


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_now_iso() -> str:
    return utc_now().isoformat()


def parse_iso_dt(val: str) -> datetime:
    s = str(val).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _hash_pw(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000).hex()


def _group_patient_history(
    case: dict[str, Any],
    allergy_info: dict[str, Any],
    entries: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "case": {
            "id": case["id"],
            "case_code": case["case_code"],
            "patient_name": case["patient_name"],
            "age": case["age"],
            "sex": case["sex"],
            "blood_group": case["blood_group"],
            "injury_type": case["injury_type"],
            "final_severity": case["final_severity"],
            "status": case["status"],
        },
        "allergy_info": allergy_info,
        "visits": [e for e in entries if e["entry_type"] == "visit"],
        "allergies": [e for e in entries if e["entry_type"] == "allergy"],
        "medicines": [e for e in entries if e["entry_type"] == "medicine"],
    }


def _build_bed_map_summary(hosp: dict[str, Any], beds: list[dict[str, Any]]) -> dict[str, Any]:
    counts = {
        "total": len(beds),
        "free": sum(1 for b in beds if b["status"] == "free"),
        "booked": sum(1 for b in beds if b["status"] == "booked"),
        "cleaning": sum(1 for b in beds if b["status"] == "cleaning"),
        "icu_free": sum(1 for b in beds if b["bed_type"] == "icu" and b["status"] == "free"),
        "icu_booked": sum(1 for b in beds if b["bed_type"] == "icu" and b["status"] == "booked"),
        "icu_cleaning": sum(1 for b in beds if b["bed_type"] == "icu" and b["status"] == "cleaning"),
        "trauma_free": sum(1 for b in beds if b["bed_type"] == "trauma" and b["status"] == "free"),
        "trauma_booked": sum(1 for b in beds if b["bed_type"] == "trauma" and b["status"] == "booked"),
        "trauma_cleaning": sum(1 for b in beds if b["bed_type"] == "trauma" and b["status"] == "cleaning"),
    }
    return {
        "hospital_id": hosp["id"],
        "hospital_name": hosp["name"],
        "area": hosp.get("area", ""),
        "counts": counts,
        "beds": beds,
    }


def _summarize_mass_accident(
    incident_name: str,
    inserted_cases: list[dict[str, Any]],
    plan: list[dict[str, Any]],
    hospitals: list[dict[str, Any]],
) -> dict[str, Any]:
    hosp_names = {h["id"]: h["name"] for h in hospitals}
    by_sev = {"high": 0, "medium": 0, "low": 0}
    by_hosp: dict[str, dict[str, Any]] = {}
    assigned_count = 0
    control_room_count = 0
    case_summaries = []

    for created, item in zip(inserted_cases, plan):
        sev = (created.get("final_severity") or "medium").lower()
        if sev in by_sev:
            by_sev[sev] += 1
        hid = created.get("assigned_hospital_id")
        if hid:
            assigned_count += 1
            entry = by_hosp.setdefault(
                hid,
                {
                    "hospital_id": hid,
                    "hospital_name": hosp_names.get(hid, hid),
                    "total": 0,
                    "high": 0,
                    "medium": 0,
                    "low": 0,
                },
            )
            entry["total"] += 1
            if sev in entry:
                entry[sev] += 1
        else:
            control_room_count += 1

        case_summaries.append(
            {
                "priority_order": item["priority_order"],
                "case_id": created["id"],
                "case_code": created["case_code"],
                "patient_name": created["patient_name"],
                "injury_type": created["injury_type"],
                "final_severity": sev,
                "news2_score": created.get("news2_score"),
                "manual_assessment_required": bool(created.get("manual_assessment_required")),
                "assigned_hospital_id": hid,
                "assigned_hospital_name": hosp_names.get(hid) if hid else None,
                "status": created["status"],
                "match_reason": created.get("match_reason", ""),
            }
        )

    return {
        "ok": True,
        "incident_name": incident_name,
        "total_patients": len(inserted_cases),
        "assigned_count": assigned_count,
        "control_room_count": control_room_count,
        "by_severity": by_sev,
        "by_hospital": sorted(by_hosp.values(), key=lambda x: (-x["total"], x["hospital_name"])),
        "cases": case_summaries,
    }


class DataStore:
    """Common interface for SupabaseStore and DemoStore."""

    mode: str = "unknown"

    def signup_patient(self, email: str, password: str, full_name: str) -> dict[str, Any]:
        raise NotImplementedError

    def login(self, email: str, password: str) -> dict[str, Any]:
        raise NotImplementedError

    def get_user_from_token(self, token: str) -> dict[str, Any]:
        raise NotImplementedError

    def list_hospitals(self, user: dict[str, Any], token: str) -> list[dict[str, Any]]:
        raise NotImplementedError

    def create_hospital(self, payload: dict[str, Any], user: dict[str, Any], token: str) -> dict[str, Any]:
        raise NotImplementedError

    def update_hospital_capacity(
        self, hospital_id: str, payload: dict[str, Any], user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        raise NotImplementedError

    def update_blood(
        self, hospital_id: str, blood_group: str, units_available: int, user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        raise NotImplementedError

    def create_doctor(
        self, hospital_id: str, payload: dict[str, Any], user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        raise NotImplementedError

    def update_doctor(
        self, hospital_id: str, doctor_id: str, is_available: bool, user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        raise NotImplementedError

    def upsert_equipment(
        self, hospital_id: str, payload: dict[str, Any], user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        raise NotImplementedError

    def list_users(self, user: dict[str, Any], token: str) -> list[dict[str, Any]]:
        raise NotImplementedError

    def create_staff_user(
        self, payload: dict[str, Any], user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        raise NotImplementedError

    def update_user_role(
        self, target_user_id: str, payload: dict[str, Any], user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        raise NotImplementedError

    def list_cases(self, user: dict[str, Any], token: str) -> list[dict[str, Any]]:
        raise NotImplementedError

    def create_case(self, payload: dict[str, Any], user: dict[str, Any], token: str) -> dict[str, Any]:
        raise NotImplementedError

    def get_case_detail(self, case_id: str, user: dict[str, Any], token: str) -> dict[str, Any]:
        raise NotImplementedError

    def raise_case_severity(
        self, case_id: str, new_severity: str, reason: str, user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        raise NotImplementedError

    def match_case_hospital(
        self,
        case_id: str,
        user: dict[str, Any],
        token: str,
        *,
        osrm_base_url: str = "https://router.project-osrm.org",
        use_osrm: bool = True,
        excluded_hospital_ids: Optional[set[str]] = None,
    ) -> dict[str, Any]:
        raise NotImplementedError

    def process_expired_requests(
        self,
        user: dict[str, Any],
        token: str,
        *,
        osrm_base_url: str = "https://router.project-osrm.org",
        use_osrm: bool = True,
    ) -> list[dict[str, Any]]:
        raise NotImplementedError

    def list_requests(
        self,
        user: dict[str, Any],
        token: str,
        *,
        osrm_base_url: str = "https://router.project-osrm.org",
        use_osrm: bool = True,
    ) -> list[dict[str, Any]]:
        raise NotImplementedError

    def accept_request(
        self, request_id: str, note: str, user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        raise NotImplementedError

    def reject_request(
        self,
        request_id: str,
        note: str,
        user: dict[str, Any],
        token: str,
        *,
        osrm_base_url: str = "https://router.project-osrm.org",
        use_osrm: bool = True,
    ) -> dict[str, Any]:
        raise NotImplementedError

    def release_case(
        self, case_id: str, new_status: str, reason: str, user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        raise NotImplementedError

    def get_shadow_mode(self, user: dict[str, Any], token: str) -> dict[str, Any]:
        raise NotImplementedError

    def list_alerts(self, user: dict[str, Any], token: str, limit: int = 15) -> list[dict[str, Any]]:
        raise NotImplementedError

    def simulate_hospital_full(
        self,
        hospital_id: str,
        user: dict[str, Any],
        token: str,
        *,
        osrm_base_url: str = "https://router.project-osrm.org",
        use_osrm: bool = True,
    ) -> dict[str, Any]:
        raise NotImplementedError

    def generate_case_handover(
        self,
        case_id: str,
        user: dict[str, Any],
        token: str,
        *,
        api_key: str = "",
        model: str = "gemini-3.5-flash-lite",
        allow_remote: bool = True,
    ) -> dict[str, Any]:
        raise NotImplementedError

    def get_map_overview(self, user: dict[str, Any], token: str) -> dict[str, Any]:
        raise NotImplementedError

    def run_mass_accident(
        self,
        incident_name: str,
        lat: float,
        lng: float,
        patient_count: int,
        user: dict[str, Any],
        token: str,
    ) -> dict[str, Any]:
        raise NotImplementedError

    def clear_mass_accident_demo(self, user: dict[str, Any], token: str) -> dict[str, Any]:
        raise NotImplementedError

    def list_hospital_beds(self, hospital_id: str, user: dict[str, Any], token: str) -> dict[str, Any]:
        raise NotImplementedError

    def update_bed_status(
        self,
        hospital_id: str,
        bed_id: str,
        status: str,
        case_id: Optional[str],
        user: dict[str, Any],
        token: str,
    ) -> dict[str, Any]:
        raise NotImplementedError

    def get_patient_history(self, case_id: str, user: dict[str, Any], token: str) -> dict[str, Any]:
        raise NotImplementedError

    def add_patient_history_entry(
        self, case_id: str, payload: dict[str, Any], user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        raise NotImplementedError

    def mark_case_arrived(self, case_id: str, user: dict[str, Any], token: str) -> dict[str, Any]:
        raise NotImplementedError

    def list_nurse_notes(self, case_id: str, user: dict[str, Any], token: str) -> dict[str, Any]:
        raise NotImplementedError

    def add_nurse_note(
        self, case_id: str, payload: dict[str, Any], user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        raise NotImplementedError

    def get_discharge_summary(self, case_id: str, user: dict[str, Any], token: str) -> dict[str, Any]:
        raise NotImplementedError

    def create_discharge_summary(
        self, case_id: str, payload: dict[str, Any], user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        raise NotImplementedError

    def list_hospital_medicines(
        self, hospital_id: str, user: dict[str, Any], token: str
    ) -> list[dict[str, Any]]:
        raise NotImplementedError

    def upsert_hospital_medicines(
        self, hospital_id: str, items: list[dict[str, Any]], user: dict[str, Any], token: str
    ) -> list[dict[str, Any]]:
        raise NotImplementedError

    def get_stock_alerts(
        self, user: dict[str, Any], token: str, hospital_id: Optional[str] = None
    ) -> dict[str, Any]:
        raise NotImplementedError

    def record_audit(
        self,
        user: dict[str, Any],
        token: str,
        action: str,
        entity_type: str,
        entity_id: str = "",
        details: Optional[dict[str, Any]] = None,
    ) -> None:
        raise NotImplementedError

    def list_audit_logs(
        self,
        user: dict[str, Any],
        token: str,
        *,
        limit: int = 100,
        action_prefix: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        raise NotImplementedError

    def link_patient_to_case(
        self, patient_email: str, case_id: str, user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        raise NotImplementedError

    def get_patient_portal(self, user: dict[str, Any], token: str) -> dict[str, Any]:
        raise NotImplementedError


# =====================================================================
# 1. Real Supabase Backend (Auth + PostgREST with user JWT -> real RLS)
# =====================================================================
class SupabaseStore(DataStore):
    mode = "supabase"

    def __init__(self, settings: Settings) -> None:
        self.url = settings.supabase_url
        self.anon_key = settings.supabase_anon_key
        self.service_key = settings.supabase_service_role_key
        self.timeout = 12.0

    def _user_headers(self, token: str, prefer: Optional[str] = None) -> dict[str, str]:
        headers = {
            "apikey": self.anon_key,
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }
        if prefer:
            headers["Prefer"] = prefer
        return headers

    def _service_headers(self, prefer: Optional[str] = None) -> dict[str, str]:
        if not self.service_key or "your-supabase" in self.service_key:
            raise HTTPException(
                503,
                "SUPABASE_SERVICE_ROLE_KEY is not set in .env. Needed for super admin user creation.",
            )
        headers = {
            "apikey": self.service_key,
            "Authorization": f"Bearer {self.service_key}",
            "Content-Type": "application/json",
        }
        if prefer:
            headers["Prefer"] = prefer
        return headers

    def _handle_response(self, resp: httpx.Response, fallback_msg: str) -> Any:
        if resp.status_code >= 400:
            detail = fallback_msg
            try:
                body = resp.json()
                detail = (
                    body.get("msg")
                    or body.get("error_description")
                    or body.get("message")
                    or body.get("error")
                    or fallback_msg
                )
            except Exception:
                pass
            if resp.status_code in (401, 403):
                raise HTTPException(resp.status_code, detail)
            if resp.status_code == 404:
                raise HTTPException(404, detail)
            if resp.status_code == 409:
                raise HTTPException(409, detail)
            raise HTTPException(400 if resp.status_code < 500 else 502, detail)
        if not resp.content:
            return None
        return resp.json()

    def signup_patient(self, email: str, password: str, full_name: str) -> dict[str, Any]:
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(
                f"{self.url}/auth/v1/signup",
                headers={"apikey": self.anon_key, "Content-Type": "application/json"},
                json={"email": email, "password": password, "data": {"full_name": full_name}},
            )
            data = self._handle_response(resp, "Could not sign up. Please check email and password.")

        access_token = data.get("access_token")
        user_obj = data.get("user") or {}
        if not access_token:
            return {
                "requires_email_confirmation": True,
                "message": "Account created as Patient. Please check your email to confirm before logging in.",
                "user": {
                    "id": user_obj.get("id", ""),
                    "email": email,
                    "full_name": full_name,
                    "role": "patient",
                    "hospital_id": None,
                },
            }

        profile = self.get_user_from_token(access_token)
        return {
            "requires_email_confirmation": False,
            "access_token": access_token,
            "user": profile,
        }

    def login(self, email: str, password: str) -> dict[str, Any]:
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(
                f"{self.url}/auth/v1/token?grant_type=password",
                headers={"apikey": self.anon_key, "Content-Type": "application/json"},
                json={"email": email, "password": password},
            )
            data = self._handle_response(resp, "Invalid email or password.")
        token = data.get("access_token")
        if not token:
            raise HTTPException(401, "Login did not return an access token.")
        profile = self.get_user_from_token(token)
        return {"access_token": token, "user": profile}

    def get_user_from_token(self, token: str) -> dict[str, Any]:
        with httpx.Client(timeout=self.timeout) as client:
            user_resp = client.get(
                f"{self.url}/auth/v1/user",
                headers={"apikey": self.anon_key, "Authorization": f"Bearer {token}"},
            )
            if user_resp.status_code != 200:
                raise HTTPException(401, "Your session expired. Please log in again.")
            auth_user = user_resp.json()
            uid = auth_user.get("id")
            if not uid:
                raise HTTPException(401, "Invalid user token.")

            prof_resp = client.get(
                f"{self.url}/rest/v1/profiles",
                headers=self._user_headers(token),
                params={"id": f"eq.{uid}", "select": "id,email,full_name,role,hospital_id"},
            )
            rows = self._handle_response(prof_resp, "Could not load user profile.")
            if not rows:
                raise HTTPException(
                    403,
                    "No profile row found for this account. Make sure sql/01_schema.sql ran in Supabase.",
                )
            return rows[0]

    def list_hospitals(self, user: dict[str, Any], token: str) -> list[dict[str, Any]]:
        with httpx.Client(timeout=self.timeout) as client:
            h_resp = client.get(
                f"{self.url}/rest/v1/hospitals",
                headers=self._user_headers(token),
                params={"order": "name.asc", "select": "*"},
            )
            hospitals = self._handle_response(h_resp, "Could not load hospitals.")

            b_resp = client.get(
                f"{self.url}/rest/v1/blood_inventory",
                headers=self._user_headers(token),
                params={"order": "blood_group.asc", "select": "*"},
            )
            blood_rows = self._handle_response(b_resp, "Could not load blood inventory.")

            d_resp = client.get(
                f"{self.url}/rest/v1/doctors",
                headers=self._user_headers(token),
                params={"order": "full_name.asc", "select": "*"},
            )
            doc_rows = self._handle_response(d_resp, "Could not load doctors.")

            e_resp = client.get(
                f"{self.url}/rest/v1/equipment",
                headers=self._user_headers(token),
                params={"order": "equipment_name.asc", "select": "*"},
            )
            eq_rows = self._handle_response(e_resp, "Could not load equipment.")

        blood_by_h: dict[str, list[dict[str, Any]]] = {}
        for row in blood_rows:
            blood_by_h.setdefault(row["hospital_id"], []).append(row)
        doc_by_h: dict[str, list[dict[str, Any]]] = {}
        for row in doc_rows:
            doc_by_h.setdefault(row["hospital_id"], []).append(row)
        eq_by_h: dict[str, list[dict[str, Any]]] = {}
        for row in eq_rows:
            eq_by_h.setdefault(row["hospital_id"], []).append(row)

        for h in hospitals:
            h["blood_inventory"] = blood_by_h.get(h["id"], [])
            h["doctors"] = doc_by_h.get(h["id"], [])
            h["equipment"] = eq_by_h.get(h["id"], [])
        return hospitals

    def create_hospital(self, payload: dict[str, Any], user: dict[str, Any], token: str) -> dict[str, Any]:
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(
                f"{self.url}/rest/v1/hospitals",
                headers=self._user_headers(token, prefer="return=representation"),
                json=payload,
            )
            rows = self._handle_response(resp, "Could not create hospital.")
            created = rows[0]
            # Seed zero blood rows for all 8 blood groups so admin can update them easily
            blood_seed = [
                {"hospital_id": created["id"], "blood_group": bg, "units_available": 0}
                for bg in ("O-", "O+", "A-", "A+", "B-", "B+", "AB-", "AB+")
            ]
            client.post(
                f"{self.url}/rest/v1/blood_inventory",
                headers=self._user_headers(token),
                json=blood_seed,
            )
            created["blood_inventory"] = blood_seed
            created["doctors"] = []
            created["equipment"] = []
            return created

    def update_hospital_capacity(
        self,
        hospital_id: str,
        payload: dict[str, Any],
        user: dict[str, Any],
        token: str,
        *,
        osrm_base_url: str = "https://router.project-osrm.org",
        use_osrm: bool = True,
    ) -> dict[str, Any]:
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.patch(
                f"{self.url}/rest/v1/hospitals",
                headers=self._user_headers(token, prefer="return=representation"),
                params={"id": f"eq.{hospital_id}"},
                json=payload,
            )
            rows = self._handle_response(resp, "Could not update hospital capacity.")
            if not rows:
                raise HTTPException(404, "Hospital not found or access denied.")
            updated_hosp = rows[0]

        rerouted = []
        if (
            int(updated_hosp.get("icu_beds_available") or 0) == 0
            or int(updated_hosp.get("trauma_beds_available") or 0) == 0
        ):
            rerouted = self._reroute_cases_from_hospital(
                hospital_id,
                updated_hosp["name"],
                user,
                token,
                osrm_base_url=osrm_base_url,
                use_osrm=use_osrm,
                include_accepted=False,
                icu_full=(int(updated_hosp.get("icu_beds_available") or 0) == 0),
                trauma_full=(int(updated_hosp.get("trauma_beds_available") or 0) == 0),
            )
        updated_hosp["rerouted_cases"] = rerouted
        return updated_hosp

    def update_blood(
        self, hospital_id: str, blood_group: str, units_available: int, user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(
                f"{self.url}/rest/v1/blood_inventory",
                headers=self._user_headers(
                    token, prefer="resolution=merge-duplicates,return=representation"
                ),
                params={"on_conflict": "hospital_id,blood_group"},
                json={
                    "hospital_id": hospital_id,
                    "blood_group": blood_group,
                    "units_available": units_available,
                },
            )
            rows = self._handle_response(resp, "Could not update blood stock.")
            return rows[0]

    def create_doctor(
        self, hospital_id: str, payload: dict[str, Any], user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        body = {**payload, "hospital_id": hospital_id}
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(
                f"{self.url}/rest/v1/doctors",
                headers=self._user_headers(token, prefer="return=representation"),
                json=body,
            )
            rows = self._handle_response(resp, "Could not add doctor.")
            return rows[0]

    def update_doctor(
        self, hospital_id: str, doctor_id: str, is_available: bool, user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.patch(
                f"{self.url}/rest/v1/doctors",
                headers=self._user_headers(token, prefer="return=representation"),
                params={"id": f"eq.{doctor_id}", "hospital_id": f"eq.{hospital_id}"},
                json={"is_available": is_available},
            )
            rows = self._handle_response(resp, "Could not update doctor availability.")
            if not rows:
                raise HTTPException(404, "Doctor not found in this hospital.")
            return rows[0]

    def upsert_equipment(
        self, hospital_id: str, payload: dict[str, Any], user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        body = {**payload, "hospital_id": hospital_id}
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(
                f"{self.url}/rest/v1/equipment",
                headers=self._user_headers(
                    token, prefer="resolution=merge-duplicates,return=representation"
                ),
                params={"on_conflict": "hospital_id,equipment_name"},
                json=body,
            )
            rows = self._handle_response(resp, "Could not update equipment.")
            return rows[0]

    def list_users(self, user: dict[str, Any], token: str) -> list[dict[str, Any]]:
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.get(
                f"{self.url}/rest/v1/profiles",
                headers=self._user_headers(token),
                params={
                    "order": "created_at.desc",
                    "select": "id,email,full_name,role,hospital_id,created_at",
                },
            )
            return self._handle_response(resp, "Could not load users.")

    def create_staff_user(
        self, payload: dict[str, Any], user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        with httpx.Client(timeout=self.timeout) as client:
            auth_resp = client.post(
                f"{self.url}/auth/v1/admin/users",
                headers=self._service_headers(),
                json={
                    "email": payload["email"],
                    "password": payload["password"],
                    "email_confirm": True,
                    "user_metadata": {"full_name": payload["full_name"]},
                },
            )
            created_auth = self._handle_response(auth_resp, "Could not create staff user.")
            new_uid = created_auth["id"]

            # Update role and hospital_id using caller's super_admin JWT (RLS allows super_admin)
            prof_resp = client.patch(
                f"{self.url}/rest/v1/profiles",
                headers=self._user_headers(token, prefer="return=representation"),
                params={"id": f"eq.{new_uid}"},
                json={
                    "full_name": payload["full_name"],
                    "role": payload["role"],
                    "hospital_id": payload.get("hospital_id"),
                },
            )
            rows = self._handle_response(prof_resp, "User created but role assignment failed.")
            return rows[0]

    def update_user_role(
        self, target_user_id: str, payload: dict[str, Any], user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        update_data: dict[str, Any] = {
            "role": payload["role"],
            "hospital_id": payload.get("hospital_id"),
        }
        if payload.get("full_name"):
            update_data["full_name"] = payload["full_name"]
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.patch(
                f"{self.url}/rest/v1/profiles",
                headers=self._user_headers(token, prefer="return=representation"),
                params={"id": f"eq.{target_user_id}"},
                json=update_data,
            )
            rows = self._handle_response(resp, "Could not update user role.")
            if not rows:
                raise HTTPException(404, "User not found.")
            return rows[0]

    def list_cases(self, user: dict[str, Any], token: str) -> list[dict[str, Any]]:
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.get(
                f"{self.url}/rest/v1/emergency_cases",
                headers=self._user_headers(token),
                params={"order": "created_at.desc", "select": "*"},
            )
            return self._handle_response(resp, "Could not load emergency cases.")

    def create_case(self, payload: dict[str, Any], user: dict[str, Any], token: str) -> dict[str, Any]:
        case_code = f"CLN-{secrets.token_hex(3).upper()}"
        triage = calculate_news2(
            age=payload["age"],
            is_pregnant=payload.get("is_pregnant", False),
            respiratory_rate=payload.get("respiratory_rate"),
            spo2=payload.get("spo2"),
            on_oxygen=payload.get("on_oxygen"),
            systolic_bp=payload.get("systolic_bp"),
            heart_rate=payload.get("heart_rate"),
            consciousness=payload.get("consciousness"),
            temperature_c=payload.get("temperature_c"),
        )
        record = {
            **payload,
            "case_code": case_code,
            "created_by": user["id"],
            "news2_score": triage["news2_score"],
            "calculated_severity": triage["calculated_severity"],
            "final_severity": triage["calculated_severity"],
            "manual_assessment_required": triage["manual_assessment_required"],
            "status": "created",
        }
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(
                f"{self.url}/rest/v1/emergency_cases",
                headers=self._user_headers(token, prefer="return=representation"),
                json=record,
            )
            rows = self._handle_response(resp, "Could not create emergency case.")
            created = rows[0]

            missing = triage["missing_vitals"]
            vitals_note = (
                "All 7 NEWS2 vitals recorded."
                if not missing
                else f"Missing vitals ({len(missing)}/7): {', '.join(missing)}."
            )
            triage_status = (
                "error"
                if triage["calculated_severity"] == "high"
                else "warn"
                if triage["calculated_severity"] == "medium"
                else "ok"
            )
            ev_resp = client.post(
                f"{self.url}/rest/v1/case_events",
                headers=self._user_headers(token, prefer="return=representation"),
                json=[
                    {
                        "case_id": created["id"],
                        "hospital_id": None,
                        "step_name": "INTAKE",
                        "status": "warn" if missing else "ok",
                        "message": (
                            f"Ambulance intake created for {created['patient_name']} "
                            f"({created['injury_type']}). {vitals_note}"
                        ),
                        "actor_id": user["id"],
                    },
                    {
                        "case_id": created["id"],
                        "hospital_id": None,
                        "step_name": "TRIAGE",
                        "status": triage_status,
                        "message": triage["summary"],
                        "actor_id": user["id"],
                    },
                ],
            )
            events = self._handle_response(ev_resp, "Case created but timeline log failed.")
            return {"case": created, "triage": triage, "events": events}

    def get_case_detail(self, case_id: str, user: dict[str, Any], token: str) -> dict[str, Any]:
        with httpx.Client(timeout=self.timeout) as client:
            c_resp = client.get(
                f"{self.url}/rest/v1/emergency_cases",
                headers=self._user_headers(token),
                params={"id": f"eq.{case_id}", "select": "*"},
            )
            rows = self._handle_response(c_resp, "Could not load case.")
            if not rows:
                raise HTTPException(404, "Emergency case not found or access denied.")
            case = rows[0]
            e_resp = client.get(
                f"{self.url}/rest/v1/case_events",
                headers=self._user_headers(token),
                params={"case_id": f"eq.{case_id}", "order": "created_at.desc", "select": "*"},
            )
            events = self._handle_response(e_resp, "Could not load case timeline.")
            r_resp = client.get(
                f"{self.url}/rest/v1/hospital_requests",
                headers=self._user_headers(token),
                params={"case_id": f"eq.{case_id}", "order": "created_at.desc", "select": "*"},
            )
            requests_rows = (
                self._handle_response(r_resp, "Could not load hospital requests.")
                if r_resp.status_code < 400
                else []
            )
            triage = calculate_news2(
                age=case["age"],
                is_pregnant=bool(case.get("is_pregnant")),
                respiratory_rate=case.get("respiratory_rate"),
                spo2=case.get("spo2"),
                on_oxygen=case.get("on_oxygen"),
                systolic_bp=case.get("systolic_bp"),
                heart_rate=case.get("heart_rate"),
                consciousness=case.get("consciousness"),
                temperature_c=float(case["temperature_c"])
                if case.get("temperature_c") is not None
                else None,
            )
            return {
                "case": case,
                "triage": triage,
                "allergy_info": extract_allergy_warning(case.get("allergies")),
                "events": events,
                "requests": requests_rows,
            }

    def raise_case_severity(
        self, case_id: str, new_severity: str, reason: str, user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        detail = self.get_case_detail(case_id, user, token)
        case = detail["case"]
        old_sev = case.get("final_severity", "low")
        calc_sev = case.get("calculated_severity", old_sev)
        allowed, err_msg = can_raise_severity(old_sev, calc_sev, new_severity)
        if not allowed:
            raise HTTPException(400, err_msg)

        with httpx.Client(timeout=self.timeout) as client:
            upd_resp = client.patch(
                f"{self.url}/rest/v1/emergency_cases",
                headers=self._user_headers(token, prefer="return=representation"),
                params={"id": f"eq.{case_id}"},
                json={"final_severity": new_severity, "severity_override_reason": reason},
            )
            rows = self._handle_response(upd_resp, "Could not raise case severity.")
            if not rows:
                raise HTTPException(403, "You do not have permission to update this case.")

            client.post(
                f"{self.url}/rest/v1/case_events",
                headers=self._user_headers(token),
                json={
                    "case_id": case_id,
                    "hospital_id": rows[0].get("assigned_hospital_id"),
                    "step_name": "TRIAGE_OVERRIDE",
                    "status": "error" if new_severity == "high" else "warn",
                    "message": (
                        f"Severity raised from {old_sev.upper()} to {new_severity.upper()} "
                        f"by {user.get('full_name') or user['email']}: {reason}"
                    ),
                    "actor_id": user["id"],
                },
            )
        return self.get_case_detail(case_id, user, token)

    def _system_failover_headers(self, token: str, prefer: Optional[str] = None) -> dict[str, str]:
        if self.service_key and "your-supabase" not in self.service_key:
            return self._service_headers(prefer=prefer)
        return self._user_headers(token, prefer=prefer)

    def match_case_hospital(
        self,
        case_id: str,
        user: dict[str, Any],
        token: str,
        *,
        osrm_base_url: str = "https://router.project-osrm.org",
        use_osrm: bool = True,
        excluded_hospital_ids: Optional[set[str]] = None,
        use_system_headers: bool = False,
    ) -> dict[str, Any]:
        hdr_fn = (
            (lambda pref=None: self._system_failover_headers(token, prefer=pref))
            if use_system_headers
            else (lambda pref=None: self._user_headers(token, prefer=pref))
        )

        with httpx.Client(timeout=self.timeout) as client:
            c_resp = client.get(
                f"{self.url}/rest/v1/emergency_cases",
                headers=hdr_fn(),
                params={"id": f"eq.{case_id}", "select": "*"},
            )
            c_rows = self._handle_response(c_resp, "Could not load case.")
            if not c_rows:
                raise HTTPException(404, "Emergency case not found or access denied.")
            case = c_rows[0]

            h_resp = client.get(
                f"{self.url}/rest/v1/hospitals",
                headers=hdr_fn(),
                params={"order": "name.asc", "select": "*"},
            )
            hospitals = self._handle_response(h_resp, "Could not load hospitals.")
            b_rows = self._handle_response(
                client.get(f"{self.url}/rest/v1/blood_inventory", headers=hdr_fn(), params={"select": "*"}),
                "Could not load blood inventory.",
            )
            d_rows = self._handle_response(
                client.get(f"{self.url}/rest/v1/doctors", headers=hdr_fn(), params={"select": "*"}),
                "Could not load doctors.",
            )
            for h in hospitals:
                h["blood_inventory"] = [b for b in b_rows if b["hospital_id"] == h["id"]]
                h["doctors"] = [d for d in d_rows if d["hospital_id"] == h["id"]]

            result = match_hospitals(
                case,
                hospitals,
                osrm_base_url=osrm_base_url,
                use_osrm=use_osrm,
                excluded_hospital_ids=excluded_hospital_ids,
            )

            # Cancel any previous still-pending requests for this case
            client.patch(
                f"{self.url}/rest/v1/hospital_requests",
                headers=hdr_fn(),
                params={"case_id": f"eq.{case_id}", "status": "eq.pending"},
                json={"status": "cancelled"},
            )

            created_req = None
            if result["matched"] and result["recommended"]:
                best = result["recommended"]
                patch_data = {
                    "assigned_hospital_id": best["hospital_id"],
                    "match_reason": best["match_reason"],
                    "travel_minutes": best["travel_minutes"],
                    "travel_is_estimate": best["travel_is_estimate"],
                    "status": "awaiting_hospital",
                }
                target_hid = best["hospital_id"]
                expires_at = (utc_now() + timedelta(seconds=REQUEST_TIMEOUT_SECONDS)).isoformat()
                req_resp = client.post(
                    f"{self.url}/rest/v1/hospital_requests",
                    headers=hdr_fn("return=representation"),
                    json={
                        "case_id": case_id,
                        "hospital_id": best["hospital_id"],
                        "status": "pending",
                        "match_reason": best["match_reason"],
                        "expires_at": expires_at,
                    },
                )
                req_rows = self._handle_response(req_resp, "Could not create hospital request.")
                created_req = req_rows[0] if req_rows else None
            else:
                patch_data = {
                    "assigned_hospital_id": None,
                    "match_reason": result["control_room_message"],
                    "travel_minutes": None,
                    "travel_is_estimate": False,
                    "status": "manual_control_room",
                }
                target_hid = None

            upd_resp = client.patch(
                f"{self.url}/rest/v1/emergency_cases",
                headers=hdr_fn("return=representation"),
                params={"id": f"eq.{case_id}"},
                json=patch_data,
            )
            self._handle_response(upd_resp, "Could not save hospital match result.")

            ev_rows = [
                {
                    "case_id": case_id,
                    "hospital_id": target_hid,
                    "step_name": chk["step_name"],
                    "status": chk["status"],
                    "message": chk["message"],
                    "actor_id": user["id"],
                }
                for chk in result["checks"]
            ]
            if created_req and result["recommended"]:
                ev_rows.append(
                    {
                        "case_id": case_id,
                        "hospital_id": target_hid,
                        "step_name": "REQUEST",
                        "status": "info",
                        "message": f"Request sent to {result['recommended']['hospital_name']} (2-minute reply window).",
                        "actor_id": user["id"],
                    }
                )
            client.post(f"{self.url}/rest/v1/case_events", headers=hdr_fn(), json=ev_rows)

        if use_system_headers and user["role"] in ("doctor", "hospital_admin"):
            return {"ok": True, "match": result, "next_request": created_req}
        updated = self.get_case_detail(case_id, user, token)
        updated["match"] = result
        return updated

    def process_expired_requests(
        self,
        user: dict[str, Any],
        token: str,
        *,
        osrm_base_url: str = "https://router.project-osrm.org",
        use_osrm: bool = True,
    ) -> list[dict[str, Any]]:
        hdr = self._system_failover_headers(token)
        now_iso = utc_now_iso()
        escalated: list[dict[str, Any]] = []
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.get(
                f"{self.url}/rest/v1/hospital_requests",
                headers=hdr,
                params={"status": "eq.pending", "expires_at": f"lte.{now_iso}", "select": "*"},
            )
            if resp.status_code >= 400:
                return []
            expired = resp.json() or []
            for req in expired:
                client.patch(
                    f"{self.url}/rest/v1/hospital_requests",
                    headers=hdr,
                    params={"id": f"eq.{req['id']}", "status": "eq.pending"},
                    json={"status": "timed_out", "decision_note": "No reply within 2 minutes"},
                )
                client.post(
                    f"{self.url}/rest/v1/case_events",
                    headers=hdr,
                    json={
                        "case_id": req["case_id"],
                        "hospital_id": req["hospital_id"],
                        "step_name": "TIMEOUT",
                        "status": "warn",
                        "message": "No hospital reply within 2 minutes — asking next qualifying hospital.",
                        "actor_id": user["id"],
                    },
                )
                all_r = client.get(
                    f"{self.url}/rest/v1/hospital_requests",
                    headers=hdr,
                    params={"case_id": f"eq.{req['case_id']}", "select": "hospital_id,status"},
                ).json() or []
                tried = {
                    r["hospital_id"]
                    for r in all_r
                    if r.get("status") in ("rejected", "timed_out", "rerouted")
                }
                tried.add(req["hospital_id"])
                res = self.match_case_hospital(
                    req["case_id"],
                    user,
                    token,
                    osrm_base_url=osrm_base_url,
                    use_osrm=use_osrm,
                    excluded_hospital_ids=tried,
                    use_system_headers=True,
                )
                escalated.append({"timed_out_request_id": req["id"], "case_id": req["case_id"], "result": res})
        return escalated

    def list_requests(
        self,
        user: dict[str, Any],
        token: str,
        *,
        osrm_base_url: str = "https://router.project-osrm.org",
        use_osrm: bool = True,
    ) -> list[dict[str, Any]]:
        self.process_expired_requests(user, token, osrm_base_url=osrm_base_url, use_osrm=use_osrm)
        with httpx.Client(timeout=self.timeout) as client:
            r_resp = client.get(
                f"{self.url}/rest/v1/hospital_requests",
                headers=self._user_headers(token),
                params={"order": "created_at.desc", "select": "*"},
            )
            reqs = self._handle_response(r_resp, "Could not load hospital requests.")
            c_rows = self._handle_response(
                client.get(f"{self.url}/rest/v1/emergency_cases", headers=self._user_headers(token), params={"select": "id,case_code,patient_name,age,injury_type,final_severity,blood_group,needs_blood,status"}),
                "Could not load cases.",
            )
            h_rows = self._handle_response(
                client.get(f"{self.url}/rest/v1/hospitals", headers=self._user_headers(token), params={"select": "id,name,area"}),
                "Could not load hospitals.",
            )
        c_map = {c["id"]: c for c in c_rows}
        h_map = {h["id"]: h for h in h_rows}
        for r in reqs:
            c = c_map.get(r["case_id"], {})
            h = h_map.get(r["hospital_id"], {})
            r["case_code"] = c.get("case_code", "")
            r["patient_name"] = c.get("patient_name", "")
            r["age"] = c.get("age")
            r["injury_type"] = c.get("injury_type", "")
            r["final_severity"] = c.get("final_severity", "")
            r["blood_group"] = c.get("blood_group", "")
            r["needs_blood"] = c.get("needs_blood", False)
            r["case_status"] = c.get("status", "")
            r["hospital_name"] = h.get("name", "")
        return reqs

    def accept_request(
        self, request_id: str, note: str, user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(
                f"{self.url}/rest/v1/rpc/accept_hospital_request_atomic",
                headers=self._user_headers(token),
                json={"p_request_id": request_id, "p_decision_note": note},
            )
            if resp.status_code >= 400:
                msg = "Could not accept request."
                try:
                    msg = resp.json().get("message") or resp.json().get("detail") or msg
                except Exception:
                    pass
                low = msg.lower()
                if "only accept requests sent to your own hospital" in low or "only doctor" in low:
                    raise HTTPException(403, msg)
                if "not found" in low:
                    raise HTTPException(404, msg)
                raise HTTPException(409, msg)
            return resp.json()

    def reject_request(
        self,
        request_id: str,
        note: str,
        user: dict[str, Any],
        token: str,
        *,
        osrm_base_url: str = "https://router.project-osrm.org",
        use_osrm: bool = True,
    ) -> dict[str, Any]:
        with httpx.Client(timeout=self.timeout) as client:
            r_resp = client.get(
                f"{self.url}/rest/v1/hospital_requests",
                headers=self._user_headers(token),
                params={"id": f"eq.{request_id}", "select": "*"},
            )
            rows = self._handle_response(r_resp, "Could not load request.")
            if not rows:
                raise HTTPException(404, "Hospital request not found or access denied.")
            req = rows[0]
            if user["role"] in ("doctor", "hospital_admin") and req["hospital_id"] != user.get("hospital_id"):
                raise HTTPException(403, "You can only reject requests sent to your own hospital.")
            if req["status"] != "pending":
                raise HTTPException(409, f"Request is already {req['status']}.")

            upd = client.patch(
                f"{self.url}/rest/v1/hospital_requests",
                headers=self._user_headers(token, prefer="return=representation"),
                params={"id": f"eq.{request_id}", "status": "eq.pending"},
                json={"status": "rejected", "decision_note": note, "decided_by": user["id"]},
            )
            upd_rows = self._handle_response(upd, "Could not reject request.")
            if not upd_rows:
                raise HTTPException(409, "Request was already handled.")

            client.post(
                f"{self.url}/rest/v1/case_events",
                headers=self._user_headers(token),
                json={
                    "case_id": req["case_id"],
                    "hospital_id": req["hospital_id"],
                    "step_name": "DOCTOR_DECISION",
                    "status": "warn",
                    "message": (
                        f"Request rejected by {user.get('full_name') or user['email']}"
                        + (f": {note}" if note else "")
                        + ". Asking next qualifying hospital."
                    ),
                    "actor_id": user["id"],
                },
            )

            hdr = self._system_failover_headers(token)
            all_r = client.get(
                f"{self.url}/rest/v1/hospital_requests",
                headers=hdr,
                params={"case_id": f"eq.{req['case_id']}", "select": "hospital_id,status"},
            ).json() or []
            tried = {
                r["hospital_id"]
                for r in all_r
                if r.get("status") in ("rejected", "timed_out", "rerouted")
            }
            tried.add(req["hospital_id"])

        failover = self.match_case_hospital(
            req["case_id"],
            user,
            token,
            osrm_base_url=osrm_base_url,
            use_osrm=use_osrm,
            excluded_hospital_ids=tried,
            use_system_headers=True,
        )
        return {"ok": True, "rejected_request_id": request_id, "failover": failover}

    def release_case(
        self, case_id: str, new_status: str, reason: str, user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(
                f"{self.url}/rest/v1/rpc/release_case_resources_atomic",
                headers=self._user_headers(token),
                json={"p_case_id": case_id, "p_new_case_status": new_status, "p_reason": reason},
            )
            if resp.status_code >= 400:
                msg = "Could not release case resources."
                try:
                    msg = resp.json().get("message") or resp.json().get("detail") or msg
                except Exception:
                    pass
                low = msg.lower()
                if "access denied" in low or "own hospital" in low or "only doctor" in low:
                    raise HTTPException(403, msg)
                if "not found" in low:
                    raise HTTPException(404, msg)
                raise HTTPException(400, msg)
            return resp.json()

    def get_shadow_mode(self, user: dict[str, Any], token: str) -> dict[str, Any]:
        hdr = self._system_failover_headers(token)
        with httpx.Client(timeout=self.timeout) as client:
            hospitals = self._handle_response(
                client.get(
                    f"{self.url}/rest/v1/hospitals",
                    headers=self._user_headers(token),
                    params={"order": "name.asc", "select": "id,name,area,is_active,icu_beds_available,icu_beds_total"},
                ),
                "Could not load hospitals for Shadow Mode.",
            )
            cases = self._handle_response(
                client.get(
                    f"{self.url}/rest/v1/emergency_cases",
                    headers=hdr,
                    params={"select": "id,assigned_hospital_id,status,final_severity"},
                ),
                "Could not load incoming critical counts.",
            )
        return compute_shadow_mode(hospitals, cases)

    def list_alerts(self, user: dict[str, Any], token: str, limit: int = 15) -> list[dict[str, Any]]:
        with httpx.Client(timeout=self.timeout) as client:
            e_resp = client.get(
                f"{self.url}/rest/v1/case_events",
                headers=self._user_headers(token),
                params={
                    "step_name": "in.(REROUTE_ALERT,TIMEOUT,DOCTOR_DECISION,ROUTING)",
                    "status": "in.(warn,error)",
                    "order": "created_at.desc",
                    "limit": str(limit),
                    "select": "*",
                },
            )
            events = self._handle_response(e_resp, "Could not load alerts.")
            c_rows = self._handle_response(
                client.get(
                    f"{self.url}/rest/v1/emergency_cases",
                    headers=self._user_headers(token),
                    params={"select": "id,case_code,patient_name,status,assigned_hospital_id"},
                ),
                "Could not load cases.",
            )
        c_map = {c["id"]: c for c in c_rows}
        for ev in events:
            c = c_map.get(ev["case_id"], {})
            ev["case_code"] = c.get("case_code", "")
            ev["patient_name"] = c.get("patient_name", "")
            ev["case_status"] = c.get("status", "")
        return events

    def _reroute_cases_from_hospital(
        self,
        hospital_id: str,
        hospital_name: str,
        user: dict[str, Any],
        token: str,
        *,
        osrm_base_url: str,
        use_osrm: bool,
        include_accepted: bool,
        icu_full: bool,
        trauma_full: bool,
    ) -> list[dict[str, Any]]:
        hdr = self._system_failover_headers(token)
        rerouted_summary: list[dict[str, Any]] = []
        target_statuses = {"awaiting_hospital", "accepted", "en_route"} if include_accepted else {"awaiting_hospital"}

        with httpx.Client(timeout=self.timeout) as client:
            cases = self._handle_response(
                client.get(
                    f"{self.url}/rest/v1/emergency_cases",
                    headers=hdr,
                    params={"assigned_hospital_id": f"eq.{hospital_id}", "select": "*"},
                ),
                "Could not inspect assigned cases.",
            )

            for c in cases:
                if c.get("status") not in target_statuses:
                    continue
                needs_icu = (c.get("final_severity") or "").lower() == "high"
                if needs_icu and not icu_full:
                    continue
                if not needs_icu and not trauma_full:
                    continue

                # Release any accepted blood/doctor reservation on the full hospital (keep beds at 0!)
                reqs = self._handle_response(
                    client.get(
                        f"{self.url}/rest/v1/hospital_requests",
                        headers=hdr,
                        params={"case_id": f"eq.{c['id']}", "select": "*"},
                    ),
                    "Could not inspect case requests.",
                )
                tried = {hospital_id}
                for r in reqs:
                    if r.get("status") in ("rejected", "timed_out", "rerouted"):
                        tried.add(r["hospital_id"])
                    if r["hospital_id"] == hospital_id and r["status"] in ("pending", "accepted"):
                        if r["status"] == "accepted":
                            if r.get("doctor_id_reserved"):
                                client.patch(
                                    f"{self.url}/rest/v1/doctors",
                                    headers=hdr,
                                    params={"id": f"eq.{r['doctor_id_reserved']}"},
                                    json={"is_available": True},
                                )
                            if int(r.get("blood_units_reserved") or 0) > 0 and r.get("blood_group_reserved"):
                                b_rows = client.get(
                                    f"{self.url}/rest/v1/blood_inventory",
                                    headers=hdr,
                                    params={
                                        "hospital_id": f"eq.{hospital_id}",
                                        "blood_group": f"eq.{r['blood_group_reserved']}",
                                        "select": "id,units_available",
                                    },
                                ).json() or []
                                if b_rows:
                                    client.patch(
                                        f"{self.url}/rest/v1/blood_inventory",
                                        headers=hdr,
                                        params={"id": f"eq.{b_rows[0]['id']}"},
                                        json={
                                            "units_available": int(b_rows[0]["units_available"])
                                            + int(r["blood_units_reserved"])
                                        },
                                    )
                        client.patch(
                            f"{self.url}/rest/v1/hospital_requests",
                            headers=hdr,
                            params={"id": f"eq.{r['id']}"},
                            json={
                                "status": "rerouted",
                                "decision_note": f"{hospital_name} became full — auto re-routed",
                            },
                        )

                client.post(
                    f"{self.url}/rest/v1/case_events",
                    headers=hdr,
                    json={
                        "case_id": c["id"],
                        "hospital_id": hospital_id,
                        "step_name": "REROUTE_ALERT",
                        "status": "warn",
                        "message": (
                            f"ALERT: {hospital_name} became full! Released old booking for "
                            f"{c['case_code']} ({c['patient_name']}) and switching to next qualifying hospital."
                        ),
                        "actor_id": user["id"],
                    },
                )

                failover = self.match_case_hospital(
                    c["id"],
                    user,
                    token,
                    osrm_base_url=osrm_base_url,
                    use_osrm=use_osrm,
                    excluded_hospital_ids=tried,
                    use_system_headers=True,
                )
                match_info = failover.get("match") or {}
                rec = match_info.get("recommended")
                rerouted_summary.append(
                    {
                        "case_id": c["id"],
                        "case_code": c["case_code"],
                        "patient_name": c["patient_name"],
                        "new_hospital_id": rec["hospital_id"] if rec else None,
                        "new_hospital_name": rec["hospital_name"] if rec else None,
                        "control_room_alert": bool(match_info.get("control_room_alert")),
                    }
                )
        return rerouted_summary

    def simulate_hospital_full(
        self,
        hospital_id: str,
        user: dict[str, Any],
        token: str,
        *,
        osrm_base_url: str = "https://router.project-osrm.org",
        use_osrm: bool = True,
    ) -> dict[str, Any]:
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.patch(
                f"{self.url}/rest/v1/hospitals",
                headers=self._user_headers(token, prefer="return=representation"),
                params={"id": f"eq.{hospital_id}"},
                json={"icu_beds_available": 0, "trauma_beds_available": 0},
            )
            rows = self._handle_response(resp, "Could not mark hospital full.")
            if not rows:
                raise HTTPException(404, "Hospital not found or access denied.")
            hosp = rows[0]

        rerouted = self._reroute_cases_from_hospital(
            hospital_id,
            hosp["name"],
            user,
            token,
            osrm_base_url=osrm_base_url,
            use_osrm=use_osrm,
            include_accepted=True,
            icu_full=True,
            trauma_full=True,
        )
        return {
            "ok": True,
            "hospital_id": hospital_id,
            "hospital_name": hosp["name"],
            "rerouted_count": len(rerouted),
            "rerouted_cases": rerouted,
        }

    def generate_case_handover(
        self,
        case_id: str,
        user: dict[str, Any],
        token: str,
        *,
        api_key: str = "",
        model: str = "gemini-3.5-flash-lite",
        allow_remote: bool = True,
    ) -> dict[str, Any]:
        detail = self.get_case_detail(case_id, user, token)
        case = detail["case"]
        handover = generate_handover_draft(
            case,
            api_key=api_key,
            model=model,
            allow_remote=allow_remote,
        )
        with httpx.Client(timeout=self.timeout) as client:
            upd = client.patch(
                f"{self.url}/rest/v1/emergency_cases",
                headers=self._user_headers(token, prefer="return=representation"),
                params={"id": f"eq.{case_id}"},
                json={
                    "ai_handover_draft": handover["draft"],
                    "ai_is_fallback": handover["is_fallback"],
                },
            )
            self._handle_response(upd, "Could not save handover draft.")
            client.post(
                f"{self.url}/rest/v1/case_events",
                headers=self._user_headers(token),
                json={
                    "case_id": case_id,
                    "hospital_id": case.get("assigned_hospital_id"),
                    "step_name": "HANDOVER_DRAFT",
                    "status": "info" if not handover["is_fallback"] else "warn",
                    "message": (
                        f"Generated handover summary ({handover['label']}; model: {handover['model_used']})."
                    ),
                    "actor_id": user["id"],
                },
            )
        updated = self.get_case_detail(case_id, user, token)
        updated["handover"] = handover
        return updated

    def get_map_overview(self, user: dict[str, Any], token: str) -> dict[str, Any]:
        hospitals = self.list_hospitals(user, token)
        cases = self.list_cases(user, token)
        shadow = self.get_shadow_mode(user, token)
        alerts = self.list_alerts(user, token, limit=12)

        shadow_by_h = {h["hospital_id"]: h for h in shadow["hospitals"]}
        hosp_by_id = {h["id"]: h for h in hospitals}

        map_hospitals = []
        for h in hospitals:
            sm = shadow_by_h.get(h["id"], {})
            map_hospitals.append(
                {
                    "id": h["id"],
                    "name": h["name"],
                    "area": h["area"],
                    "phone": h["phone"],
                    "lat": h["lat"],
                    "lng": h["lng"],
                    "icu_beds_available": h["icu_beds_available"],
                    "icu_beds_total": h["icu_beds_total"],
                    "trauma_beds_available": h["trauma_beds_available"],
                    "trauma_beds_total": h["trauma_beds_total"],
                    "operating_rooms_available": h["operating_rooms_available"],
                    "ventilators_available": h["ventilators_available"],
                    "shadow_level": sm.get("level", "normal"),
                    "incoming_critical_cases": sm.get("incoming_critical_cases", 0),
                }
            )

        active_statuses = {"awaiting_hospital", "accepted", "en_route", "manual_control_room"}
        map_cases = []
        for c in cases:
            if c.get("status") not in active_statuses:
                continue
            target = hosp_by_id.get(c.get("assigned_hospital_id"))
            map_cases.append(
                {
                    "id": c["id"],
                    "case_code": c["case_code"],
                    "patient_name": c["patient_name"],
                    "injury_type": c["injury_type"],
                    "final_severity": c["final_severity"],
                    "status": c["status"],
                    "pickup_address": c["pickup_address"],
                    "pickup_lat": c["pickup_lat"],
                    "pickup_lng": c["pickup_lng"],
                    "assigned_hospital_id": c.get("assigned_hospital_id"),
                    "assigned_hospital_name": target["name"] if target else None,
                    "hospital_lat": target["lat"] if target else None,
                    "hospital_lng": target["lng"] if target else None,
                    "travel_minutes": c.get("travel_minutes"),
                    "travel_is_estimate": c.get("travel_is_estimate", True),
                    "match_reason": c.get("match_reason", ""),
                }
            )

        return {
            "hospitals": map_hospitals,
            "active_cases": map_cases,
            "alerts": alerts,
            "shadow_mode": shadow,
        }

    def run_mass_accident(
        self,
        incident_name: str,
        lat: float,
        lng: float,
        patient_count: int,
        user: dict[str, Any],
        token: str,
    ) -> dict[str, Any]:
        hospitals = self.list_hospitals(user, token)
        plan = build_mass_accident_plan(
            incident_name=incident_name,
            lat=lat,
            lng=lng,
            hospitals=hospitals,
            patient_count=patient_count,
            use_osrm=False,
        )

        batch_tag = secrets.token_hex(2).upper()
        expires_at = (utc_now() + timedelta(seconds=REQUEST_TIMEOUT_SECONDS)).isoformat()
        case_rows = []
        for item in plan:
            p = item["payload"]
            tr = item["triage"]
            mt = item["match"]
            rec = mt.get("recommended")
            case_rows.append(
                {
                    **p,
                    "case_code": f"CLN-MC-{batch_tag}-{item['priority_order']:02d}",
                    "created_by": user["id"],
                    "news2_score": tr["news2_score"],
                    "calculated_severity": tr["calculated_severity"],
                    "final_severity": tr["calculated_severity"],
                    "manual_assessment_required": tr["manual_assessment_required"],
                    "assigned_hospital_id": rec["hospital_id"] if rec else None,
                    "match_reason": rec["match_reason"] if rec else mt["control_room_message"],
                    "travel_minutes": rec["travel_minutes"] if rec else None,
                    "travel_is_estimate": rec["travel_is_estimate"] if rec else False,
                    "status": "awaiting_hospital" if rec else "manual_control_room",
                }
            )

        with httpx.Client(timeout=20.0) as client:
            c_resp = client.post(
                f"{self.url}/rest/v1/emergency_cases",
                headers=self._user_headers(token, prefer="return=representation"),
                json=case_rows,
            )
            inserted_cases = self._handle_response(c_resp, "Could not save mass accident cases.")

            req_rows = []
            ev_rows = []
            for created, item in zip(inserted_cases, plan):
                rec = item["match"].get("recommended")
                if rec:
                    req_rows.append(
                        {
                            "case_id": created["id"],
                            "hospital_id": rec["hospital_id"],
                            "status": "pending",
                            "match_reason": rec["match_reason"],
                            "expires_at": expires_at,
                        }
                    )
                ev_rows.append(
                    {
                        "case_id": created["id"],
                        "hospital_id": rec["hospital_id"] if rec else None,
                        "step_name": "TRIAGE",
                        "status": "error" if created["final_severity"] == "high" else "warn" if created["final_severity"] == "medium" else "ok",
                        "message": f"[Mass Accident #{item['priority_order']}] {item['triage']['summary']}",
                        "actor_id": user["id"],
                    }
                )
                ev_rows.append(
                    {
                        "case_id": created["id"],
                        "hospital_id": rec["hospital_id"] if rec else None,
                        "step_name": "ROUTING",
                        "status": "ok" if rec else "error",
                        "message": (
                            f"[Mass Accident #{item['priority_order']}] Routed to {rec['hospital_name']} — {rec['match_reason']}"
                            if rec
                            else item["match"]["control_room_message"]
                        ),
                        "actor_id": user["id"],
                    }
                )

            if req_rows:
                client.post(
                    f"{self.url}/rest/v1/hospital_requests",
                    headers=self._user_headers(token),
                    json=req_rows,
                )
            if ev_rows:
                client.post(
                    f"{self.url}/rest/v1/case_events",
                    headers=self._user_headers(token),
                    json=ev_rows,
                )

        return _summarize_mass_accident(incident_name, inserted_cases, plan, hospitals)

    def clear_mass_accident_demo(self, user: dict[str, Any], token: str) -> dict[str, Any]:
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(
                f"{self.url}/rest/v1/emergency_cases",
                headers=self._user_headers(token),
                params={"case_code": "like.CLN-MC-%", "select": "id,status"},
            )
            rows = self._handle_response(resp, "Could not list mass accident demo cases.")
        cleared = 0
        for r in rows:
            if r["status"] not in ("cancelled", "discharged"):
                self.release_case(r["id"], "cancelled", "Mass accident demo cleared", user, token)
                cleared += 1
        return {"ok": True, "cleared_count": cleared}

    def link_patient_to_case(
        self, patient_email: str, case_id: str, user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        with httpx.Client(timeout=self.timeout) as client:
            prof_resp = client.get(
                f"{self.url}/rest/v1/profiles",
                headers=self._user_headers(token),
                params={"email": f"eq.{patient_email}", "select": "id,email,role,full_name"},
            )
            profs = self._handle_response(prof_resp, "Could not look up patient user.")
            if not profs:
                raise HTTPException(404, f"No user found with email '{patient_email}'.")
            target = profs[0]
            if target["role"] != "patient":
                raise HTTPException(
                    400,
                    f"Account '{patient_email}' has role '{target['role']}'. Only 'patient' logins can be linked.",
                )

            case_resp = client.patch(
                f"{self.url}/rest/v1/emergency_cases",
                headers=self._user_headers(token, prefer="return=representation"),
                params={"id": f"eq.{case_id}"},
                json={"patient_user_id": target["id"]},
            )
            updated = self._handle_response(case_resp, "Could not link patient record.")
            if not updated:
                raise HTTPException(404, "Case not found or you do not have permission for this case.")

            client.post(
                f"{self.url}/rest/v1/case_events",
                headers=self._user_headers(token),
                json={
                    "case_id": case_id,
                    "hospital_id": updated[0].get("assigned_hospital_id"),
                    "step_name": "PATIENT_LINK",
                    "status": "ok",
                    "message": f"Patient portal login ({patient_email}) linked by admin.",
                    "actor_id": user["id"],
                },
            )
            return {"ok": True, "case": updated[0], "patient_email": patient_email}

    def get_patient_portal(self, user: dict[str, Any], token: str) -> dict[str, Any]:
        with httpx.Client(timeout=self.timeout) as client:
            c_resp = client.get(
                f"{self.url}/rest/v1/emergency_cases",
                headers=self._user_headers(token),
                params={
                    "patient_user_id": f"eq.{user['id']}",
                    "order": "created_at.desc",
                    "select": "*",
                },
            )
            cases = self._handle_response(c_resp, "Could not load your patient record.")
            if not cases:
                return {"linked": False}
            case = cases[0]
            hospital = None
            if case.get("assigned_hospital_id"):
                h_resp = client.get(
                    f"{self.url}/rest/v1/hospitals",
                    headers=self._user_headers(token),
                    params={
                        "id": f"eq.{case['assigned_hospital_id']}",
                        "select": "id,name,area,address,phone",
                    },
                )
                h_rows = self._handle_response(h_resp, "Could not load hospital info.")
                hospital = h_rows[0] if h_rows else None

            e_resp = client.get(
                f"{self.url}/rest/v1/case_events",
                headers=self._user_headers(token),
                params={
                    "case_id": f"eq.{case['id']}",
                    "order": "created_at.desc",
                    "select": "*",
                },
            )
            events = self._handle_response(e_resp, "Could not load care timeline.")
            discharge_summary = None
            ds_resp = client.get(
                f"{self.url}/rest/v1/discharge_summaries",
                headers=self._user_headers(token),
                params={"case_id": f"eq.{case['id']}", "select": "*"},
            )
            if ds_resp.status_code == 200:
                ds_rows = ds_resp.json() or []
                discharge_summary = ds_rows[0] if ds_rows else None
            return {
                "linked": True,
                "case": case,
                "hospital": hospital,
                "events": events,
                "discharge_summary": discharge_summary,
            }

    def list_hospital_beds(self, hospital_id: str, user: dict[str, Any], token: str) -> dict[str, Any]:
        with httpx.Client(timeout=self.timeout) as client:
            h_resp = client.get(
                f"{self.url}/rest/v1/hospitals",
                headers=self._user_headers(token),
                params={"id": f"eq.{hospital_id}", "select": "id,name,area,icu_beds_total,icu_beds_available,trauma_beds_total,trauma_beds_available"},
            )
            h_rows = self._handle_response(h_resp, "Could not load hospital.")
            if not h_rows:
                raise HTTPException(404, "Hospital not found.")
            hosp = h_rows[0]

            b_resp = client.get(
                f"{self.url}/rest/v1/hospital_beds",
                headers=self._user_headers(token),
                params={"hospital_id": f"eq.{hospital_id}", "order": "bed_type.asc,bed_code.asc", "select": "*"},
            )
            beds = self._handle_response(
                b_resp,
                "Bed Map table not found yet. Run sql/07_bed_map.sql in Supabase SQL Editor.",
            )
            c_rows = client.get(
                f"{self.url}/rest/v1/emergency_cases",
                headers=self._user_headers(token),
                params={"select": "id,case_code,patient_name"},
            ).json() or []
        c_map = {c["id"]: c for c in c_rows if isinstance(c, dict) and "id" in c}
        for b in beds:
            c = c_map.get(b.get("case_id"))
            b["case_code"] = c["case_code"] if c else ""
            b["patient_name"] = c["patient_name"] if c else ""
        return _build_bed_map_summary(hosp, beds)

    def update_bed_status(
        self,
        hospital_id: str,
        bed_id: str,
        status: str,
        case_id: Optional[str],
        user: dict[str, Any],
        token: str,
    ) -> dict[str, Any]:
        patch_body = {
            "status": status,
            "case_id": case_id if status == "booked" else None,
        }
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.patch(
                f"{self.url}/rest/v1/hospital_beds",
                headers=self._user_headers(token, prefer="return=representation"),
                params={"id": f"eq.{bed_id}", "hospital_id": f"eq.{hospital_id}"},
                json=patch_body,
            )
            rows = self._handle_response(resp, "Could not update bed status.")
            if not rows:
                raise HTTPException(404, "Bed not found in this hospital or access denied.")

            # Sync real free counts back to hospitals table so dashboard & matcher match bed map
            all_beds = self._handle_response(
                client.get(
                    f"{self.url}/rest/v1/hospital_beds",
                    headers=self._user_headers(token),
                    params={"hospital_id": f"eq.{hospital_id}", "select": "bed_type,status"},
                ),
                "Could not recalculate bed counts.",
            )
            icu_free = sum(1 for b in all_beds if b["bed_type"] == "icu" and b["status"] == "free")
            trauma_free = sum(1 for b in all_beds if b["bed_type"] == "trauma" and b["status"] == "free")
            client.patch(
                f"{self.url}/rest/v1/hospitals",
                headers=self._system_failover_headers(token),
                params={"id": f"eq.{hospital_id}"},
                json={"icu_beds_available": icu_free, "trauma_beds_available": trauma_free},
            )
        return self.list_hospital_beds(hospital_id, user, token)

    def get_patient_history(self, case_id: str, user: dict[str, Any], token: str) -> dict[str, Any]:
        detail = self.get_case_detail(case_id, user, token)
        case = detail["case"]
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.get(
                f"{self.url}/rest/v1/patient_history_entries",
                headers=self._user_headers(token),
                params={"case_id": f"eq.{case_id}", "order": "created_at.desc", "select": "*"},
            )
            entries = self._handle_response(
                resp,
                "Patient History table not found yet. Run sql/08_patient_history.sql in Supabase SQL Editor.",
            )
        return _group_patient_history(case, detail["allergy_info"], entries)

    def add_patient_history_entry(
        self, case_id: str, payload: dict[str, Any], user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        detail = self.get_case_detail(case_id, user, token)
        case = detail["case"]
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(
                f"{self.url}/rest/v1/patient_history_entries",
                headers=self._user_headers(token, prefer="return=representation"),
                json={
                    "case_id": case_id,
                    "entry_type": payload["entry_type"],
                    "title": payload["title"],
                    "details": payload.get("details", ""),
                    "recorded_at": payload.get("recorded_at", ""),
                    "recorded_by": user["id"],
                },
            )
            self._handle_response(resp, "Could not add patient history entry.")
            client.post(
                f"{self.url}/rest/v1/case_events",
                headers=self._user_headers(token),
                json={
                    "case_id": case_id,
                    "hospital_id": case.get("assigned_hospital_id"),
                    "step_name": "HISTORY",
                    "status": "warn" if payload["entry_type"] == "allergy" else "info",
                    "message": f"Added {payload['entry_type']} record: {payload['title']}.",
                    "actor_id": user["id"],
                },
            )
        return self.get_patient_history(case_id, user, token)

    def mark_case_arrived(self, case_id: str, user: dict[str, Any], token: str) -> dict[str, Any]:
        detail = self.get_case_detail(case_id, user, token)
        case = detail["case"]
        if case["status"] in ("cancelled", "discharged"):
            raise HTTPException(409, f"Cannot mark a {case['status']} case as arrived.")
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.patch(
                f"{self.url}/rest/v1/emergency_cases",
                headers=self._user_headers(token, prefer="return=representation"),
                params={"id": f"eq.{case_id}"},
                json={"status": "arrived"},
            )
            rows = self._handle_response(resp, "Could not mark patient as arrived.")
            if not rows:
                raise HTTPException(403, "Access denied.")
            client.post(
                f"{self.url}/rest/v1/case_events",
                headers=self._user_headers(token),
                json={
                    "case_id": case_id,
                    "hospital_id": case.get("assigned_hospital_id"),
                    "step_name": "ARRIVED",
                    "status": "ok",
                    "message": f"Patient arrived at ER (marked by {user.get('full_name') or user['email']}).",
                    "actor_id": user["id"],
                },
            )
        return self.get_case_detail(case_id, user, token)

    def list_nurse_notes(self, case_id: str, user: dict[str, Any], token: str) -> dict[str, Any]:
        detail = self.get_case_detail(case_id, user, token)
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.get(
                f"{self.url}/rest/v1/nurse_handover_notes",
                headers=self._user_headers(token),
                params={"case_id": f"eq.{case_id}", "order": "created_at.desc", "select": "*"},
            )
            notes = self._handle_response(
                resp,
                "Nurse Handover Notes table not found yet. Run sql/09_nurse_notes.sql in Supabase SQL Editor.",
            )
        return {
            "case": detail["case"],
            "allergy_info": detail["allergy_info"],
            "notes": notes,
        }

    def add_nurse_note(
        self, case_id: str, payload: dict[str, Any], user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        detail = self.get_case_detail(case_id, user, token)
        case = detail["case"]
        author_name = user.get("full_name") or user["email"]
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(
                f"{self.url}/rest/v1/nurse_handover_notes",
                headers=self._user_headers(token, prefer="return=representation"),
                json={
                    "case_id": case_id,
                    "author_id": user["id"],
                    "author_name": author_name,
                    "shift": payload["shift"],
                    "summary": payload["summary"],
                    "watch_items": payload.get("watch_items", ""),
                },
            )
            self._handle_response(resp, "Could not save nurse handover note.")
            client.post(
                f"{self.url}/rest/v1/case_events",
                headers=self._user_headers(token),
                json={
                    "case_id": case_id,
                    "hospital_id": case.get("assigned_hospital_id"),
                    "step_name": "NURSE_HANDOVER",
                    "status": "info",
                    "message": f"[{payload['shift']} shift] Handover note added by {author_name}.",
                    "actor_id": user["id"],
                },
            )
        return self.list_nurse_notes(case_id, user, token)

    def get_discharge_summary(self, case_id: str, user: dict[str, Any], token: str) -> dict[str, Any]:
        detail = self.get_case_detail(case_id, user, token)
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.get(
                f"{self.url}/rest/v1/discharge_summaries",
                headers=self._user_headers(token),
                params={"case_id": f"eq.{case_id}", "select": "*"},
            )
            rows = self._handle_response(
                resp,
                "Discharge Summaries table not found yet. Run sql/10_discharge_summaries.sql in Supabase SQL Editor.",
            )
        return {"case": detail["case"], "summary": rows[0] if rows else None}

    def create_discharge_summary(
        self, case_id: str, payload: dict[str, Any], user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        detail = self.get_case_detail(case_id, user, token)
        case = detail["case"]
        author_name = user.get("full_name") or user["email"]
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(
                f"{self.url}/rest/v1/discharge_summaries",
                headers=self._user_headers(
                    token, prefer="resolution=merge-duplicates,return=representation"
                ),
                params={"on_conflict": "case_id"},
                json={
                    "case_id": case_id,
                    "hospital_id": case.get("assigned_hospital_id"),
                    "discharged_by": user["id"],
                    "discharged_by_name": author_name,
                    "outcome": payload["outcome"],
                    "summary_text": payload["summary_text"],
                    "follow_up_instructions": payload.get("follow_up_instructions", ""),
                    "bed_freed": True,
                },
            )
            rows = self._handle_response(
                resp,
                "Could not save discharge summary. Run sql/10_discharge_summaries.sql in Supabase first.",
            )
            saved = rows[0]

            # Free any bed card linked to this case on the Bed Map (best-effort)
            client.patch(
                f"{self.url}/rest/v1/hospital_beds",
                headers=self._user_headers(token),
                params={"case_id": f"eq.{case_id}"},
                json={"status": "free", "case_id": None},
            )

        release = self.release_case(
            case_id,
            "discharged",
            f"Discharge summary ({payload['outcome']})",
            user,
            token,
        )

        with httpx.Client(timeout=self.timeout) as client:
            client.post(
                f"{self.url}/rest/v1/case_events",
                headers=self._user_headers(token),
                json={
                    "case_id": case_id,
                    "hospital_id": case.get("assigned_hospital_id"),
                    "step_name": "DISCHARGE_SUMMARY",
                    "status": "ok",
                    "message": (
                        f"Discharge summary saved by {author_name} ({payload['outcome']}). "
                        "Booked bed & reserved resources released."
                    ),
                    "actor_id": user["id"],
                },
            )
        updated = self.get_case_detail(case_id, user, token)
        return {"ok": True, "case": updated["case"], "summary": saved, "release": release}

    def list_hospital_medicines(
        self, hospital_id: str, user: dict[str, Any], token: str
    ) -> list[dict[str, Any]]:
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.get(
                f"{self.url}/rest/v1/medicine_inventory",
                headers=self._user_headers(token),
                params={
                    "hospital_id": f"eq.{hospital_id}",
                    "order": "medicine_name.asc",
                    "select": "*",
                },
            )
            return self._handle_response(
                resp,
                "Medicine stock table not found yet. Run sql/11_medicine_stock.sql in Supabase SQL Editor.",
            )

    def upsert_hospital_medicines(
        self, hospital_id: str, items: list[dict[str, Any]], user: dict[str, Any], token: str
    ) -> list[dict[str, Any]]:
        rows_to_save = [
            {
                "hospital_id": hospital_id,
                "medicine_name": item["medicine_name"],
                "category": item.get("category", "Emergency"),
                "units_available": int(item["units_available"]),
                "min_threshold": int(item.get("min_threshold", 5)),
                "unit_label": item.get("unit_label", "units"),
            }
            for item in items
        ]
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(
                f"{self.url}/rest/v1/medicine_inventory",
                headers=self._user_headers(
                    token, prefer="resolution=merge-duplicates,return=representation"
                ),
                params={"on_conflict": "hospital_id,medicine_name"},
                json=rows_to_save,
            )
            self._handle_response(
                resp,
                "Could not update medicine stock. Run sql/11_medicine_stock.sql in Supabase first.",
            )
        return self.list_hospital_medicines(hospital_id, user, token)

    def get_stock_alerts(
        self, user: dict[str, Any], token: str, hospital_id: Optional[str] = None
    ) -> dict[str, Any]:
        hospitals = self.list_hospitals(user, token)
        blood_rows: list[dict[str, Any]] = []
        for h in hospitals:
            blood_rows.extend(h.get("blood_inventory") or [])

        medicine_rows: list[dict[str, Any]] = []
        medicine_table_missing = False
        with httpx.Client(timeout=self.timeout) as client:
            params: dict[str, str] = {"order": "medicine_name.asc", "select": "*"}
            if hospital_id:
                params["hospital_id"] = f"eq.{hospital_id}"
            m_resp = client.get(
                f"{self.url}/rest/v1/medicine_inventory",
                headers=self._user_headers(token),
                params=params,
            )
            if m_resp.status_code == 200:
                medicine_rows = m_resp.json() or []
            else:
                medicine_table_missing = True

        result = compute_stock_alerts(
            hospitals, blood_rows, medicine_rows, hospital_id=hospital_id
        )
        result["medicine_table_missing"] = medicine_table_missing
        return result

    def record_audit(
        self,
        user: dict[str, Any],
        token: str,
        action: str,
        entity_type: str,
        entity_id: str = "",
        details: Optional[dict[str, Any]] = None,
    ) -> None:
        # Audit logging is fail-safe: never break an emergency action if audit insert fails.
        try:
            with httpx.Client(timeout=4.0) as client:
                client.post(
                    f"{self.url}/rest/v1/audit_logs",
                    headers=self._user_headers(token),
                    json={
                        "actor_id": user.get("id"),
                        "actor_role": user.get("role", "anonymous"),
                        "action": action,
                        "entity_type": entity_type,
                        "entity_id": str(entity_id or ""),
                        "details": details or {},
                    },
                )
        except Exception:
            pass

    def list_audit_logs(
        self,
        user: dict[str, Any],
        token: str,
        *,
        limit: int = 100,
        action_prefix: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 200))
        params: dict[str, str] = {
            "order": "created_at.desc",
            "limit": str(safe_limit),
            "select": "*",
        }
        if action_prefix == "view":
            params["action"] = "like.view_*"
        elif action_prefix == "change":
            params["action"] = "not.like.view_*"
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.get(
                f"{self.url}/rest/v1/audit_logs",
                headers=self._user_headers(token),
                params=params,
            )
            return self._handle_response(resp, "Could not load audit logs.")


# =====================================================================
# 2. Local Demo / Test Store (Exact mirror of Chennai seed + RLS rules)
# =====================================================================
def _seed_demo_state() -> dict[str, Any]:
    now = utc_now_iso()
    h1 = "11111111-1111-4111-8111-111111111101"
    h2 = "11111111-1111-4111-8111-111111111102"
    h3 = "11111111-1111-4111-8111-111111111103"
    h4 = "11111111-1111-4111-8111-111111111104"
    h5 = "11111111-1111-4111-8111-111111111105"

    hospitals = {
        h1: {
            "id": h1,
            "name": "Guindy Trauma Care Center (Demo)",
            "area": "Guindy, Chennai",
            "address": "42 Mount Road (Fake Address), Guindy, Chennai 600032",
            "phone": "044-0000-1001",
            "lat": 13.0067,
            "lng": 80.2206,
            "icu_beds_total": 6,
            "icu_beds_available": 3,
            "trauma_beds_total": 10,
            "trauma_beds_available": 5,
            "operating_rooms_total": 4,
            "operating_rooms_available": 2,
            "ventilators_total": 8,
            "ventilators_available": 4,
            "is_active": True,
            "updated_at": now,
            "created_at": now,
        },
        h2: {
            "id": h2,
            "name": "Adyar Metro Emergency Hospital (Demo)",
            "area": "Adyar, Chennai",
            "address": "18 Sardar Patel Rd (Fake Address), Adyar, Chennai 600020",
            "phone": "044-0000-1002",
            "lat": 13.0012,
            "lng": 80.2565,
            "icu_beds_total": 8,
            "icu_beds_available": 5,
            "trauma_beds_total": 12,
            "trauma_beds_available": 7,
            "operating_rooms_total": 5,
            "operating_rooms_available": 3,
            "ventilators_total": 10,
            "ventilators_available": 6,
            "is_active": True,
            "updated_at": now,
            "created_at": now,
        },
        h3: {
            "id": h3,
            "name": "Anna Nagar Acute Care Hospital (Demo)",
            "area": "Anna Nagar, Chennai",
            "address": "90 2nd Avenue (Fake Address), Anna Nagar, Chennai 600040",
            "phone": "044-0000-1003",
            "lat": 13.0850,
            "lng": 80.2101,
            "icu_beds_total": 5,
            "icu_beds_available": 2,
            "trauma_beds_total": 8,
            "trauma_beds_available": 4,
            "operating_rooms_total": 3,
            "operating_rooms_available": 2,
            "ventilators_total": 6,
            "ventilators_available": 3,
            "is_active": True,
            "updated_at": now,
            "created_at": now,
        },
        h4: {
            "id": h4,
            "name": "Velachery City Trauma Institute (Demo)",
            "area": "Velachery, Chennai",
            "address": "15 Bypass Road (Fake Address), Velachery, Chennai 600042",
            "phone": "044-0000-1004",
            "lat": 12.9815,
            "lng": 80.2180,
            "icu_beds_total": 4,
            "icu_beds_available": 1,
            "trauma_beds_total": 6,
            "trauma_beds_available": 3,
            "operating_rooms_total": 2,
            "operating_rooms_available": 1,
            "ventilators_total": 5,
            "ventilators_available": 2,
            "is_active": True,
            "updated_at": now,
            "created_at": now,
        },
        h5: {
            "id": h5,
            "name": "T. Nagar General & Cardiac Center (Demo)",
            "area": "T. Nagar, Chennai",
            "address": "77 North Usman Rd (Fake Address), T. Nagar, Chennai 600017",
            "phone": "044-0000-1005",
            "lat": 13.0418,
            "lng": 80.2341,
            "icu_beds_total": 7,
            "icu_beds_available": 4,
            "trauma_beds_total": 9,
            "trauma_beds_available": 6,
            "operating_rooms_total": 4,
            "operating_rooms_available": 2,
            "ventilators_total": 9,
            "ventilators_available": 5,
            "is_active": True,
            "updated_at": now,
            "created_at": now,
        },
    }

    blood_map = {
        h1: {"O-": 4, "O+": 8, "A-": 2, "A+": 6, "B-": 1, "B+": 5, "AB-": 1, "AB+": 3},
        h2: {"O-": 6, "O+": 10, "A-": 3, "A+": 7, "B-": 2, "B+": 8, "AB-": 2, "AB+": 4},
        h3: {"O-": 0, "O+": 5, "A-": 2, "A+": 4, "B-": 0, "B+": 6, "AB-": 0, "AB+": 2},
        h4: {"O-": 2, "O+": 4, "A-": 0, "A+": 3, "B-": 1, "B+": 4, "AB-": 0, "AB+": 1},
        h5: {"O-": 3, "O+": 9, "A-": 2, "A+": 5, "B-": 2, "B+": 7, "AB-": 1, "AB+": 3},
    }
    blood_inventory: list[dict[str, Any]] = []
    for hid, groups in blood_map.items():
        for bg, units in groups.items():
            blood_inventory.append(
                {
                    "id": str(uuid.uuid4()),
                    "hospital_id": hid,
                    "blood_group": bg,
                    "units_available": units,
                    "updated_at": now,
                }
            )

    doctors = [
        {"id": "22222222-2222-4222-8222-222222222101", "hospital_id": h1, "full_name": "Dr. Karthik Subramanian (Demo)", "specialty": "Trauma Surgeon", "is_available": True, "updated_at": now},
        {"id": "22222222-2222-4222-8222-222222222102", "hospital_id": h1, "full_name": "Dr. Priya Natarajan (Demo)", "specialty": "Neurosurgeon", "is_available": True, "updated_at": now},
        {"id": "22222222-2222-4222-8222-222222222103", "hospital_id": h1, "full_name": "Dr. Arun Velu (Demo)", "specialty": "Emergency Physician", "is_available": True, "updated_at": now},
        {"id": "22222222-2222-4222-8222-222222222201", "hospital_id": h2, "full_name": "Dr. Lakshmi Narayanan (Demo)", "specialty": "Trauma Surgeon", "is_available": True, "updated_at": now},
        {"id": "22222222-2222-4222-8222-222222222202", "hospital_id": h2, "full_name": "Dr. Sanjay Krishnan (Demo)", "specialty": "Cardiologist", "is_available": True, "updated_at": now},
        {"id": "22222222-2222-4222-8222-222222222203", "hospital_id": h2, "full_name": "Dr. Deepa Ramesh (Demo)", "specialty": "Burn Specialist", "is_available": True, "updated_at": now},
        {"id": "22222222-2222-4222-8222-222222222204", "hospital_id": h2, "full_name": "Dr. Vikram Mohan (Demo)", "specialty": "Emergency Physician", "is_available": True, "updated_at": now},
        {"id": "22222222-2222-4222-8222-222222222301", "hospital_id": h3, "full_name": "Dr. Revathi Sankar (Demo)", "specialty": "Trauma Surgeon", "is_available": True, "updated_at": now},
        {"id": "22222222-2222-4222-8222-222222222302", "hospital_id": h3, "full_name": "Dr. Naveen Balaji (Demo)", "specialty": "Orthopedic Surgeon", "is_available": True, "updated_at": now},
        {"id": "22222222-2222-4222-8222-222222222303", "hospital_id": h3, "full_name": "Dr. Divya Prasad (Demo)", "specialty": "Emergency Physician", "is_available": True, "updated_at": now},
        {"id": "22222222-2222-4222-8222-222222222401", "hospital_id": h4, "full_name": "Dr. Suresh Kumar (Demo)", "specialty": "Trauma Surgeon", "is_available": True, "updated_at": now},
        {"id": "22222222-2222-4222-8222-222222222402", "hospital_id": h4, "full_name": "Dr. Anitha Raj (Demo)", "specialty": "Emergency Physician", "is_available": True, "updated_at": now},
        {"id": "22222222-2222-4222-8222-222222222403", "hospital_id": h4, "full_name": "Dr. Manoj Selvam (Demo)", "specialty": "Orthopedic Surgeon", "is_available": False, "updated_at": now},
        {"id": "22222222-2222-4222-8222-222222222501", "hospital_id": h5, "full_name": "Dr. Kavitha Venkat (Demo)", "specialty": "Cardiologist", "is_available": True, "updated_at": now},
        {"id": "22222222-2222-4222-8222-222222222502", "hospital_id": h5, "full_name": "Dr. Hariharan Iyer (Demo)", "specialty": "Neurosurgeon", "is_available": True, "updated_at": now},
        {"id": "22222222-2222-4222-8222-222222222503", "hospital_id": h5, "full_name": "Dr. Meenakshi Sundaram (Demo)", "specialty": "Trauma Surgeon", "is_available": True, "updated_at": now},
        {"id": "22222222-2222-4222-8222-222222222504", "hospital_id": h5, "full_name": "Dr. Rajeshwari Devi (Demo)", "specialty": "Emergency Physician", "is_available": True, "updated_at": now},
    ]

    equipment = [
        {"id": str(uuid.uuid4()), "hospital_id": h1, "equipment_name": "CT Scanner", "total_count": 2, "available_count": 1, "updated_at": now},
        {"id": str(uuid.uuid4()), "hospital_id": h1, "equipment_name": "Defibrillator", "total_count": 6, "available_count": 4, "updated_at": now},
        {"id": str(uuid.uuid4()), "hospital_id": h1, "equipment_name": "Portable X-Ray", "total_count": 3, "available_count": 2, "updated_at": now},
        {"id": str(uuid.uuid4()), "hospital_id": h2, "equipment_name": "CT Scanner", "total_count": 2, "available_count": 2, "updated_at": now},
        {"id": str(uuid.uuid4()), "hospital_id": h2, "equipment_name": "MRI", "total_count": 1, "available_count": 1, "updated_at": now},
        {"id": str(uuid.uuid4()), "hospital_id": h2, "equipment_name": "Defibrillator", "total_count": 8, "available_count": 6, "updated_at": now},
        {"id": str(uuid.uuid4()), "hospital_id": h3, "equipment_name": "CT Scanner", "total_count": 1, "available_count": 1, "updated_at": now},
        {"id": str(uuid.uuid4()), "hospital_id": h3, "equipment_name": "Defibrillator", "total_count": 5, "available_count": 3, "updated_at": now},
        {"id": str(uuid.uuid4()), "hospital_id": h3, "equipment_name": "Portable X-Ray", "total_count": 2, "available_count": 2, "updated_at": now},
        {"id": str(uuid.uuid4()), "hospital_id": h4, "equipment_name": "CT Scanner", "total_count": 1, "available_count": 1, "updated_at": now},
        {"id": str(uuid.uuid4()), "hospital_id": h4, "equipment_name": "Defibrillator", "total_count": 4, "available_count": 2, "updated_at": now},
        {"id": str(uuid.uuid4()), "hospital_id": h5, "equipment_name": "CT Scanner", "total_count": 2, "available_count": 2, "updated_at": now},
        {"id": str(uuid.uuid4()), "hospital_id": h5, "equipment_name": "Cath Lab", "total_count": 2, "available_count": 1, "updated_at": now},
        {"id": str(uuid.uuid4()), "hospital_id": h5, "equipment_name": "Defibrillator", "total_count": 7, "available_count": 5, "updated_at": now},
    ]

    cases = {
        "33333333-3333-4333-8333-333333333101": {
            "id": "33333333-3333-4333-8333-333333333101",
            "case_code": "CLN-DEMO-001",
            "patient_user_id": None,
            "patient_name": "Ravi Kumar (Fake Demo Patient)",
            "age": 34,
            "sex": "male",
            "is_pregnant": False,
            "injury_type": "Road Traffic Accident",
            "injury_notes": "Fake demo record for testing patient portal linking.",
            "needs_blood": True,
            "blood_group": "O+",
            "allergies": "Penicillin",
            "pickup_address": "Kathipara Junction, Chennai",
            "pickup_lat": 13.0076,
            "pickup_lng": 80.2055,
            "calculated_severity": "high",
            "final_severity": "high",
            "assigned_hospital_id": h1,
            "match_reason": "Seeded demo case assigned to Guindy Trauma Care Center (Demo)",
            "status": "en_route",
            "created_at": now,
            "updated_at": now,
        },
        "33333333-3333-4333-8333-333333333102": {
            "id": "33333333-3333-4333-8333-333333333102",
            "case_code": "CLN-DEMO-002",
            "patient_user_id": None,
            "patient_name": "Meena Sundaram (Fake Demo Patient)",
            "age": 48,
            "sex": "female",
            "is_pregnant": False,
            "injury_type": "Chest Pain / Cardiac",
            "injury_notes": "Fake demo record for testing patient portal linking.",
            "needs_blood": False,
            "blood_group": "A+",
            "allergies": "None known",
            "pickup_address": "Pondy Bazaar, T. Nagar, Chennai",
            "pickup_lat": 13.0405,
            "pickup_lng": 80.2337,
            "calculated_severity": "medium",
            "final_severity": "medium",
            "assigned_hospital_id": h5,
            "match_reason": "Seeded demo case assigned to T. Nagar General & Cardiac Center (Demo)",
            "status": "accepted",
            "created_at": now,
            "updated_at": now,
        },
    }

    events = [
        {
            "id": "44444444-4444-4444-8444-444444444101",
            "case_id": "33333333-3333-4333-8333-333333333101",
            "hospital_id": h1,
            "step_name": "TRIAGE",
            "status": "warn",
            "message": "Seeded demo case marked HIGH priority for prototype testing.",
            "created_at": now,
        },
        {
            "id": "44444444-4444-4444-8444-444444444102",
            "case_id": "33333333-3333-4333-8333-333333333101",
            "hospital_id": h1,
            "step_name": "ROUTING",
            "status": "ok",
            "message": "Assigned to Guindy Trauma Care Center (Demo) — ICU bed & Trauma Surgeon available.",
            "created_at": now,
        },
        {
            "id": "44444444-4444-4444-8444-444444444201",
            "case_id": "33333333-3333-4333-8333-333333333102",
            "hospital_id": h5,
            "step_name": "TRIAGE",
            "status": "info",
            "message": "Seeded demo case marked MEDIUM priority for prototype testing.",
            "created_at": now,
        },
        {
            "id": "44444444-4444-4444-8444-444444444202",
            "case_id": "33333333-3333-4333-8333-333333333102",
            "hospital_id": h5,
            "step_name": "BOOKING",
            "status": "ok",
            "message": "Accepted by T. Nagar General & Cardiac Center (Demo).",
            "created_at": now,
        },
    ]

    users: dict[str, dict[str, Any]] = {}
    demo_accounts = [
        ("superadmin@clinova.demo", "DemoPass123!", "Super Admin (Demo)", "super_admin", None),
        ("hospadmin@clinova.demo", "DemoPass123!", "Guindy Admin (Demo)", "hospital_admin", h1),
        ("doctor@clinova.demo", "DemoPass123!", "Dr. Karthik (Demo)", "doctor", h1),
        ("ambulance@clinova.demo", "DemoPass123!", "EMT Unit 108-A (Demo)", "ambulance", None),
        ("patient@clinova.demo", "DemoPass123!", "Ravi Patient Login (Demo)", "patient", None),
    ]
    for email, pw, name, role, hid in demo_accounts:
        uid = str(uuid.uuid5(uuid.NAMESPACE_DNS, email))
        salt = secrets.token_hex(8)
        users[uid] = {
            "id": uid,
            "email": email,
            "full_name": name,
            "role": role,
            "hospital_id": hid,
            "password_salt": salt,
            "password_hash": _hash_pw(pw, salt),
            "created_at": now,
        }

    beds: list[dict[str, Any]] = []
    for hid, h in hospitals.items():
        icu_tot = int(h["icu_beds_total"])
        icu_avail = int(h["icu_beds_available"])
        for i in range(1, icu_tot + 1):
            if i <= icu_avail:
                st = "free"
            elif i == icu_tot and (icu_tot - icu_avail) >= 2:
                st = "cleaning"
            else:
                st = "booked"
            beds.append(
                {
                    "id": str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{hid}-ICU-{i:02d}")),
                    "hospital_id": hid,
                    "bed_code": f"ICU-{i:02d}",
                    "bed_type": "icu",
                    "status": st,
                    "case_id": None,
                    "updated_at": now,
                }
            )
        tr_tot = int(h["trauma_beds_total"])
        tr_avail = int(h["trauma_beds_available"])
        for i in range(1, tr_tot + 1):
            if i <= tr_avail:
                st = "free"
            elif i == tr_tot and (tr_tot - tr_avail) >= 2:
                st = "cleaning"
            else:
                st = "booked"
            beds.append(
                {
                    "id": str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{hid}-TRM-{i:02d}")),
                    "hospital_id": hid,
                    "bed_code": f"TRM-{i:02d}",
                    "bed_type": "trauma",
                    "status": st,
                    "case_id": None,
                    "updated_at": now,
                }
            )

    history_entries = [
        {
            "id": "55555555-5555-4555-8555-555555555101",
            "case_id": "33333333-3333-4333-8333-333333333101",
            "entry_type": "visit",
            "title": "Orthopedic Clinic Follow-up (Fake)",
            "details": "Left ankle sprain checkup — healed without surgery.",
            "recorded_at": "2025-09-14",
            "recorded_by": None,
            "created_at": now,
        },
        {
            "id": "55555555-5555-4555-8555-555555555102",
            "case_id": "33333333-3333-4333-8333-333333333101",
            "entry_type": "allergy",
            "title": "Penicillin",
            "details": "Reported skin rash during childhood (fake demo entry).",
            "recorded_at": "Recorded at intake",
            "recorded_by": None,
            "created_at": now,
        },
        {
            "id": "55555555-5555-4555-8555-555555555103",
            "case_id": "33333333-3333-4333-8333-333333333101",
            "entry_type": "medicine",
            "title": "Vitamin D3 Supplement (Fake)",
            "details": "Taken once weekly — patient-reported fake history.",
            "recorded_at": "Ongoing",
            "recorded_by": None,
            "created_at": now,
        },
        {
            "id": "55555555-5555-4555-8555-555555555201",
            "case_id": "33333333-3333-4333-8333-333333333102",
            "entry_type": "visit",
            "title": "Annual Blood Pressure Check (Fake)",
            "details": "Routine cardiology screening at T. Nagar clinic.",
            "recorded_at": "2026-02-10",
            "recorded_by": None,
            "created_at": now,
        },
        {
            "id": "55555555-5555-4555-8555-555555555202",
            "case_id": "33333333-3333-4333-8333-333333333102",
            "entry_type": "medicine",
            "title": "BP Tablet — Patient-Reported (Fake)",
            "details": "Daily morning tablet noted in fake demo record.",
            "recorded_at": "Ongoing",
            "recorded_by": None,
            "created_at": now,
        },
    ]

    nurse_notes = [
        {
            "id": "66666666-6666-4666-8666-666666666101",
            "case_id": "33333333-3333-4333-8333-333333333101",
            "author_id": None,
            "author_name": "Nurse Priya (Fake Demo)",
            "shift": "Transfer",
            "summary": "Patient stable on stretcher, bleeding dressing dry and intact during transfer.",
            "watch_items": "Re-check SpO2 and BP immediately on ER arrival; Penicillin allergy band placed.",
            "created_at": now,
        },
        {
            "id": "66666666-6666-4666-8666-666666666201",
            "case_id": "33333333-3333-4333-8333-333333333102",
            "author_id": None,
            "author_name": "Nurse Kavitha (Fake Demo)",
            "shift": "Morning",
            "summary": "Patient calm and alert in cardiac observation bay.",
            "watch_items": "Repeat ECG and vitals check at shift handover.",
            "created_at": now,
        },
    ]

    medicine_inventory = [
        # Guindy Trauma Care Center
        {"id": str(uuid.uuid4()), "hospital_id": h1, "medicine_name": "IV Normal Saline 500ml (Demo)", "category": "Fluids", "units_available": 24, "min_threshold": 15, "unit_label": "bottles", "updated_at": now},
        {"id": str(uuid.uuid4()), "hospital_id": h1, "medicine_name": "Sterile Trauma Gauze Packs (Demo)", "category": "Trauma", "units_available": 6, "min_threshold": 10, "unit_label": "packs", "updated_at": now},
        {"id": str(uuid.uuid4()), "hospital_id": h1, "medicine_name": "Medical Oxygen Cylinders (Demo)", "category": "Airway", "units_available": 12, "min_threshold": 8, "unit_label": "cylinders", "updated_at": now},
        {"id": str(uuid.uuid4()), "hospital_id": h1, "medicine_name": "Emergency Splint & Tourniquet Kits (Demo)", "category": "Trauma", "units_available": 3, "min_threshold": 5, "unit_label": "kits", "updated_at": now},
        # Adyar Metro Emergency Hospital
        {"id": str(uuid.uuid4()), "hospital_id": h2, "medicine_name": "IV Normal Saline 500ml (Demo)", "category": "Fluids", "units_available": 40, "min_threshold": 15, "unit_label": "bottles", "updated_at": now},
        {"id": str(uuid.uuid4()), "hospital_id": h2, "medicine_name": "Sterile Trauma Gauze Packs (Demo)", "category": "Trauma", "units_available": 22, "min_threshold": 10, "unit_label": "packs", "updated_at": now},
        {"id": str(uuid.uuid4()), "hospital_id": h2, "medicine_name": "Medical Oxygen Cylinders (Demo)", "category": "Airway", "units_available": 18, "min_threshold": 8, "unit_label": "cylinders", "updated_at": now},
        {"id": str(uuid.uuid4()), "hospital_id": h2, "medicine_name": "Burn Dressing Sterile Kits (Demo)", "category": "Trauma", "units_available": 4, "min_threshold": 6, "unit_label": "kits", "updated_at": now},
        # Anna Nagar Acute Care Hospital
        {"id": str(uuid.uuid4()), "hospital_id": h3, "medicine_name": "IV Normal Saline 500ml (Demo)", "category": "Fluids", "units_available": 8, "min_threshold": 15, "unit_label": "bottles", "updated_at": now},
        {"id": str(uuid.uuid4()), "hospital_id": h3, "medicine_name": "Sterile Trauma Gauze Packs (Demo)", "category": "Trauma", "units_available": 14, "min_threshold": 10, "unit_label": "packs", "updated_at": now},
        {"id": str(uuid.uuid4()), "hospital_id": h3, "medicine_name": "Medical Oxygen Cylinders (Demo)", "category": "Airway", "units_available": 0, "min_threshold": 8, "unit_label": "cylinders", "updated_at": now},
        {"id": str(uuid.uuid4()), "hospital_id": h3, "medicine_name": "Emergency Splint & Tourniquet Kits (Demo)", "category": "Trauma", "units_available": 7, "min_threshold": 5, "unit_label": "kits", "updated_at": now},
        # Velachery City Trauma Institute
        {"id": str(uuid.uuid4()), "hospital_id": h4, "medicine_name": "IV Normal Saline 500ml (Demo)", "category": "Fluids", "units_available": 19, "min_threshold": 15, "unit_label": "bottles", "updated_at": now},
        {"id": str(uuid.uuid4()), "hospital_id": h4, "medicine_name": "Sterile Trauma Gauze Packs (Demo)", "category": "Trauma", "units_available": 2, "min_threshold": 10, "unit_label": "packs", "updated_at": now},
        {"id": str(uuid.uuid4()), "hospital_id": h4, "medicine_name": "Medical Oxygen Cylinders (Demo)", "category": "Airway", "units_available": 6, "min_threshold": 8, "unit_label": "cylinders", "updated_at": now},
        {"id": str(uuid.uuid4()), "hospital_id": h4, "medicine_name": "Emergency Splint & Tourniquet Kits (Demo)", "category": "Trauma", "units_available": 6, "min_threshold": 5, "unit_label": "kits", "updated_at": now},
        # T. Nagar General & Cardiac Center
        {"id": str(uuid.uuid4()), "hospital_id": h5, "medicine_name": "IV Normal Saline 500ml (Demo)", "category": "Fluids", "units_available": 30, "min_threshold": 15, "unit_label": "bottles", "updated_at": now},
        {"id": str(uuid.uuid4()), "hospital_id": h5, "medicine_name": "Sterile Trauma Gauze Packs (Demo)", "category": "Trauma", "units_available": 18, "min_threshold": 10, "unit_label": "packs", "updated_at": now},
        {"id": str(uuid.uuid4()), "hospital_id": h5, "medicine_name": "Medical Oxygen Cylinders (Demo)", "category": "Airway", "units_available": 15, "min_threshold": 8, "unit_label": "cylinders", "updated_at": now},
        {"id": str(uuid.uuid4()), "hospital_id": h5, "medicine_name": "Cardiac Monitor Lead Packs (Demo)", "category": "Cardiac", "units_available": 3, "min_threshold": 6, "unit_label": "packs", "updated_at": now},
    ]

    return {
        "hospitals": hospitals,
        "beds": beds,
        "blood_inventory": blood_inventory,
        "medicine_inventory": medicine_inventory,
        "doctors": doctors,
        "equipment": equipment,
        "cases": cases,
        "history": history_entries,
        "nurse_notes": nurse_notes,
        "discharge_summaries": {},
        "requests": {},
        "events": events,
        "audit_logs": [],
        "users": users,
        "tokens": {},
    }


class DemoStore(DataStore):
    """In-memory store used for automated tests and offline local demo mode."""

    mode = "demo"

    def __init__(self) -> None:
        self._tx_lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        self.state = _seed_demo_state()

    @staticmethod
    def _public_user(u: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": u["id"],
            "email": u["email"],
            "full_name": u["full_name"],
            "role": u["role"],
            "hospital_id": u["hospital_id"],
            "created_at": u["created_at"],
        }

    def signup_patient(self, email: str, password: str, full_name: str) -> dict[str, Any]:
        for u in self.state["users"].values():
            if u["email"] == email:
                raise HTTPException(409, "An account with this email already exists.")
        uid = str(uuid.uuid4())
        salt = secrets.token_hex(8)
        user_rec = {
            "id": uid,
            "email": email,
            "full_name": full_name,
            "role": "patient",  # Public signup is ALWAYS patient
            "hospital_id": None,
            "password_salt": salt,
            "password_hash": _hash_pw(password, salt),
            "created_at": utc_now_iso(),
        }
        self.state["users"][uid] = user_rec
        token = f"demo-{secrets.token_urlsafe(24)}"
        self.state["tokens"][token] = uid
        return {
            "requires_email_confirmation": False,
            "access_token": token,
            "user": self._public_user(user_rec),
        }

    def login(self, email: str, password: str) -> dict[str, Any]:
        found = next((u for u in self.state["users"].values() if u["email"] == email), None)
        if not found:
            raise HTTPException(401, "Invalid email or password.")
        if _hash_pw(password, found["password_salt"]) != found["password_hash"]:
            raise HTTPException(401, "Invalid email or password.")
        token = f"demo-{secrets.token_urlsafe(24)}"
        self.state["tokens"][token] = found["id"]
        return {"access_token": token, "user": self._public_user(found)}

    def get_user_from_token(self, token: str) -> dict[str, Any]:
        uid = self.state["tokens"].get(token)
        if not uid or uid not in self.state["users"]:
            raise HTTPException(401, "Your session expired. Please log in again.")
        return self._public_user(self.state["users"][uid])

    def list_hospitals(self, user: dict[str, Any], token: str) -> list[dict[str, Any]]:
        result = []
        for h in sorted(self.state["hospitals"].values(), key=lambda x: x["name"]):
            item = copy.deepcopy(h)
            item["blood_inventory"] = [
                copy.deepcopy(b)
                for b in self.state["blood_inventory"]
                if b["hospital_id"] == h["id"]
            ]
            item["doctors"] = [
                copy.deepcopy(d) for d in self.state["doctors"] if d["hospital_id"] == h["id"]
            ]
            item["equipment"] = [
                copy.deepcopy(e) for e in self.state["equipment"] if e["hospital_id"] == h["id"]
            ]
            result.append(item)
        return result

    def create_hospital(self, payload: dict[str, Any], user: dict[str, Any], token: str) -> dict[str, Any]:
        now = utc_now_iso()
        hid = str(uuid.uuid4())
        row = {**payload, "id": hid, "is_active": True, "created_at": now, "updated_at": now}
        self.state["hospitals"][hid] = row
        blood_rows = []
        for bg in ("O-", "O+", "A-", "A+", "B-", "B+", "AB-", "AB+"):
            b = {
                "id": str(uuid.uuid4()),
                "hospital_id": hid,
                "blood_group": bg,
                "units_available": 0,
                "updated_at": now,
            }
            self.state["blood_inventory"].append(b)
            blood_rows.append(b)
        out = copy.deepcopy(row)
        out["blood_inventory"] = blood_rows
        out["doctors"] = []
        out["equipment"] = []
        return out

    def update_hospital_capacity(
        self,
        hospital_id: str,
        payload: dict[str, Any],
        user: dict[str, Any],
        token: str,
        *,
        osrm_base_url: str = "https://router.project-osrm.org",
        use_osrm: bool = True,
    ) -> dict[str, Any]:
        with self._tx_lock:
            h = self.state["hospitals"].get(hospital_id)
            if not h:
                raise HTTPException(404, "Hospital not found.")
            h.update(payload)
            h["updated_at"] = utc_now_iso()
            icu_full = int(h["icu_beds_available"]) == 0
            trauma_full = int(h["trauma_beds_available"]) == 0
            hosp_name = h["name"]

        rerouted = []
        if icu_full or trauma_full:
            rerouted = self._reroute_cases_from_hospital_demo(
                hospital_id,
                hosp_name,
                user,
                osrm_base_url=osrm_base_url,
                use_osrm=use_osrm,
                include_accepted=False,
                icu_full=icu_full,
                trauma_full=trauma_full,
            )
        out = copy.deepcopy(self.state["hospitals"][hospital_id])
        out["rerouted_cases"] = rerouted
        return out

    def update_blood(
        self, hospital_id: str, blood_group: str, units_available: int, user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        if hospital_id not in self.state["hospitals"]:
            raise HTTPException(404, "Hospital not found.")
        now = utc_now_iso()
        for row in self.state["blood_inventory"]:
            if row["hospital_id"] == hospital_id and row["blood_group"] == blood_group:
                row["units_available"] = units_available
                row["updated_at"] = now
                return copy.deepcopy(row)
        new_row = {
            "id": str(uuid.uuid4()),
            "hospital_id": hospital_id,
            "blood_group": blood_group,
            "units_available": units_available,
            "updated_at": now,
        }
        self.state["blood_inventory"].append(new_row)
        return copy.deepcopy(new_row)

    def create_doctor(
        self, hospital_id: str, payload: dict[str, Any], user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        if hospital_id not in self.state["hospitals"]:
            raise HTTPException(404, "Hospital not found.")
        doc = {
            "id": str(uuid.uuid4()),
            "hospital_id": hospital_id,
            "full_name": payload["full_name"],
            "specialty": payload["specialty"],
            "is_available": payload.get("is_available", True),
            "updated_at": utc_now_iso(),
        }
        self.state["doctors"].append(doc)
        return copy.deepcopy(doc)

    def update_doctor(
        self, hospital_id: str, doctor_id: str, is_available: bool, user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        for doc in self.state["doctors"]:
            if doc["id"] == doctor_id and doc["hospital_id"] == hospital_id:
                doc["is_available"] = is_available
                doc["updated_at"] = utc_now_iso()
                return copy.deepcopy(doc)
        raise HTTPException(404, "Doctor not found in this hospital.")

    def upsert_equipment(
        self, hospital_id: str, payload: dict[str, Any], user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        if hospital_id not in self.state["hospitals"]:
            raise HTTPException(404, "Hospital not found.")
        now = utc_now_iso()
        for eq in self.state["equipment"]:
            if (
                eq["hospital_id"] == hospital_id
                and eq["equipment_name"].lower() == payload["equipment_name"].lower()
            ):
                eq["total_count"] = payload["total_count"]
                eq["available_count"] = payload["available_count"]
                eq["updated_at"] = now
                return copy.deepcopy(eq)
        row = {
            "id": str(uuid.uuid4()),
            "hospital_id": hospital_id,
            "equipment_name": payload["equipment_name"],
            "total_count": payload["total_count"],
            "available_count": payload["available_count"],
            "updated_at": now,
        }
        self.state["equipment"].append(row)
        return copy.deepcopy(row)

    def list_users(self, user: dict[str, Any], token: str) -> list[dict[str, Any]]:
        all_users = [self._public_user(u) for u in self.state["users"].values()]
        if user["role"] == "super_admin":
            return sorted(all_users, key=lambda x: x["created_at"], reverse=True)
        if user["role"] == "hospital_admin":
            return [
                u
                for u in all_users
                if u["hospital_id"] == user["hospital_id"] or u["role"] == "patient"
            ]
        raise HTTPException(403, "Access denied.")

    def create_staff_user(
        self, payload: dict[str, Any], user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        for u in self.state["users"].values():
            if u["email"] == payload["email"]:
                raise HTTPException(409, "An account with this email already exists.")
        if payload.get("hospital_id") and payload["hospital_id"] not in self.state["hospitals"]:
            raise HTTPException(404, "Selected hospital does not exist.")
        uid = str(uuid.uuid4())
        salt = secrets.token_hex(8)
        rec = {
            "id": uid,
            "email": payload["email"],
            "full_name": payload["full_name"],
            "role": payload["role"],
            "hospital_id": payload.get("hospital_id"),
            "password_salt": salt,
            "password_hash": _hash_pw(payload["password"], salt),
            "created_at": utc_now_iso(),
        }
        self.state["users"][uid] = rec
        return self._public_user(rec)

    def update_user_role(
        self, target_user_id: str, payload: dict[str, Any], user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        rec = self.state["users"].get(target_user_id)
        if not rec:
            raise HTTPException(404, "User not found.")
        if payload.get("hospital_id") and payload["hospital_id"] not in self.state["hospitals"]:
            raise HTTPException(404, "Selected hospital does not exist.")
        rec["role"] = payload["role"]
        rec["hospital_id"] = payload.get("hospital_id")
        if payload.get("full_name"):
            rec["full_name"] = payload["full_name"]
        return self._public_user(rec)

    def list_cases(self, user: dict[str, Any], token: str) -> list[dict[str, Any]]:
        cases = list(self.state["cases"].values())
        role = user["role"]
        if role in ("super_admin", "ambulance"):
            filtered = cases
        elif role in ("doctor", "hospital_admin"):
            filtered = [c for c in cases if c.get("assigned_hospital_id") == user.get("hospital_id")]
        elif role == "patient":
            filtered = [c for c in cases if c.get("patient_user_id") == user["id"]]
        else:
            filtered = []
        return copy.deepcopy(sorted(filtered, key=lambda x: x["created_at"], reverse=True))

    def create_case(self, payload: dict[str, Any], user: dict[str, Any], token: str) -> dict[str, Any]:
        now = utc_now_iso()
        cid = str(uuid.uuid4())
        case_code = f"CLN-{secrets.token_hex(3).upper()}"
        triage = calculate_news2(
            age=payload["age"],
            is_pregnant=payload.get("is_pregnant", False),
            respiratory_rate=payload.get("respiratory_rate"),
            spo2=payload.get("spo2"),
            on_oxygen=payload.get("on_oxygen"),
            systolic_bp=payload.get("systolic_bp"),
            heart_rate=payload.get("heart_rate"),
            consciousness=payload.get("consciousness"),
            temperature_c=payload.get("temperature_c"),
        )
        record = {
            "id": cid,
            "case_code": case_code,
            "created_by": user["id"],
            "patient_user_id": None,
            **payload,
            "news2_score": triage["news2_score"],
            "calculated_severity": triage["calculated_severity"],
            "final_severity": triage["calculated_severity"],
            "manual_assessment_required": triage["manual_assessment_required"],
            "severity_override_reason": "",
            "assigned_hospital_id": None,
            "match_reason": "",
            "travel_minutes": None,
            "travel_is_estimate": False,
            "status": "created",
            "ai_handover_draft": "",
            "ai_is_fallback": False,
            "created_at": now,
            "updated_at": now,
        }
        self.state["cases"][cid] = record

        missing = triage["missing_vitals"]
        vitals_note = (
            "All 7 NEWS2 vitals recorded."
            if not missing
            else f"Missing vitals ({len(missing)}/7): {', '.join(missing)}."
        )
        triage_status = (
            "error"
            if triage["calculated_severity"] == "high"
            else "warn"
            if triage["calculated_severity"] == "medium"
            else "ok"
        )
        ev_intake = {
            "id": str(uuid.uuid4()),
            "case_id": cid,
            "hospital_id": None,
            "step_name": "INTAKE",
            "status": "warn" if missing else "ok",
            "message": (
                f"Ambulance intake created for {record['patient_name']} "
                f"({record['injury_type']}). {vitals_note}"
            ),
            "actor_id": user["id"],
            "created_at": now,
        }
        ev_triage = {
            "id": str(uuid.uuid4()),
            "case_id": cid,
            "hospital_id": None,
            "step_name": "TRIAGE",
            "status": triage_status,
            "message": triage["summary"],
            "actor_id": user["id"],
            "created_at": now,
        }
        self.state["events"].extend([ev_intake, ev_triage])
        return {
            "case": copy.deepcopy(record),
            "triage": triage,
            "events": [copy.deepcopy(ev_triage), copy.deepcopy(ev_intake)],
        }

    def get_case_detail(self, case_id: str, user: dict[str, Any], token: str) -> dict[str, Any]:
        visible = self.list_cases(user, token)
        case = next((c for c in visible if c["id"] == case_id), None)
        if not case:
            raise HTTPException(404, "Emergency case not found or access denied.")
        events = [copy.deepcopy(e) for e in self.state["events"] if e["case_id"] == case_id]
        events.sort(key=lambda x: x["created_at"], reverse=True)
        reqs = [
            copy.deepcopy(r)
            for r in self.state["requests"].values()
            if r["case_id"] == case_id
        ]
        reqs.sort(key=lambda x: x["created_at"], reverse=True)
        triage = calculate_news2(
            age=case["age"],
            is_pregnant=bool(case.get("is_pregnant")),
            respiratory_rate=case.get("respiratory_rate"),
            spo2=case.get("spo2"),
            on_oxygen=case.get("on_oxygen"),
            systolic_bp=case.get("systolic_bp"),
            heart_rate=case.get("heart_rate"),
            consciousness=case.get("consciousness"),
            temperature_c=float(case["temperature_c"])
            if case.get("temperature_c") is not None
            else None,
        )
        return {
            "case": case,
            "triage": triage,
            "allergy_info": extract_allergy_warning(case.get("allergies")),
            "events": events,
            "requests": reqs,
        }

    def raise_case_severity(
        self, case_id: str, new_severity: str, reason: str, user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        detail = self.get_case_detail(case_id, user, token)
        case = self.state["cases"][detail["case"]["id"]]
        old_sev = case.get("final_severity", "low")
        calc_sev = case.get("calculated_severity", old_sev)
        allowed, err_msg = can_raise_severity(old_sev, calc_sev, new_severity)
        if not allowed:
            raise HTTPException(400, err_msg)

        case["final_severity"] = new_severity
        case["severity_override_reason"] = reason
        case["updated_at"] = utc_now_iso()
        self.state["events"].append(
            {
                "id": str(uuid.uuid4()),
                "case_id": case_id,
                "hospital_id": case.get("assigned_hospital_id"),
                "step_name": "TRIAGE_OVERRIDE",
                "status": "error" if new_severity == "high" else "warn",
                "message": (
                    f"Severity raised from {old_sev.upper()} to {new_severity.upper()} "
                    f"by {user.get('full_name') or user['email']}: {reason}"
                ),
                "actor_id": user["id"],
                "created_at": utc_now_iso(),
            }
        )
        return self.get_case_detail(case_id, user, token)

    def _match_case_internal(
        self,
        case_id: str,
        user: dict[str, Any],
        *,
        osrm_base_url: str = "https://router.project-osrm.org",
        use_osrm: bool = True,
        excluded_hospital_ids: Optional[set[str]] = None,
    ) -> tuple[dict[str, Any], Optional[dict[str, Any]]]:
        case = self.state["cases"].get(case_id)
        if not case:
            raise HTTPException(404, "Emergency case not found.")
        hospitals = self.list_hospitals({"role": "super_admin"}, "")
        result = match_hospitals(
            case,
            hospitals,
            osrm_base_url=osrm_base_url,
            use_osrm=use_osrm,
            excluded_hospital_ids=excluded_hospital_ids,
        )

        now = utc_now()
        now_iso = now.isoformat()

        # Cancel any prior still-pending requests for this case
        for r in self.state["requests"].values():
            if r["case_id"] == case_id and r["status"] == "pending":
                r["status"] = "cancelled"
                r["updated_at"] = now_iso

        created_req: Optional[dict[str, Any]] = None
        if result["matched"] and result["recommended"]:
            best = result["recommended"]
            case["assigned_hospital_id"] = best["hospital_id"]
            case["match_reason"] = best["match_reason"]
            case["travel_minutes"] = best["travel_minutes"]
            case["travel_is_estimate"] = best["travel_is_estimate"]
            case["status"] = "awaiting_hospital"
            target_hid = best["hospital_id"]
            req_id = str(uuid.uuid4())
            created_req = {
                "id": req_id,
                "case_id": case_id,
                "hospital_id": best["hospital_id"],
                "status": "pending",
                "bed_type_reserved": None,
                "blood_group_reserved": None,
                "blood_units_reserved": 0,
                "doctor_id_reserved": None,
                "match_reason": best["match_reason"],
                "decision_note": "",
                "decided_by": None,
                "expires_at": (now + timedelta(seconds=REQUEST_TIMEOUT_SECONDS)).isoformat(),
                "created_at": now_iso,
                "updated_at": now_iso,
            }
            self.state["requests"][req_id] = created_req
        else:
            case["assigned_hospital_id"] = None
            case["match_reason"] = result["control_room_message"]
            case["travel_minutes"] = None
            case["travel_is_estimate"] = False
            case["status"] = "manual_control_room"
            target_hid = None

        case["updated_at"] = now_iso
        for chk in result["checks"]:
            self.state["events"].append(
                {
                    "id": str(uuid.uuid4()),
                    "case_id": case_id,
                    "hospital_id": target_hid,
                    "step_name": chk["step_name"],
                    "status": chk["status"],
                    "message": chk["message"],
                    "actor_id": user["id"],
                    "created_at": utc_now_iso(),
                }
            )
        if created_req and result["recommended"]:
            self.state["events"].append(
                {
                    "id": str(uuid.uuid4()),
                    "case_id": case_id,
                    "hospital_id": target_hid,
                    "step_name": "REQUEST",
                    "status": "info",
                    "message": f"Request sent to {result['recommended']['hospital_name']} (2-minute reply window).",
                    "actor_id": user["id"],
                    "created_at": utc_now_iso(),
                }
            )
        return result, copy.deepcopy(created_req)

    def match_case_hospital(
        self,
        case_id: str,
        user: dict[str, Any],
        token: str,
        *,
        osrm_base_url: str = "https://router.project-osrm.org",
        use_osrm: bool = True,
        excluded_hospital_ids: Optional[set[str]] = None,
    ) -> dict[str, Any]:
        # Verify caller can view this case
        self.get_case_detail(case_id, user, token)
        with self._tx_lock:
            result, _ = self._match_case_internal(
                case_id,
                user,
                osrm_base_url=osrm_base_url,
                use_osrm=use_osrm,
                excluded_hospital_ids=excluded_hospital_ids,
            )
        updated = self.get_case_detail(case_id, user, token)
        updated["match"] = result
        return updated

    def process_expired_requests(
        self,
        user: dict[str, Any],
        token: str,
        *,
        osrm_base_url: str = "https://router.project-osrm.org",
        use_osrm: bool = True,
    ) -> list[dict[str, Any]]:
        now = utc_now()
        escalated: list[dict[str, Any]] = []
        with self._tx_lock:
            expired = [
                r
                for r in self.state["requests"].values()
                if r["status"] == "pending" and parse_iso_dt(r["expires_at"]) <= now
            ]
            for req in expired:
                req["status"] = "timed_out"
                req["decision_note"] = "No reply within 2 minutes"
                req["updated_at"] = utc_now_iso()
                hosp_name = self.state["hospitals"].get(req["hospital_id"], {}).get("name", "Hospital")
                self.state["events"].append(
                    {
                        "id": str(uuid.uuid4()),
                        "case_id": req["case_id"],
                        "hospital_id": req["hospital_id"],
                        "step_name": "TIMEOUT",
                        "status": "warn",
                        "message": f"No reply from {hosp_name} within 2 minutes — asking next qualifying hospital.",
                        "actor_id": user["id"],
                        "created_at": utc_now_iso(),
                    }
                )
                tried = {
                    r["hospital_id"]
                    for r in self.state["requests"].values()
                    if r["case_id"] == req["case_id"]
                    and r["status"] in ("rejected", "timed_out", "rerouted")
                }
                tried.add(req["hospital_id"])
                res, next_req = self._match_case_internal(
                    req["case_id"],
                    user,
                    osrm_base_url=osrm_base_url,
                    use_osrm=use_osrm,
                    excluded_hospital_ids=tried,
                )
                escalated.append(
                    {
                        "timed_out_request_id": req["id"],
                        "case_id": req["case_id"],
                        "matched_next": res["matched"],
                        "next_request": next_req,
                    }
                )
        return escalated

    def list_requests(
        self,
        user: dict[str, Any],
        token: str,
        *,
        osrm_base_url: str = "https://router.project-osrm.org",
        use_osrm: bool = True,
    ) -> list[dict[str, Any]]:
        self.process_expired_requests(user, token, osrm_base_url=osrm_base_url, use_osrm=use_osrm)
        role = user["role"]
        reqs = list(self.state["requests"].values())
        if role in ("doctor", "hospital_admin"):
            reqs = [r for r in reqs if r["hospital_id"] == user.get("hospital_id")]
        elif role not in ("ambulance", "super_admin"):
            raise HTTPException(403, "Access denied.")

        enriched = []
        for r in sorted(reqs, key=lambda x: x["created_at"], reverse=True):
            item = copy.deepcopy(r)
            c = self.state["cases"].get(r["case_id"], {})
            h = self.state["hospitals"].get(r["hospital_id"], {})
            item["case_code"] = c.get("case_code", "")
            item["patient_name"] = c.get("patient_name", "")
            item["age"] = c.get("age")
            item["injury_type"] = c.get("injury_type", "")
            item["final_severity"] = c.get("final_severity", "")
            item["blood_group"] = c.get("blood_group", "")
            item["needs_blood"] = c.get("needs_blood", False)
            item["case_status"] = c.get("status", "")
            item["hospital_name"] = h.get("name", "")
            enriched.append(item)
        return enriched

    def accept_request(
        self, request_id: str, note: str, user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        with self._tx_lock:
            req = self.state["requests"].get(request_id)
            if not req:
                raise HTTPException(404, "Hospital request not found.")
            if user["role"] in ("doctor", "hospital_admin") and req["hospital_id"] != user.get("hospital_id"):
                raise HTTPException(403, "You can only accept requests sent to your own hospital.")
            if req["status"] != "pending":
                raise HTTPException(409, f"Request is no longer pending (status: {req['status']}).")
            if parse_iso_dt(req["expires_at"]) <= utc_now():
                raise HTTPException(409, "Request has expired (2-minute reply window passed).")

            case = self.state["cases"].get(req["case_id"])
            if not case:
                raise HTTPException(404, "Emergency case not found.")
            if case["status"] in ("cancelled", "discharged"):
                raise HTTPException(409, f"Case is already {case['status']}.")

            hosp = self.state["hospitals"].get(req["hospital_id"])
            if not hosp:
                raise HTTPException(404, "Hospital not found.")

            # Validate ALL 3 resources BEFORE mutating ANY of them (all-or-nothing transaction)
            bed_type = "icu" if case["final_severity"] == "high" else "trauma"
            bed_field = "icu_beds_available" if bed_type == "icu" else "trauma_beds_available"
            if int(hosp[bed_field]) < 1:
                raise HTTPException(409, f"No free {bed_type.upper()} bed available at {hosp['name']}.")

            specialty = get_needed_specialty(case["injury_type"])
            avail_docs = sorted(
                [
                    d
                    for d in self.state["doctors"]
                    if d["hospital_id"] == hosp["id"]
                    and d["specialty"] == specialty
                    and d["is_available"]
                ],
                key=lambda x: x["full_name"],
            )
            if not avail_docs:
                raise HTTPException(409, f"No available {specialty} at {hosp['name']}.")
            chosen_doc = avail_docs[0]

            chosen_blood_row = None
            if case.get("needs_blood"):
                compat = get_compatible_blood_groups(case.get("blood_group") or "Unknown")
                for bg in compat:
                    row = next(
                        (
                            b
                            for b in self.state["blood_inventory"]
                            if b["hospital_id"] == hosp["id"]
                            and b["blood_group"] == bg
                            and int(b["units_available"]) >= 1
                        ),
                        None,
                    )
                    if row is not None:
                        chosen_blood_row = row
                        break
                if chosen_blood_row is None:
                    raise HTTPException(
                        409,
                        f"No compatible blood unit available for {case.get('blood_group')} at {hosp['name']}.",
                    )

            # Commit ALL 3 reservations atomically inside lock
            now_iso = utc_now_iso()
            hosp[bed_field] = int(hosp[bed_field]) - 1
            hosp["updated_at"] = now_iso

            # Sync one free bed card on the Bed Map to 'booked'
            free_bed = next(
                (
                    b
                    for b in self.state["beds"]
                    if b["hospital_id"] == hosp["id"]
                    and b["bed_type"] == bed_type
                    and b["status"] == "free"
                ),
                None,
            )
            if free_bed is not None:
                free_bed["status"] = "booked"
                free_bed["case_id"] = case["id"]
                free_bed["updated_at"] = now_iso

            chosen_doc["is_available"] = False
            chosen_doc["updated_at"] = now_iso

            blood_reserved = None
            blood_units = 0
            if chosen_blood_row is not None:
                chosen_blood_row["units_available"] = int(chosen_blood_row["units_available"]) - 1
                chosen_blood_row["updated_at"] = now_iso
                blood_reserved = chosen_blood_row["blood_group"]
                blood_units = 1

            req["status"] = "accepted"
            req["bed_type_reserved"] = bed_type
            req["blood_group_reserved"] = blood_reserved
            req["blood_units_reserved"] = blood_units
            req["doctor_id_reserved"] = chosen_doc["id"]
            req["decision_note"] = note
            req["decided_by"] = user["id"]
            req["updated_at"] = now_iso

            case["status"] = "accepted"
            case["assigned_hospital_id"] = hosp["id"]
            case["updated_at"] = now_iso

            blood_msg = f", and 1 unit of {blood_reserved} blood" if blood_units > 0 else ""
            self.state["events"].append(
                {
                    "id": str(uuid.uuid4()),
                    "case_id": case["id"],
                    "hospital_id": hosp["id"],
                    "step_name": "BOOKING",
                    "status": "ok",
                    "message": (
                        f"Accepted by {hosp['name']} — atomically reserved 1 {bed_type.upper()} bed, "
                        f"{chosen_doc['full_name']} ({chosen_doc['specialty']}){blood_msg}."
                    ),
                    "actor_id": user["id"],
                    "created_at": now_iso,
                }
            )
            return {
                "ok": True,
                "request_id": req["id"],
                "case_id": case["id"],
                "hospital_id": hosp["id"],
                "bed_type_reserved": bed_type,
                "blood_group_reserved": blood_reserved,
                "blood_units_reserved": blood_units,
                "doctor_id_reserved": chosen_doc["id"],
                "doctor_name": chosen_doc["full_name"],
            }

    def reject_request(
        self,
        request_id: str,
        note: str,
        user: dict[str, Any],
        token: str,
        *,
        osrm_base_url: str = "https://router.project-osrm.org",
        use_osrm: bool = True,
    ) -> dict[str, Any]:
        with self._tx_lock:
            req = self.state["requests"].get(request_id)
            if not req:
                raise HTTPException(404, "Hospital request not found.")
            if user["role"] in ("doctor", "hospital_admin") and req["hospital_id"] != user.get("hospital_id"):
                raise HTTPException(403, "You can only reject requests sent to your own hospital.")
            if req["status"] != "pending":
                raise HTTPException(409, f"Request is already {req['status']}.")

            now_iso = utc_now_iso()
            req["status"] = "rejected"
            req["decision_note"] = note
            req["decided_by"] = user["id"]
            req["updated_at"] = now_iso

            hosp_name = self.state["hospitals"].get(req["hospital_id"], {}).get("name", "Hospital")
            self.state["events"].append(
                {
                    "id": str(uuid.uuid4()),
                    "case_id": req["case_id"],
                    "hospital_id": req["hospital_id"],
                    "step_name": "DOCTOR_DECISION",
                    "status": "warn",
                    "message": (
                        f"Rejected by {hosp_name}"
                        + (f": {note}" if note else "")
                        + ". Asking next qualifying hospital."
                    ),
                    "actor_id": user["id"],
                    "created_at": now_iso,
                }
            )

            tried = {
                r["hospital_id"]
                for r in self.state["requests"].values()
                if r["case_id"] == req["case_id"]
                and r["status"] in ("rejected", "timed_out", "rerouted")
            }
            tried.add(req["hospital_id"])
            res, next_req = self._match_case_internal(
                req["case_id"],
                user,
                osrm_base_url=osrm_base_url,
                use_osrm=use_osrm,
                excluded_hospital_ids=tried,
            )
            return {
                "ok": True,
                "rejected_request_id": request_id,
                "failover": {"match": res, "next_request": next_req},
            }

    def release_case(
        self, case_id: str, new_status: str, reason: str, user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        if new_status not in ("cancelled", "discharged"):
            raise HTTPException(400, "Release status must be cancelled or discharged.")
        if new_status == "discharged" and user["role"] == "ambulance":
            raise HTTPException(403, "Only doctor, hospital_admin, or super_admin can discharge a patient.")

        with self._tx_lock:
            case = self.state["cases"].get(case_id)
            if not case:
                raise HTTPException(404, "Emergency case not found.")
            if user["role"] in ("doctor", "hospital_admin") and case.get("assigned_hospital_id") != user.get("hospital_id"):
                raise HTTPException(403, "You can only release resources for cases at your own hospital.")

            now_iso = utc_now_iso()
            released_count = 0
            for req in self.state["requests"].values():
                if req["case_id"] != case_id:
                    continue
                if req["status"] == "accepted":
                    hosp = self.state["hospitals"].get(req["hospital_id"])
                    if hosp:
                        if req["bed_type_reserved"] == "icu":
                            hosp["icu_beds_available"] = min(
                                int(hosp["icu_beds_total"]), int(hosp["icu_beds_available"]) + 1
                            )
                        elif req["bed_type_reserved"] == "trauma":
                            hosp["trauma_beds_available"] = min(
                                int(hosp["trauma_beds_total"]), int(hosp["trauma_beds_available"]) + 1
                            )
                        hosp["updated_at"] = now_iso

                        # Sync booked bed card back to 'free'
                        booked_bed = next(
                            (
                                b
                                for b in self.state["beds"]
                                if b["hospital_id"] == req["hospital_id"]
                                and b.get("case_id") == case_id
                            ),
                            None,
                        )
                        if booked_bed is not None:
                            booked_bed["status"] = "free"
                            booked_bed["case_id"] = None
                            booked_bed["updated_at"] = now_iso

                    if req["doctor_id_reserved"]:
                        doc = next(
                            (d for d in self.state["doctors"] if d["id"] == req["doctor_id_reserved"]),
                            None,
                        )
                        if doc:
                            doc["is_available"] = True
                            doc["updated_at"] = now_iso

                    if int(req.get("blood_units_reserved") or 0) > 0 and req.get("blood_group_reserved"):
                        b_row = next(
                            (
                                b
                                for b in self.state["blood_inventory"]
                                if b["hospital_id"] == req["hospital_id"]
                                and b["blood_group"] == req["blood_group_reserved"]
                            ),
                            None,
                        )
                        if b_row:
                            b_row["units_available"] = int(b_row["units_available"]) + int(
                                req["blood_units_reserved"]
                            )
                            b_row["updated_at"] = now_iso

                    req["status"] = "cancelled" if new_status == "cancelled" else "released"
                    if reason:
                        req["decision_note"] = reason
                    req["updated_at"] = now_iso
                    released_count += 1
                elif req["status"] == "pending":
                    req["status"] = "cancelled"
                    req["updated_at"] = now_iso

            case["status"] = new_status
            case["updated_at"] = now_iso
            self.state["events"].append(
                {
                    "id": str(uuid.uuid4()),
                    "case_id": case_id,
                    "hospital_id": case.get("assigned_hospital_id"),
                    "step_name": "RELEASE",
                    "status": "info",
                    "message": (
                        f"Case marked {new_status.upper()}"
                        + (f" ({reason})" if reason else "")
                        + f". Released {released_count} active hospital reservation(s)."
                    ),
                    "actor_id": user["id"],
                    "created_at": now_iso,
                }
            )
            return {
                "ok": True,
                "case_id": case_id,
                "new_status": new_status,
                "released_reservations": released_count,
            }

    def get_shadow_mode(self, user: dict[str, Any], token: str) -> dict[str, Any]:
        hospitals = list(self.state["hospitals"].values())
        cases = list(self.state["cases"].values())
        return compute_shadow_mode(hospitals, cases)

    def list_alerts(self, user: dict[str, Any], token: str, limit: int = 15) -> list[dict[str, Any]]:
        visible_cases = {c["id"]: c for c in self.list_cases(user, token)}
        alert_steps = {"REROUTE_ALERT", "TIMEOUT", "DOCTOR_DECISION", "ROUTING"}
        role = user["role"]
        out = []
        for ev in sorted(self.state["events"], key=lambda x: x["created_at"], reverse=True):
            if ev["step_name"] not in alert_steps or ev["status"] not in ("warn", "error"):
                continue
            if role in ("doctor", "hospital_admin"):
                if (
                    ev.get("hospital_id") != user.get("hospital_id")
                    and ev["case_id"] not in visible_cases
                ):
                    continue
            item = copy.deepcopy(ev)
            c = self.state["cases"].get(ev["case_id"], {})
            item["case_code"] = c.get("case_code", "")
            item["patient_name"] = c.get("patient_name", "")
            item["case_status"] = c.get("status", "")
            out.append(item)
            if len(out) >= limit:
                break
        return out

    def _reroute_cases_from_hospital_demo(
        self,
        hospital_id: str,
        hospital_name: str,
        user: dict[str, Any],
        *,
        osrm_base_url: str,
        use_osrm: bool,
        include_accepted: bool,
        icu_full: bool,
        trauma_full: bool,
    ) -> list[dict[str, Any]]:
        target_statuses = ACTIVE_INCOMING_STATUSES if include_accepted else {"awaiting_hospital"}
        rerouted_summary: list[dict[str, Any]] = []
        with self._tx_lock:
            affected = [
                c
                for c in self.state["cases"].values()
                if c.get("assigned_hospital_id") == hospital_id and c.get("status") in target_statuses
            ]
            for c in affected:
                needs_icu = (c.get("final_severity") or "").lower() == "high"
                if needs_icu and not icu_full:
                    continue
                if not needs_icu and not trauma_full:
                    continue

                now_iso = utc_now_iso()
                tried = {hospital_id}
                for r in self.state["requests"].values():
                    if r["case_id"] != c["id"]:
                        continue
                    if r["status"] in ("rejected", "timed_out", "rerouted"):
                        tried.add(r["hospital_id"])
                    if r["hospital_id"] == hospital_id and r["status"] in ("pending", "accepted"):
                        if r["status"] == "accepted":
                            # Release reserved doctor & blood on the full hospital (keep beds at 0!)
                            if r.get("doctor_id_reserved"):
                                doc = next(
                                    (d for d in self.state["doctors"] if d["id"] == r["doctor_id_reserved"]),
                                    None,
                                )
                                if doc:
                                    doc["is_available"] = True
                                    doc["updated_at"] = now_iso
                            if int(r.get("blood_units_reserved") or 0) > 0 and r.get("blood_group_reserved"):
                                b_row = next(
                                    (
                                        b
                                        for b in self.state["blood_inventory"]
                                        if b["hospital_id"] == hospital_id
                                        and b["blood_group"] == r["blood_group_reserved"]
                                    ),
                                    None,
                                )
                                if b_row:
                                    b_row["units_available"] = int(b_row["units_available"]) + int(
                                        r["blood_units_reserved"]
                                    )
                                    b_row["updated_at"] = now_iso
                        r["status"] = "rerouted"
                        r["decision_note"] = f"{hospital_name} became full — auto re-routed"
                        r["updated_at"] = now_iso

                self.state["events"].append(
                    {
                        "id": str(uuid.uuid4()),
                        "case_id": c["id"],
                        "hospital_id": hospital_id,
                        "step_name": "REROUTE_ALERT",
                        "status": "warn",
                        "message": (
                            f"ALERT: {hospital_name} became full! Released old booking for "
                            f"{c['case_code']} ({c['patient_name']}) and switching to next qualifying hospital."
                        ),
                        "actor_id": user["id"],
                        "created_at": utc_now_iso(),
                    }
                )

                res, _ = self._match_case_internal(
                    c["id"],
                    user,
                    osrm_base_url=osrm_base_url,
                    use_osrm=use_osrm,
                    excluded_hospital_ids=tried,
                )
                rec = res.get("recommended")
                rerouted_summary.append(
                    {
                        "case_id": c["id"],
                        "case_code": c["case_code"],
                        "patient_name": c["patient_name"],
                        "new_hospital_id": rec["hospital_id"] if rec else None,
                        "new_hospital_name": rec["hospital_name"] if rec else None,
                        "control_room_alert": bool(res.get("control_room_alert")),
                    }
                )
        return rerouted_summary

    def simulate_hospital_full(
        self,
        hospital_id: str,
        user: dict[str, Any],
        token: str,
        *,
        osrm_base_url: str = "https://router.project-osrm.org",
        use_osrm: bool = True,
    ) -> dict[str, Any]:
        with self._tx_lock:
            hosp = self.state["hospitals"].get(hospital_id)
            if not hosp:
                raise HTTPException(404, "Hospital not found.")
            hosp["icu_beds_available"] = 0
            hosp["trauma_beds_available"] = 0
            hosp["updated_at"] = utc_now_iso()
            hosp_name = hosp["name"]

        rerouted = self._reroute_cases_from_hospital_demo(
            hospital_id,
            hosp_name,
            user,
            osrm_base_url=osrm_base_url,
            use_osrm=use_osrm,
            include_accepted=True,
            icu_full=True,
            trauma_full=True,
        )
        return {
            "ok": True,
            "hospital_id": hospital_id,
            "hospital_name": hosp_name,
            "rerouted_count": len(rerouted),
            "rerouted_cases": rerouted,
        }

    def generate_case_handover(
        self,
        case_id: str,
        user: dict[str, Any],
        token: str,
        *,
        api_key: str = "",
        model: str = "gemini-3.5-flash-lite",
        allow_remote: bool = True,
    ) -> dict[str, Any]:
        detail = self.get_case_detail(case_id, user, token)
        case = self.state["cases"][detail["case"]["id"]]
        handover = generate_handover_draft(
            case,
            api_key=api_key,
            model=model,
            allow_remote=allow_remote,
        )
        now_iso = utc_now_iso()
        case["ai_handover_draft"] = handover["draft"]
        case["ai_is_fallback"] = handover["is_fallback"]
        case["updated_at"] = now_iso
        self.state["events"].append(
            {
                "id": str(uuid.uuid4()),
                "case_id": case_id,
                "hospital_id": case.get("assigned_hospital_id"),
                "step_name": "HANDOVER_DRAFT",
                "status": "info" if not handover["is_fallback"] else "warn",
                "message": (
                    f"Generated handover summary ({handover['label']}; model: {handover['model_used']})."
                ),
                "actor_id": user["id"],
                "created_at": now_iso,
            }
        )
        updated = self.get_case_detail(case_id, user, token)
        updated["handover"] = handover
        return updated

    def get_map_overview(self, user: dict[str, Any], token: str) -> dict[str, Any]:
        hospitals = self.list_hospitals(user, token)
        cases = self.list_cases(user, token)
        shadow = self.get_shadow_mode(user, token)
        alerts = self.list_alerts(user, token, limit=12)

        shadow_by_h = {h["hospital_id"]: h for h in shadow["hospitals"]}
        hosp_by_id = {h["id"]: h for h in hospitals}

        map_hospitals = []
        for h in hospitals:
            sm = shadow_by_h.get(h["id"], {})
            map_hospitals.append(
                {
                    "id": h["id"],
                    "name": h["name"],
                    "area": h["area"],
                    "phone": h["phone"],
                    "lat": h["lat"],
                    "lng": h["lng"],
                    "icu_beds_available": h["icu_beds_available"],
                    "icu_beds_total": h["icu_beds_total"],
                    "trauma_beds_available": h["trauma_beds_available"],
                    "trauma_beds_total": h["trauma_beds_total"],
                    "operating_rooms_available": h["operating_rooms_available"],
                    "ventilators_available": h["ventilators_available"],
                    "shadow_level": sm.get("level", "normal"),
                    "incoming_critical_cases": sm.get("incoming_critical_cases", 0),
                }
            )

        active_statuses = {"awaiting_hospital", "accepted", "en_route", "manual_control_room"}
        map_cases = []
        for c in cases:
            if c.get("status") not in active_statuses:
                continue
            target = hosp_by_id.get(c.get("assigned_hospital_id"))
            map_cases.append(
                {
                    "id": c["id"],
                    "case_code": c["case_code"],
                    "patient_name": c["patient_name"],
                    "injury_type": c["injury_type"],
                    "final_severity": c["final_severity"],
                    "status": c["status"],
                    "pickup_address": c["pickup_address"],
                    "pickup_lat": c["pickup_lat"],
                    "pickup_lng": c["pickup_lng"],
                    "assigned_hospital_id": c.get("assigned_hospital_id"),
                    "assigned_hospital_name": target["name"] if target else None,
                    "hospital_lat": target["lat"] if target else None,
                    "hospital_lng": target["lng"] if target else None,
                    "travel_minutes": c.get("travel_minutes"),
                    "travel_is_estimate": c.get("travel_is_estimate", True),
                    "match_reason": c.get("match_reason", ""),
                }
            )

        return {
            "hospitals": map_hospitals,
            "active_cases": map_cases,
            "alerts": alerts,
            "shadow_mode": shadow,
        }

    def run_mass_accident(
        self,
        incident_name: str,
        lat: float,
        lng: float,
        patient_count: int,
        user: dict[str, Any],
        token: str,
    ) -> dict[str, Any]:
        hospitals = self.list_hospitals(user, token)
        plan = build_mass_accident_plan(
            incident_name=incident_name,
            lat=lat,
            lng=lng,
            hospitals=hospitals,
            patient_count=patient_count,
            use_osrm=False,
        )

        batch_tag = secrets.token_hex(2).upper()
        now = utc_now()
        now_iso = now.isoformat()
        expires_at = (now + timedelta(seconds=REQUEST_TIMEOUT_SECONDS)).isoformat()
        inserted_cases: list[dict[str, Any]] = []

        with self._tx_lock:
            for item in plan:
                p = item["payload"]
                tr = item["triage"]
                mt = item["match"]
                rec = mt.get("recommended")
                cid = str(uuid.uuid4())
                rec_case = {
                    "id": cid,
                    "case_code": f"CLN-MC-{batch_tag}-{item['priority_order']:02d}",
                    "created_by": user["id"],
                    "patient_user_id": None,
                    **p,
                    "news2_score": tr["news2_score"],
                    "calculated_severity": tr["calculated_severity"],
                    "final_severity": tr["calculated_severity"],
                    "manual_assessment_required": tr["manual_assessment_required"],
                    "severity_override_reason": "",
                    "assigned_hospital_id": rec["hospital_id"] if rec else None,
                    "match_reason": rec["match_reason"] if rec else mt["control_room_message"],
                    "travel_minutes": rec["travel_minutes"] if rec else None,
                    "travel_is_estimate": rec["travel_is_estimate"] if rec else False,
                    "status": "awaiting_hospital" if rec else "manual_control_room",
                    "ai_handover_draft": "",
                    "ai_is_fallback": False,
                    "created_at": now_iso,
                    "updated_at": now_iso,
                }
                self.state["cases"][cid] = rec_case
                inserted_cases.append(copy.deepcopy(rec_case))

                if rec:
                    req_id = str(uuid.uuid4())
                    self.state["requests"][req_id] = {
                        "id": req_id,
                        "case_id": cid,
                        "hospital_id": rec["hospital_id"],
                        "status": "pending",
                        "bed_type_reserved": None,
                        "blood_group_reserved": None,
                        "blood_units_reserved": 0,
                        "doctor_id_reserved": None,
                        "match_reason": rec["match_reason"],
                        "decision_note": "",
                        "decided_by": None,
                        "expires_at": expires_at,
                        "created_at": now_iso,
                        "updated_at": now_iso,
                    }

                self.state["events"].append(
                    {
                        "id": str(uuid.uuid4()),
                        "case_id": cid,
                        "hospital_id": rec["hospital_id"] if rec else None,
                        "step_name": "TRIAGE",
                        "status": "error" if rec_case["final_severity"] == "high" else "warn" if rec_case["final_severity"] == "medium" else "ok",
                        "message": f"[Mass Accident #{item['priority_order']}] {tr['summary']}",
                        "actor_id": user["id"],
                        "created_at": now_iso,
                    }
                )
                self.state["events"].append(
                    {
                        "id": str(uuid.uuid4()),
                        "case_id": cid,
                        "hospital_id": rec["hospital_id"] if rec else None,
                        "step_name": "ROUTING",
                        "status": "ok" if rec else "error",
                        "message": (
                            f"[Mass Accident #{item['priority_order']}] Routed to {rec['hospital_name']} — {rec['match_reason']}"
                            if rec
                            else mt["control_room_message"]
                        ),
                        "actor_id": user["id"],
                        "created_at": now_iso,
                    }
                )

        return _summarize_mass_accident(incident_name, inserted_cases, plan, hospitals)

    def clear_mass_accident_demo(self, user: dict[str, Any], token: str) -> dict[str, Any]:
        mc_ids = [
            c["id"]
            for c in self.state["cases"].values()
            if str(c.get("case_code", "")).startswith("CLN-MC-")
            and c.get("status") not in ("cancelled", "discharged")
        ]
        for cid in mc_ids:
            self.release_case(cid, "cancelled", "Mass accident demo cleared", user, token)
        return {"ok": True, "cleared_count": len(mc_ids)}

    def link_patient_to_case(
        self, patient_email: str, case_id: str, user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        target = next(
            (u for u in self.state["users"].values() if u["email"] == patient_email), None
        )
        if not target:
            raise HTTPException(404, f"No user found with email '{patient_email}'.")
        if target["role"] != "patient":
            raise HTTPException(
                400,
                f"Account '{patient_email}' has role '{target['role']}'. Only 'patient' logins can be linked.",
            )
        case = self.state["cases"].get(case_id)
        if not case:
            raise HTTPException(404, "Emergency case not found.")
        if user["role"] == "hospital_admin" and case.get("assigned_hospital_id") != user.get("hospital_id"):
            raise HTTPException(403, "Hospital admin can only link cases assigned to their own hospital.")
        case["patient_user_id"] = target["id"]
        case["updated_at"] = utc_now_iso()
        self.state["events"].append(
            {
                "id": str(uuid.uuid4()),
                "case_id": case_id,
                "hospital_id": case.get("assigned_hospital_id"),
                "step_name": "PATIENT_LINK",
                "status": "ok",
                "message": f"Patient portal login ({patient_email}) linked by admin.",
                "created_at": utc_now_iso(),
            }
        )
        return {"ok": True, "case": copy.deepcopy(case), "patient_email": patient_email}

    def get_patient_portal(self, user: dict[str, Any], token: str) -> dict[str, Any]:
        linked_cases = [
            c for c in self.state["cases"].values() if c.get("patient_user_id") == user["id"]
        ]
        if not linked_cases:
            return {"linked": False}
        case = sorted(linked_cases, key=lambda x: x["created_at"], reverse=True)[0]
        hosp = None
        if case.get("assigned_hospital_id") and case["assigned_hospital_id"] in self.state["hospitals"]:
            h = self.state["hospitals"][case["assigned_hospital_id"]]
            hosp = {
                "id": h["id"],
                "name": h["name"],
                "area": h["area"],
                "address": h["address"],
                "phone": h["phone"],
            }
        events = [
            copy.deepcopy(e) for e in self.state["events"] if e["case_id"] == case["id"]
        ]
        events.sort(key=lambda x: x["created_at"], reverse=True)
        return {
            "linked": True,
            "case": copy.deepcopy(case),
            "hospital": hosp,
            "events": events,
            "discharge_summary": copy.deepcopy(self.state["discharge_summaries"].get(case["id"])),
        }

    def list_hospital_beds(self, hospital_id: str, user: dict[str, Any], token: str) -> dict[str, Any]:
        hosp = self.state["hospitals"].get(hospital_id)
        if not hosp:
            raise HTTPException(404, "Hospital not found.")
        visible_cases = {c["id"]: c for c in self.list_cases(user, token)}
        beds = []
        for b in sorted(
            [x for x in self.state["beds"] if x["hospital_id"] == hospital_id],
            key=lambda x: (x["bed_type"], x["bed_code"]),
        ):
            item = copy.deepcopy(b)
            c = visible_cases.get(b.get("case_id"))
            item["case_code"] = c["case_code"] if c else ""
            item["patient_name"] = c["patient_name"] if c else ""
            beds.append(item)
        return _build_bed_map_summary(hosp, beds)

    def update_bed_status(
        self,
        hospital_id: str,
        bed_id: str,
        status: str,
        case_id: Optional[str],
        user: dict[str, Any],
        token: str,
    ) -> dict[str, Any]:
        with self._tx_lock:
            hosp = self.state["hospitals"].get(hospital_id)
            if not hosp:
                raise HTTPException(404, "Hospital not found.")
            bed = next(
                (b for b in self.state["beds"] if b["id"] == bed_id and b["hospital_id"] == hospital_id),
                None,
            )
            if not bed:
                raise HTTPException(404, "Bed not found in this hospital.")
            now_iso = utc_now_iso()
            bed["status"] = status
            bed["case_id"] = case_id if status == "booked" else None
            bed["updated_at"] = now_iso

            # Sync real free counts to hospital record
            hosp_beds = [b for b in self.state["beds"] if b["hospital_id"] == hospital_id]
            hosp["icu_beds_available"] = sum(
                1 for b in hosp_beds if b["bed_type"] == "icu" and b["status"] == "free"
            )
            hosp["trauma_beds_available"] = sum(
                1 for b in hosp_beds if b["bed_type"] == "trauma" and b["status"] == "free"
            )
            hosp["updated_at"] = now_iso
        return self.list_hospital_beds(hospital_id, user, token)

    def get_patient_history(self, case_id: str, user: dict[str, Any], token: str) -> dict[str, Any]:
        detail = self.get_case_detail(case_id, user, token)
        entries = [
            copy.deepcopy(h)
            for h in self.state["history"]
            if h["case_id"] == case_id
        ]
        entries.sort(key=lambda x: x["created_at"], reverse=True)
        return _group_patient_history(detail["case"], detail["allergy_info"], entries)

    def add_patient_history_entry(
        self, case_id: str, payload: dict[str, Any], user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        detail = self.get_case_detail(case_id, user, token)
        case = detail["case"]
        now_iso = utc_now_iso()
        with self._tx_lock:
            self.state["history"].append(
                {
                    "id": str(uuid.uuid4()),
                    "case_id": case_id,
                    "entry_type": payload["entry_type"],
                    "title": payload["title"],
                    "details": payload.get("details", ""),
                    "recorded_at": payload.get("recorded_at", ""),
                    "recorded_by": user["id"],
                    "created_at": now_iso,
                }
            )
            self.state["events"].append(
                {
                    "id": str(uuid.uuid4()),
                    "case_id": case_id,
                    "hospital_id": case.get("assigned_hospital_id"),
                    "step_name": "HISTORY",
                    "status": "warn" if payload["entry_type"] == "allergy" else "info",
                    "message": f"Added {payload['entry_type']} record: {payload['title']}.",
                    "actor_id": user["id"],
                    "created_at": now_iso,
                }
            )
        return self.get_patient_history(case_id, user, token)

    def mark_case_arrived(self, case_id: str, user: dict[str, Any], token: str) -> dict[str, Any]:
        detail = self.get_case_detail(case_id, user, token)
        with self._tx_lock:
            case = self.state["cases"][detail["case"]["id"]]
            if case["status"] in ("cancelled", "discharged"):
                raise HTTPException(409, f"Cannot mark a {case['status']} case as arrived.")
            now_iso = utc_now_iso()
            case["status"] = "arrived"
            case["updated_at"] = now_iso
            self.state["events"].append(
                {
                    "id": str(uuid.uuid4()),
                    "case_id": case_id,
                    "hospital_id": case.get("assigned_hospital_id"),
                    "step_name": "ARRIVED",
                    "status": "ok",
                    "message": f"Patient arrived at ER (marked by {user.get('full_name') or user['email']}).",
                    "actor_id": user["id"],
                    "created_at": now_iso,
                }
            )
        return self.get_case_detail(case_id, user, token)

    def list_nurse_notes(self, case_id: str, user: dict[str, Any], token: str) -> dict[str, Any]:
        detail = self.get_case_detail(case_id, user, token)
        notes = [
            copy.deepcopy(n)
            for n in self.state["nurse_notes"]
            if n["case_id"] == case_id
        ]
        notes.sort(key=lambda x: x["created_at"], reverse=True)
        return {
            "case": detail["case"],
            "allergy_info": detail["allergy_info"],
            "notes": notes,
        }

    def add_nurse_note(
        self, case_id: str, payload: dict[str, Any], user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        detail = self.get_case_detail(case_id, user, token)
        case = detail["case"]
        author_name = user.get("full_name") or user["email"]
        now_iso = utc_now_iso()
        with self._tx_lock:
            self.state["nurse_notes"].append(
                {
                    "id": str(uuid.uuid4()),
                    "case_id": case_id,
                    "author_id": user["id"],
                    "author_name": author_name,
                    "shift": payload["shift"],
                    "summary": payload["summary"],
                    "watch_items": payload.get("watch_items", ""),
                    "created_at": now_iso,
                }
            )
            self.state["events"].append(
                {
                    "id": str(uuid.uuid4()),
                    "case_id": case_id,
                    "hospital_id": case.get("assigned_hospital_id"),
                    "step_name": "NURSE_HANDOVER",
                    "status": "info",
                    "message": f"[{payload['shift']} shift] Handover note added by {author_name}.",
                    "actor_id": user["id"],
                    "created_at": now_iso,
                }
            )
        return self.list_nurse_notes(case_id, user, token)

    def get_discharge_summary(self, case_id: str, user: dict[str, Any], token: str) -> dict[str, Any]:
        detail = self.get_case_detail(case_id, user, token)
        return {
            "case": detail["case"],
            "summary": copy.deepcopy(self.state["discharge_summaries"].get(case_id)),
        }

    def create_discharge_summary(
        self, case_id: str, payload: dict[str, Any], user: dict[str, Any], token: str
    ) -> dict[str, Any]:
        detail = self.get_case_detail(case_id, user, token)
        case = detail["case"]
        author_name = user.get("full_name") or user["email"]

        # Atomically release bed, blood, doctor and free the Bed Map tile
        release = self.release_case(
            case_id,
            "discharged",
            f"Discharge summary ({payload['outcome']})",
            user,
            token,
        )

        now_iso = utc_now_iso()
        with self._tx_lock:
            # Ensure any booked bed card for this case is freed even if booked directly on Bed Map
            for b in self.state["beds"]:
                if b.get("case_id") == case_id and b["status"] == "booked":
                    b["status"] = "free"
                    b["case_id"] = None
                    b["updated_at"] = now_iso
                    hosp = self.state["hospitals"].get(b["hospital_id"])
                    if hosp:
                        hosp_beds = [x for x in self.state["beds"] if x["hospital_id"] == hosp["id"]]
                        hosp["icu_beds_available"] = sum(
                            1 for x in hosp_beds if x["bed_type"] == "icu" and x["status"] == "free"
                        )
                        hosp["trauma_beds_available"] = sum(
                            1 for x in hosp_beds if x["bed_type"] == "trauma" and x["status"] == "free"
                        )

            saved = {
                "id": str(uuid.uuid4()),
                "case_id": case_id,
                "hospital_id": case.get("assigned_hospital_id"),
                "discharged_by": user["id"],
                "discharged_by_name": author_name,
                "outcome": payload["outcome"],
                "summary_text": payload["summary_text"],
                "follow_up_instructions": payload.get("follow_up_instructions", ""),
                "bed_freed": True,
                "created_at": now_iso,
            }
            self.state["discharge_summaries"][case_id] = saved
            self.state["events"].append(
                {
                    "id": str(uuid.uuid4()),
                    "case_id": case_id,
                    "hospital_id": case.get("assigned_hospital_id"),
                    "step_name": "DISCHARGE_SUMMARY",
                    "status": "ok",
                    "message": (
                        f"Discharge summary saved by {author_name} ({payload['outcome']}). "
                        "Booked bed & reserved resources released."
                    ),
                    "actor_id": user["id"],
                    "created_at": now_iso,
                }
            )

        updated = self.get_case_detail(case_id, user, token)
        return {
            "ok": True,
            "case": updated["case"],
            "summary": copy.deepcopy(saved),
            "release": release,
        }

    def list_hospital_medicines(
        self, hospital_id: str, user: dict[str, Any], token: str
    ) -> list[dict[str, Any]]:
        if hospital_id not in self.state["hospitals"]:
            raise HTTPException(404, "Hospital not found.")
        rows = [
            copy.deepcopy(m)
            for m in self.state["medicine_inventory"]
            if m["hospital_id"] == hospital_id
        ]
        rows.sort(key=lambda x: x["medicine_name"].lower())
        return rows

    def upsert_hospital_medicines(
        self, hospital_id: str, items: list[dict[str, Any]], user: dict[str, Any], token: str
    ) -> list[dict[str, Any]]:
        if hospital_id not in self.state["hospitals"]:
            raise HTTPException(404, "Hospital not found.")
        now_iso = utc_now_iso()
        with self._tx_lock:
            for item in items:
                name_lower = item["medicine_name"].lower()
                existing = next(
                    (
                        m
                        for m in self.state["medicine_inventory"]
                        if m["hospital_id"] == hospital_id
                        and m["medicine_name"].lower() == name_lower
                    ),
                    None,
                )
                if existing:
                    existing["medicine_name"] = item["medicine_name"]
                    existing["category"] = item.get("category", existing["category"])
                    existing["units_available"] = int(item["units_available"])
                    existing["min_threshold"] = int(item.get("min_threshold", existing["min_threshold"]))
                    existing["unit_label"] = item.get("unit_label", existing["unit_label"])
                    existing["updated_at"] = now_iso
                else:
                    self.state["medicine_inventory"].append(
                        {
                            "id": str(uuid.uuid4()),
                            "hospital_id": hospital_id,
                            "medicine_name": item["medicine_name"],
                            "category": item.get("category", "Emergency"),
                            "units_available": int(item["units_available"]),
                            "min_threshold": int(item.get("min_threshold", 5)),
                            "unit_label": item.get("unit_label", "units"),
                            "updated_at": now_iso,
                        }
                    )
        return self.list_hospital_medicines(hospital_id, user, token)

    def get_stock_alerts(
        self, user: dict[str, Any], token: str, hospital_id: Optional[str] = None
    ) -> dict[str, Any]:
        if hospital_id and hospital_id not in self.state["hospitals"]:
            raise HTTPException(404, "Hospital not found.")
        result = compute_stock_alerts(
            list(self.state["hospitals"].values()),
            self.state["blood_inventory"],
            self.state["medicine_inventory"],
            hospital_id=hospital_id,
        )
        result["medicine_table_missing"] = False
        return result

    def record_audit(
        self,
        user: dict[str, Any],
        token: str,
        action: str,
        entity_type: str,
        entity_id: str = "",
        details: Optional[dict[str, Any]] = None,
    ) -> None:
        entry = {
            "id": str(uuid.uuid4()),
            "actor_id": user.get("id"),
            "actor_role": user.get("role", "anonymous"),
            "actor_email": user.get("email", ""),
            "action": action,
            "entity_type": entity_type,
            "entity_id": str(entity_id or ""),
            "details": copy.deepcopy(details or {}),
            "created_at": utc_now_iso(),
        }
        with self._tx_lock:
            self.state["audit_logs"].append(entry)

    def list_audit_logs(
        self,
        user: dict[str, Any],
        token: str,
        *,
        limit: int = 100,
        action_prefix: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 200))
        role = user.get("role")
        uid = user.get("id")
        if role not in ("super_admin", "hospital_admin"):
            raise HTTPException(403, "Only Hospital Admins and Super Admins can view audit logs.")

        rows = []
        for entry in reversed(self.state["audit_logs"]):
            if role == "hospital_admin" and entry.get("actor_id") != uid:
                continue
            act = str(entry.get("action") or "")
            if action_prefix == "view" and not act.startswith("view_"):
                continue
            if action_prefix == "change" and act.startswith("view_"):
                continue
            rows.append(copy.deepcopy(entry))
            if len(rows) >= safe_limit:
                break
        return rows
