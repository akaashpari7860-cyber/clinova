"""Pydantic request and response schemas for Clinova Phase 1."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

RoleName = Literal["ambulance", "doctor", "hospital_admin", "super_admin", "patient"]
BloodGroup = Literal["O-", "O+", "A-", "A+", "B-", "B+", "AB-", "AB+"]
PatientBloodGroup = Literal["O-", "O+", "A-", "A+", "B-", "B+", "AB-", "AB+", "Unknown"]
SexOption = Literal["male", "female", "other", "unknown"]
ConsciousnessOption = Literal["alert", "confusion", "voice", "pain", "unresponsive"]

INJURY_TYPES = (
    "Road Traffic Accident",
    "Head / Brain Injury",
    "Chest Pain / Cardiac",
    "Severe Burns",
    "Fracture / Orthopedic Trauma",
    "Severe Bleeding / Stab Wound",
    "Breathing Difficulty / Respiratory",
    "Stroke / Neurological",
    "General Emergency",
)


class SignupRequest(BaseModel):
    """Public signup schema. Forbids extra fields like 'role'."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(..., min_length=5, max_length=254)
    password: str = Field(..., min_length=6, max_length=128)
    full_name: str = Field(..., min_length=2, max_length=120)

    @model_validator(mode="after")
    def clean_fields(self) -> "SignupRequest":
        self.email = self.email.strip().lower()
        self.full_name = self.full_name.strip()
        if "@" not in self.email or "." not in self.email.split("@")[-1]:
            raise ValueError("Please enter a valid email address.")
        if not self.full_name:
            raise ValueError("Full name is required.")
        return self


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(..., min_length=5, max_length=254)
    password: str = Field(..., min_length=1, max_length=128)

    @model_validator(mode="after")
    def normalize_email(self) -> "LoginRequest":
        self.email = self.email.strip().lower()
        return self


class CreateStaffRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(..., min_length=5, max_length=254)
    password: str = Field(..., min_length=6, max_length=128)
    full_name: str = Field(..., min_length=2, max_length=120)
    role: RoleName
    hospital_id: Optional[str] = None

    @model_validator(mode="after")
    def check_hospital_rule(self) -> "CreateStaffRequest":
        self.email = self.email.strip().lower()
        self.full_name = self.full_name.strip()
        if "@" not in self.email or "." not in self.email.split("@")[-1]:
            raise ValueError("Please enter a valid email address.")
        if self.role in ("doctor", "hospital_admin") and not self.hospital_id:
            raise ValueError("Doctor and Hospital Admin accounts must belong to a hospital.")
        if self.role in ("ambulance", "super_admin", "patient"):
            self.hospital_id = None
        return self


class UpdateUserRoleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: RoleName
    hospital_id: Optional[str] = None
    full_name: Optional[str] = Field(default=None, min_length=2, max_length=120)

    @model_validator(mode="after")
    def check_hospital_rule(self) -> "UpdateUserRoleRequest":
        if self.role in ("doctor", "hospital_admin") and not self.hospital_id:
            raise ValueError("Doctor and Hospital Admin accounts must belong to a hospital.")
        if self.role in ("ambulance", "super_admin", "patient"):
            self.hospital_id = None
        return self


class LinkPatientRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    patient_email: str = Field(..., min_length=5, max_length=254)
    case_id: str = Field(..., min_length=5, max_length=64)

    @model_validator(mode="after")
    def normalize(self) -> "LinkPatientRequest":
        self.patient_email = self.patient_email.strip().lower()
        self.case_id = self.case_id.strip()
        return self


class HospitalCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=3, max_length=140)
    area: str = Field(..., min_length=2, max_length=100)
    address: str = Field(default="", max_length=240)
    phone: str = Field(default="", max_length=40)
    lat: float = Field(..., ge=-90.0, le=90.0)
    lng: float = Field(..., ge=-180.0, le=180.0)
    icu_beds_total: int = Field(..., ge=0, le=500)
    icu_beds_available: int = Field(..., ge=0, le=500)
    trauma_beds_total: int = Field(..., ge=0, le=500)
    trauma_beds_available: int = Field(..., ge=0, le=500)
    operating_rooms_total: int = Field(..., ge=0, le=100)
    operating_rooms_available: int = Field(..., ge=0, le=100)
    ventilators_total: int = Field(..., ge=0, le=500)
    ventilators_available: int = Field(..., ge=0, le=500)

    @model_validator(mode="after")
    def check_bounds(self) -> "HospitalCreateRequest":
        pairs = [
            ("ICU beds", self.icu_beds_available, self.icu_beds_total),
            ("Trauma beds", self.trauma_beds_available, self.trauma_beds_total),
            ("Operating rooms", self.operating_rooms_available, self.operating_rooms_total),
            ("Ventilators", self.ventilators_available, self.ventilators_total),
        ]
        for label, avail, total in pairs:
            if avail > total:
                raise ValueError(f"{label} available ({avail}) cannot exceed total ({total}).")
        return self


class HospitalCapacityUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    icu_beds_total: int = Field(..., ge=0, le=500)
    icu_beds_available: int = Field(..., ge=0, le=500)
    trauma_beds_total: int = Field(..., ge=0, le=500)
    trauma_beds_available: int = Field(..., ge=0, le=500)
    operating_rooms_total: int = Field(..., ge=0, le=100)
    operating_rooms_available: int = Field(..., ge=0, le=100)
    ventilators_total: int = Field(..., ge=0, le=500)
    ventilators_available: int = Field(..., ge=0, le=500)

    @model_validator(mode="after")
    def check_bounds(self) -> "HospitalCapacityUpdateRequest":
        pairs = [
            ("ICU beds", self.icu_beds_available, self.icu_beds_total),
            ("Trauma beds", self.trauma_beds_available, self.trauma_beds_total),
            ("Operating rooms", self.operating_rooms_available, self.operating_rooms_total),
            ("Ventilators", self.ventilators_available, self.ventilators_total),
        ]
        for label, avail, total in pairs:
            if avail > total:
                raise ValueError(f"{label} available ({avail}) cannot exceed total ({total}).")
        return self


class BloodUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    units_available: int = Field(..., ge=0, le=500)


class DoctorCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(..., min_length=2, max_length=120)
    specialty: str = Field(..., min_length=2, max_length=80)
    is_available: bool = True


class DoctorUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_available: bool


class EquipmentUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    equipment_name: str = Field(..., min_length=2, max_length=80)
    total_count: int = Field(..., ge=0, le=200)
    available_count: int = Field(..., ge=0, le=200)

    @model_validator(mode="after")
    def check_bounds(self) -> "EquipmentUpdateRequest":
        if self.available_count > self.total_count:
            raise ValueError("Available equipment cannot exceed total count.")
        return self


class AmbulanceCaseCreateRequest(BaseModel):
    """Ambulance intake form schema. Strictly rejects impossible physiological values."""

    model_config = ConfigDict(extra="forbid")

    patient_name: str = Field(..., min_length=2, max_length=120)
    age: int = Field(..., ge=0, le=130)
    sex: SexOption
    is_pregnant: bool = False
    injury_type: str = Field(..., min_length=2, max_length=100)
    injury_notes: str = Field(default="", max_length=600)
    needs_blood: bool = False
    blood_group: PatientBloodGroup = "Unknown"
    allergies: str = Field(default="", max_length=300)
    pickup_address: str = Field(..., min_length=2, max_length=240)
    pickup_lat: float = Field(..., ge=-90.0, le=90.0)
    pickup_lng: float = Field(..., ge=-180.0, le=180.0)

    # Vitals (optional if unable to measure, but rejected if impossible)
    respiratory_rate: Optional[int] = None
    spo2: Optional[int] = None
    on_oxygen: Optional[bool] = None
    systolic_bp: Optional[int] = None
    heart_rate: Optional[int] = None
    consciousness: Optional[ConsciousnessOption] = None
    temperature_c: Optional[float] = None

    @model_validator(mode="after")
    def validate_clinical_bounds(self) -> "AmbulanceCaseCreateRequest":
        self.patient_name = self.patient_name.strip()
        self.injury_type = self.injury_type.strip()
        self.injury_notes = self.injury_notes.strip()
        self.allergies = self.allergies.strip()
        self.pickup_address = self.pickup_address.strip()

        if not self.patient_name:
            raise ValueError("Patient name is required.")
        if not self.pickup_address:
            raise ValueError("Pickup location/address is required.")
        if self.pickup_lat == 0.0 and self.pickup_lng == 0.0:
            raise ValueError("Pickup coordinates (0, 0) are invalid. Please enter a valid location.")

        if self.is_pregnant:
            if self.sex == "male":
                raise ValueError("Pregnancy cannot be selected when sex is male.")
            if self.age < 10 or self.age > 65:
                raise ValueError("Pregnancy is outside valid age bounds (10-65 years).")

        if self.respiratory_rate is not None and not (1 <= self.respiratory_rate <= 80):
            raise ValueError("Breathing rate must be between 1 and 80 breaths/min.")
        if self.spo2 is not None and not (30 <= self.spo2 <= 100):
            raise ValueError("SpO2 must be between 30% and 100%.")
        if self.systolic_bp is not None and not (30 <= self.systolic_bp <= 300):
            raise ValueError("Systolic blood pressure must be between 30 and 300 mmHg.")
        if self.heart_rate is not None and not (15 <= self.heart_rate <= 260):
            raise ValueError("Heart rate must be between 15 and 260 bpm.")
        if self.temperature_c is not None:
            if not (25.0 <= self.temperature_c <= 45.0):
                raise ValueError(
                    "Temperature must be in °C between 25.0 and 45.0 (check you did not enter °F)."
                )
            self.temperature_c = round(self.temperature_c, 1)

        return self


SeverityLevel = Literal["low", "medium", "high"]


