"""Pydantic request and response schemas for Clinova Phase 1."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

RoleName = Literal["ambulance", "doctor", "hospital_admin", "super_admin", "patient"]
BloodGroup = Literal["O-", "O+", "A-", "A+", "B-", "B+", "AB-", "AB+"]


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
