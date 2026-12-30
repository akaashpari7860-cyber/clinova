"""Clinova FastAPI application — Phase 1.

Prototype - fake data - not for real medical use.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from fastapi import Depends, FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles

from backend.auth import (
    AuthContext,
    ensure_hospital_scope,
    ensure_hospital_staff_scope,
    get_auth_context,
    get_store,
    require_roles,
)
from backend.config import PROTOTYPE_BANNER, Settings, load_settings
from backend.matching import fetch_route_geometry
from backend.queue_service import build_emergency_queue
from backend.schemas import (
    AmbulanceCaseCreateRequest,
    BedStatusUpdateRequest,
    BloodGroup,
    BloodUpdateRequest,
    CreateStaffRequest,
    DischargeSummaryCreateRequest,
    DoctorCreateRequest,
    DoctorUpdateRequest,
    EquipmentUpdateRequest,
    HospitalCapacityUpdateRequest,
    HospitalCreateRequest,
    LinkPatientRequest,
    LoginRequest,
    MassAccidentRequest,
    MedicineStockUpdateRequest,
    NurseNoteCreateRequest,
    PatientHistoryCreateRequest,
    ReleaseCaseRequest,
    RequestDecisionRequest,
    SeverityOverrideRequest,
    SignupRequest,
    UpdateUserRoleRequest,
)
from backend.storage import DataStore, DemoStore, SupabaseStore

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


def create_app(settings: Settings | None = None, store_override: DataStore | None = None) -> FastAPI:
    cfg = settings or load_settings()

    app = FastAPI(
        title="Clinova — Emergency & Trauma Coordination (Prototype)",
        version="0.1.0",
    )

    if store_override is not None:
        app.state.store = store_override
    elif cfg.demo_mode:
        app.state.store = DemoStore()
    elif cfg.supabase_configured:
        app.state.store = SupabaseStore(cfg)
    else:
        app.state.store = None

    app.state.settings = cfg

    # -------------------- Health & Public Config --------------------
    @app.get("/api/health")
    def health() -> dict[str, Any]:
        store = app.state.store
        mode = store.mode if store is not None else "unconfigured"
        return {
            "status": "ok" if store is not None else "needs_setup",
            "mode": mode,
            "prototype_banner": PROTOTYPE_BANNER,
            "message": (
                "Clinova backend is running."
                if store is not None
                else "Supabase is not configured yet. Follow README.md to add .env."
            ),
        }

    @app.get("/api/config")
    def public_config() -> dict[str, Any]:
        store = app.state.store
        mode = store.mode if store is not None else "unconfigured"
        return {
            "mode": mode,
            "ready": store is not None,
            "prototype_banner": PROTOTYPE_BANNER,
            "demo_hint": (
                "Demo mode active (local fake accounts available for testing)."
                if mode == "demo"
                else ""
            ),
        }

    # -------------------- Authentication --------------------
    @app.post("/api/auth/signup")
    def signup(body: SignupRequest, store: DataStore = Depends(get_store)) -> dict[str, Any]:
        """Public signup ALWAYS creates a 'patient' account only."""
        return store.signup_patient(body.email, body.password, body.full_name)

    @app.post("/api/auth/login")
    def login(body: LoginRequest, store: DataStore = Depends(get_store)) -> dict[str, Any]:
        return store.login(body.email, body.password)

    @app.get("/api/auth/me")
    def me(ctx: AuthContext = Depends(get_auth_context)) -> dict[str, Any]:
        return ctx.user

    # -------------------- Hospitals & Capacity --------------------
    @app.get("/api/hospitals")
    def list_hospitals(
        ctx: AuthContext = Depends(
            require_roles("ambulance", "doctor", "hospital_admin", "super_admin")
        ),
        store: DataStore = Depends(get_store),
    ) -> list[dict[str, Any]]:
        return store.list_hospitals(ctx.user, ctx.token)

    @app.post("/api/hospitals", status_code=201)
    def create_hospital(
        body: HospitalCreateRequest,
        ctx: AuthContext = Depends(require_roles("super_admin")),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        return store.create_hospital(body.model_dump(), ctx.user, ctx.token)

    @app.patch("/api/hospitals/{hospital_id}/capacity")
    def update_capacity(
        hospital_id: str,
        body: HospitalCapacityUpdateRequest,
        ctx: AuthContext = Depends(require_roles("hospital_admin", "super_admin")),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        ensure_hospital_scope(ctx, hospital_id)
        return store.update_hospital_capacity(
            hospital_id,
            body.model_dump(),
            ctx.user,
            ctx.token,
            osrm_base_url=cfg.osrm_base_url,
            use_osrm=(cfg.app_env != "test"),
        )

    @app.post("/api/hospitals/{hospital_id}/simulate-full")
    def simulate_hospital_full(
        hospital_id: str,
        ctx: AuthContext = Depends(require_roles("hospital_admin", "super_admin")),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        """Demo trigger: marks hospital beds full, releases bookings, and live re-routes cases."""
        ensure_hospital_scope(ctx, hospital_id)
        return store.simulate_hospital_full(
            hospital_id,
            ctx.user,
            ctx.token,
            osrm_base_url=cfg.osrm_base_url,
            use_osrm=(cfg.app_env != "test"),
        )

    @app.put("/api/hospitals/{hospital_id}/blood/{blood_group}")
    def update_blood(
        hospital_id: str,
        blood_group: BloodGroup,
        body: BloodUpdateRequest,
        ctx: AuthContext = Depends(require_roles("hospital_admin", "super_admin")),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        ensure_hospital_scope(ctx, hospital_id)
        return store.update_blood(
            hospital_id, blood_group, body.units_available, ctx.user, ctx.token
        )

    @app.post("/api/hospitals/{hospital_id}/doctors", status_code=201)
    def add_doctor(
        hospital_id: str,
        body: DoctorCreateRequest,
        ctx: AuthContext = Depends(require_roles("hospital_admin", "super_admin")),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        ensure_hospital_scope(ctx, hospital_id)
        return store.create_doctor(hospital_id, body.model_dump(), ctx.user, ctx.token)

    @app.patch("/api/hospitals/{hospital_id}/doctors/{doctor_id}")
    def toggle_doctor(
        hospital_id: str,
        doctor_id: str,
        body: DoctorUpdateRequest,
        ctx: AuthContext = Depends(require_roles("hospital_admin", "super_admin")),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        ensure_hospital_scope(ctx, hospital_id)
        return store.update_doctor(hospital_id, doctor_id, body.is_available, ctx.user, ctx.token)

    @app.put("/api/hospitals/{hospital_id}/equipment")
    def update_equipment(
        hospital_id: str,
        body: EquipmentUpdateRequest,
        ctx: AuthContext = Depends(require_roles("hospital_admin", "super_admin")),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        ensure_hospital_scope(ctx, hospital_id)
        return store.upsert_equipment(hospital_id, body.model_dump(), ctx.user, ctx.token)

    # -------------------- Medicine Stock & Low-Stock Alerts --------------------
    @app.get("/api/hospitals/{hospital_id}/medicines")
    def list_hospital_medicines(
        hospital_id: str,
        ctx: AuthContext = Depends(
            require_roles("ambulance", "doctor", "hospital_admin", "super_admin")
        ),
        store: DataStore = Depends(get_store),
    ) -> list[dict[str, Any]]:
        return store.list_hospital_medicines(hospital_id, ctx.user, ctx.token)

    @app.put("/api/hospitals/{hospital_id}/medicines")
    def update_hospital_medicines(
        hospital_id: str,
        body: MedicineStockUpdateRequest,
        ctx: AuthContext = Depends(require_roles("hospital_admin", "super_admin")),
        store: DataStore = Depends(get_store),
    ) -> list[dict[str, Any]]:
        ensure_hospital_scope(ctx, hospital_id)
        return store.upsert_hospital_medicines(
            hospital_id,
            [item.model_dump() for item in body.items],
            ctx.user,
            ctx.token,
        )

    @app.get("/api/stock-alerts")
    def get_stock_alerts(
        hospital_id: Optional[str] = None,
        ctx: AuthContext = Depends(
            require_roles("ambulance", "doctor", "hospital_admin", "super_admin")
        ),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        return store.get_stock_alerts(ctx.user, ctx.token, hospital_id=hospital_id)

    # -------------------- Bed Map (free, booked, cleaning) --------------------
    @app.get("/api/hospitals/{hospital_id}/beds")
    def list_hospital_beds(
        hospital_id: str,
        ctx: AuthContext = Depends(
            require_roles("ambulance", "doctor", "hospital_admin", "super_admin")
        ),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        return store.list_hospital_beds(hospital_id, ctx.user, ctx.token)

    @app.patch("/api/hospitals/{hospital_id}/beds/{bed_id}")
    def update_bed_status(
        hospital_id: str,
        bed_id: str,
        body: BedStatusUpdateRequest,
        ctx: AuthContext = Depends(require_roles("doctor", "hospital_admin", "super_admin")),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        ensure_hospital_staff_scope(ctx, hospital_id)
        return store.update_bed_status(
            hospital_id, bed_id, body.status, body.case_id, ctx.user, ctx.token
        )

    # -------------------- Cases (Role-Scoped) --------------------
    @app.get("/api/cases")
    def list_cases(
        ctx: AuthContext = Depends(
            require_roles("ambulance", "doctor", "hospital_admin", "super_admin", "patient")
        ),
        store: DataStore = Depends(get_store),
    ) -> list[dict[str, Any]]:
        return store.list_cases(ctx.user, ctx.token)

    @app.post("/api/cases", status_code=201)
    def create_case(
        body: AmbulanceCaseCreateRequest,
        ctx: AuthContext = Depends(require_roles("ambulance", "super_admin")),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        created = store.create_case(body.model_dump(), ctx.user, ctx.token)
        # Immediately run deterministic hospital matching & BED/BLOOD/DOCTOR/ROUTING checks
        return store.match_case_hospital(
            created["case"]["id"],
            ctx.user,
            ctx.token,
            osrm_base_url=cfg.osrm_base_url,
            use_osrm=(cfg.app_env != "test"),
        )

    @app.get("/api/cases/{case_id}")
    def get_case_detail(
        case_id: str,
        ctx: AuthContext = Depends(
            require_roles("ambulance", "doctor", "hospital_admin", "super_admin", "patient")
        ),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        return store.get_case_detail(case_id, ctx.user, ctx.token)

    @app.post("/api/cases/{case_id}/match")
    def match_case_hospital(
        case_id: str,
        ctx: AuthContext = Depends(require_roles("ambulance", "super_admin")),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        return store.match_case_hospital(
            case_id,
            ctx.user,
            ctx.token,
            osrm_base_url=cfg.osrm_base_url,
            use_osrm=(cfg.app_env != "test"),
        )

    @app.post("/api/cases/{case_id}/handover-draft")
    def generate_handover(
        case_id: str,
        ctx: AuthContext = Depends(
            require_roles("ambulance", "doctor", "hospital_admin", "super_admin")
        ),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        return store.generate_case_handover(
            case_id,
            ctx.user,
            ctx.token,
            api_key=cfg.gemini_api_key,
            model=cfg.gemini_model,
            allow_remote=(cfg.app_env != "test"),
        )

    # -------------------- Patient History (visits, allergies, medicines) --------------------
    @app.get("/api/cases/{case_id}/history")
    def get_patient_history(
        case_id: str,
        ctx: AuthContext = Depends(
            require_roles("ambulance", "doctor", "hospital_admin", "super_admin", "patient")
        ),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        return store.get_patient_history(case_id, ctx.user, ctx.token)

    @app.post("/api/cases/{case_id}/history", status_code=201)
    def add_patient_history_entry(
        case_id: str,
        body: PatientHistoryCreateRequest,
        ctx: AuthContext = Depends(
            require_roles("ambulance", "doctor", "hospital_admin", "super_admin")
        ),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        return store.add_patient_history_entry(case_id, body.model_dump(), ctx.user, ctx.token)

    # -------------------- Nurse Handover Notes (Staff Only) --------------------
    @app.get("/api/cases/{case_id}/nurse-notes")
    def list_nurse_notes(
        case_id: str,
        ctx: AuthContext = Depends(
            require_roles("ambulance", "doctor", "hospital_admin", "super_admin")
        ),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        return store.list_nurse_notes(case_id, ctx.user, ctx.token)

    @app.post("/api/cases/{case_id}/nurse-notes", status_code=201)
    def add_nurse_note(
        case_id: str,
        body: NurseNoteCreateRequest,
        ctx: AuthContext = Depends(
            require_roles("ambulance", "doctor", "hospital_admin", "super_admin")
        ),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        return store.add_nurse_note(case_id, body.model_dump(), ctx.user, ctx.token)

    @app.patch("/api/cases/{case_id}/severity")
    def raise_case_severity(
        case_id: str,
        body: SeverityOverrideRequest,
        ctx: AuthContext = Depends(
            require_roles("ambulance", "doctor", "hospital_admin", "super_admin")
        ),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        return store.raise_case_severity(
            case_id, body.new_severity, body.reason, ctx.user, ctx.token
        )

    @app.post("/api/cases/{case_id}/cancel")
    def cancel_case(
        case_id: str,
        body: ReleaseCaseRequest = ReleaseCaseRequest(),
        ctx: AuthContext = Depends(
            require_roles("ambulance", "doctor", "hospital_admin", "super_admin")
        ),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        return store.release_case(case_id, "cancelled", body.reason, ctx.user, ctx.token)

    @app.post("/api/cases/{case_id}/discharge")
    def discharge_case(
        case_id: str,
        body: ReleaseCaseRequest = ReleaseCaseRequest(),
        ctx: AuthContext = Depends(require_roles("doctor", "hospital_admin", "super_admin")),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        return store.release_case(case_id, "discharged", body.reason, ctx.user, ctx.token)

    @app.get("/api/cases/{case_id}/discharge-summary")
    def get_discharge_summary(
        case_id: str,
        ctx: AuthContext = Depends(
            require_roles("ambulance", "doctor", "hospital_admin", "super_admin", "patient")
        ),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        return store.get_discharge_summary(case_id, ctx.user, ctx.token)

    @app.post("/api/cases/{case_id}/discharge-summary", status_code=201)
    def create_discharge_summary(
        case_id: str,
        body: DischargeSummaryCreateRequest,
        ctx: AuthContext = Depends(require_roles("doctor", "hospital_admin", "super_admin")),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        return store.create_discharge_summary(case_id, body.model_dump(), ctx.user, ctx.token)

    @app.post("/api/cases/{case_id}/arrive")
    def mark_case_arrived(
        case_id: str,
        ctx: AuthContext = Depends(
            require_roles("ambulance", "doctor", "hospital_admin", "super_admin")
        ),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        return store.mark_case_arrived(case_id, ctx.user, ctx.token)

    # -------------------- Emergency Queue (Sorted by Priority) --------------------
    @app.get("/api/queue")
    def get_emergency_queue(
        hospital_id: str | None = None,
        severity: str | None = None,
        ctx: AuthContext = Depends(
            require_roles("ambulance", "doctor", "hospital_admin", "super_admin")
        ),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        effective_hid = hospital_id
        if ctx.user["role"] in ("doctor", "hospital_admin"):
            effective_hid = ctx.user.get("hospital_id")
        cases = store.list_cases(ctx.user, ctx.token)
        hospitals = store.list_hospitals(ctx.user, ctx.token)
        return build_emergency_queue(
            cases,
            hospitals,
            hospital_id=effective_hid,
            severity_filter=severity,
        )

    # -------------------- Hospital Requests & Atomic Booking --------------------
    @app.get("/api/requests")
    def list_requests(
        ctx: AuthContext = Depends(
            require_roles("ambulance", "doctor", "hospital_admin", "super_admin")
        ),
        store: DataStore = Depends(get_store),
    ) -> list[dict[str, Any]]:
        return store.list_requests(
            ctx.user,
            ctx.token,
            osrm_base_url=cfg.osrm_base_url,
            use_osrm=(cfg.app_env != "test"),
        )

    @app.post("/api/requests/check-timeouts")
    def check_timeouts(
        ctx: AuthContext = Depends(
            require_roles("ambulance", "doctor", "hospital_admin", "super_admin")
        ),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        escalated = store.process_expired_requests(
            ctx.user,
            ctx.token,
            osrm_base_url=cfg.osrm_base_url,
            use_osrm=(cfg.app_env != "test"),
        )
        return {"escalated_count": len(escalated), "escalated": escalated}

    @app.post("/api/requests/{request_id}/accept")
    def accept_request(
        request_id: str,
        body: RequestDecisionRequest = RequestDecisionRequest(),
        ctx: AuthContext = Depends(require_roles("doctor", "hospital_admin", "super_admin")),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        return store.accept_request(request_id, body.note, ctx.user, ctx.token)

    @app.post("/api/requests/{request_id}/reject")
    def reject_request(
        request_id: str,
        body: RequestDecisionRequest = RequestDecisionRequest(),
        ctx: AuthContext = Depends(require_roles("doctor", "hospital_admin", "super_admin")),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        return store.reject_request(
            request_id,
            body.note,
            ctx.user,
            ctx.token,
            osrm_base_url=cfg.osrm_base_url,
            use_osrm=(cfg.app_env != "test"),
        )

    # -------------------- Shadow Mode & Live Alerts --------------------
    @app.get("/api/shadow-mode")
    def shadow_mode(
        ctx: AuthContext = Depends(
            require_roles("ambulance", "doctor", "hospital_admin", "super_admin")
        ),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        return store.get_shadow_mode(ctx.user, ctx.token)

    @app.get("/api/alerts")
    def list_alerts(
        ctx: AuthContext = Depends(
            require_roles("ambulance", "doctor", "hospital_admin", "super_admin")
        ),
        store: DataStore = Depends(get_store),
    ) -> list[dict[str, Any]]:
        return store.list_alerts(ctx.user, ctx.token)

    # -------------------- Live Map & Mass Accident Mode --------------------
    @app.get("/api/map/overview")
    def map_overview(
        ctx: AuthContext = Depends(
            require_roles("ambulance", "doctor", "hospital_admin", "super_admin")
        ),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        return store.get_map_overview(ctx.user, ctx.token)

    @app.get("/api/map/route")
    def map_route(
        from_lat: float,
        from_lng: float,
        to_lat: float,
        to_lng: float,
        ctx: AuthContext = Depends(
            require_roles("ambulance", "doctor", "hospital_admin", "super_admin")
        ),
    ) -> dict[str, Any]:
        if not (-90 <= from_lat <= 90 and -90 <= to_lat <= 90 and -180 <= from_lng <= 180 and -180 <= to_lng <= 180):
            raise HTTPException(422, "Coordinates must be valid latitude/longitude values.")
        return fetch_route_geometry(
            from_lat,
            from_lng,
            to_lat,
            to_lng,
            osrm_base_url=cfg.osrm_base_url,
            use_osrm=(cfg.app_env != "test"),
        )

    @app.post("/api/mass-accident/simulate", status_code=201)
    def simulate_mass_accident(
        body: MassAccidentRequest = MassAccidentRequest(),
        ctx: AuthContext = Depends(require_roles("ambulance", "super_admin")),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        return store.run_mass_accident(
            body.incident_name,
            body.lat,
            body.lng,
            body.patient_count,
            ctx.user,
            ctx.token,
        )

    @app.post("/api/mass-accident/clear-demo")
    def clear_mass_accident(
        ctx: AuthContext = Depends(require_roles("ambulance", "super_admin")),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        return store.clear_mass_accident_demo(ctx.user, ctx.token)

    # -------------------- Admin & Patient Linking --------------------
    @app.get("/api/admin/users")
    def list_users(
        ctx: AuthContext = Depends(require_roles("hospital_admin", "super_admin")),
        store: DataStore = Depends(get_store),
    ) -> list[dict[str, Any]]:
        return store.list_users(ctx.user, ctx.token)

    @app.post("/api/admin/users", status_code=201)
    def create_staff(
        body: CreateStaffRequest,
        ctx: AuthContext = Depends(require_roles("super_admin")),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        return store.create_staff_user(body.model_dump(), ctx.user, ctx.token)

    @app.patch("/api/admin/users/{user_id}")
    def update_user_role(
        user_id: str,
        body: UpdateUserRoleRequest,
        ctx: AuthContext = Depends(require_roles("super_admin")),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        if user_id == ctx.user["id"] and body.role != "super_admin":
            raise HTTPException(400, "You cannot remove your own super_admin role.")
        return store.update_user_role(user_id, body.model_dump(), ctx.user, ctx.token)

    @app.post("/api/admin/link-patient")
    def link_patient(
        body: LinkPatientRequest,
        ctx: AuthContext = Depends(require_roles("hospital_admin", "super_admin")),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        return store.link_patient_to_case(body.patient_email, body.case_id, ctx.user, ctx.token)

    # -------------------- Patient Portal --------------------
    @app.get("/api/patient/me")
    def patient_portal(
        ctx: AuthContext = Depends(require_roles("patient")),
        store: DataStore = Depends(get_store),
    ) -> dict[str, Any]:
        return store.get_patient_portal(ctx.user, ctx.token)

    # -------------------- Static Frontend --------------------
    if FRONTEND_DIR.exists():
        app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")

    return app


app = create_app()