class SeverityOverrideRequest(BaseModel):
    """Raise-only clinical severity override (lowering is rejected by code)."""

    model_config = ConfigDict(extra="forbid")

    new_severity: SeverityLevel
    reason: str = Field(..., min_length=3, max_length=240)

    @model_validator(mode="after")
    def clean_reason(self) -> "SeverityOverrideRequest":
        self.reason = self.reason.strip()
        if len(self.reason) < 3:
            raise ValueError("Please enter a short clinical reason (at least 3 characters).")
        return self


class RequestDecisionRequest(BaseModel):
    """Optional note when a doctor accepts or rejects a hospital request."""

    model_config = ConfigDict(extra="forbid")

    note: str = Field(default="", max_length=240)


class ReleaseCaseRequest(BaseModel):
    """Optional reason when cancelling or discharging a case."""

    model_config = ConfigDict(extra="forbid")

    reason: str = Field(default="", max_length=240)


class MassAccidentRequest(BaseModel):
    """Mass Accident Mode simulation trigger (fake demo patients only)."""

    model_config = ConfigDict(extra="forbid")

    incident_name: str = Field(default="Kathipara Flyover Multi-Vehicle Accident (Fake)", min_length=3, max_length=160)
    lat: float = Field(default=13.0076, ge=-90.0, le=90.0)
    lng: float = Field(default=80.2055, ge=-180.0, le=180.0)
    patient_count: int = Field(default=20, ge=1, le=30)


BedStatus = Literal["free", "booked", "cleaning"]


class BedStatusUpdateRequest(BaseModel):
    """Update a single bed status on the Bed Map."""

    model_config = ConfigDict(extra="forbid")

    status: BedStatus
    case_id: Optional[str] = None


HistoryEntryType = Literal["visit", "allergy", "medicine"]


class PatientHistoryCreateRequest(BaseModel):
    """Add a past visit, allergy, or medicine entry to a patient's history."""

    model_config = ConfigDict(extra="forbid")

    entry_type: HistoryEntryType
    title: str = Field(..., min_length=2, max_length=140)
    details: str = Field(default="", max_length=400)
    recorded_at: str = Field(default="", max_length=60)

    @model_validator(mode="after")
    def clean_fields(self) -> "PatientHistoryCreateRequest":
        self.title = self.title.strip()
        self.details = self.details.strip()
        self.recorded_at = self.recorded_at.strip()
        if len(self.title) < 2:
            raise ValueError("Title must be at least 2 characters.")
        return self


ShiftOption = Literal["Morning", "Evening", "Night", "Transfer"]


class NurseNoteCreateRequest(BaseModel):
    """Short nurse/staff handover note for shift or transfer."""

    model_config = ConfigDict(extra="forbid")

    shift: ShiftOption = "Transfer"
    summary: str = Field(..., min_length=3, max_length=600)
    watch_items: str = Field(default="", max_length=400)

    @model_validator(mode="after")
    def clean_note(self) -> "NurseNoteCreateRequest":
        self.summary = self.summary.strip()
        self.watch_items = self.watch_items.strip()
        if len(self.summary) < 3:
            raise ValueError("Handover summary must be at least 3 characters.")
        return self


DischargeOutcome = Literal[
    "Stable — Discharged Home",
    "Referred / Transferred",
    "Left Against Advice",
    "Other",
]


class DischargeSummaryCreateRequest(BaseModel):
    """Discharge summary that closes the case and frees the booked bed."""

    model_config = ConfigDict(extra="forbid")

    outcome: DischargeOutcome = "Stable — Discharged Home"
    summary_text: str = Field(..., min_length=5, max_length=1000)
    follow_up_instructions: str = Field(default="", max_length=600)

    @model_validator(mode="after")
    def clean_fields(self) -> "DischargeSummaryCreateRequest":
        self.summary_text = self.summary_text.strip()
        self.follow_up_instructions = self.follow_up_instructions.strip()
        if len(self.summary_text) < 5:
            raise ValueError("Discharge summary must be at least 5 characters.")
        return self


MedicineCategory = Literal["Fluids", "Trauma", "Airway", "Cardiac", "Blood Support", "Emergency"]


class MedicineStockItemRequest(BaseModel):
    """Single emergency medicine or supply item to update/add."""

    model_config = ConfigDict(extra="forbid")

    medicine_name: str = Field(..., min_length=2, max_length=120)
    category: MedicineCategory = "Emergency"
    units_available: int = Field(..., ge=0, le=10000)
    min_threshold: int = Field(default=5, ge=0, le=1000)
    unit_label: str = Field(default="units", min_length=1, max_length=30)

    @model_validator(mode="after")
    def clean_fields(self) -> "MedicineStockItemRequest":
        self.medicine_name = self.medicine_name.strip()
        self.unit_label = self.unit_label.strip() or "units"
        if len(self.medicine_name) < 2:
            raise ValueError("Medicine/supply name must be at least 2 characters.")
        return self


class MedicineStockUpdateRequest(BaseModel):
    """Batch update of one or more medicine/supply stock items for a hospital."""

    model_config = ConfigDict(extra="forbid")

    items: list[MedicineStockItemRequest] = Field(..., min_length=1, max_length=50)



