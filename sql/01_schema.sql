-- ============================================================
-- Clinova Phase 1: Database Schema (Postgres / Supabase)
-- Prototype - fake data - not for real medical use
-- Run this FIRST in Supabase SQL Editor.
-- ============================================================

CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- 1. Hospitals
CREATE TABLE IF NOT EXISTS public.hospitals (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL,
    area TEXT NOT NULL,
    address TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    lat DOUBLE PRECISION NOT NULL,
    lng DOUBLE PRECISION NOT NULL,
    icu_beds_total INTEGER NOT NULL DEFAULT 0 CHECK (icu_beds_total >= 0),
    icu_beds_available INTEGER NOT NULL DEFAULT 0 CHECK (icu_beds_available >= 0 AND icu_beds_available <= icu_beds_total),
    trauma_beds_total INTEGER NOT NULL DEFAULT 0 CHECK (trauma_beds_total >= 0),
    trauma_beds_available INTEGER NOT NULL DEFAULT 0 CHECK (trauma_beds_available >= 0 AND trauma_beds_available <= trauma_beds_total),
    operating_rooms_total INTEGER NOT NULL DEFAULT 0 CHECK (operating_rooms_total >= 0),
    operating_rooms_available INTEGER NOT NULL DEFAULT 0 CHECK (operating_rooms_available >= 0 AND operating_rooms_available <= operating_rooms_total),
    ventilators_total INTEGER NOT NULL DEFAULT 0 CHECK (ventilators_total >= 0),
    ventilators_available INTEGER NOT NULL DEFAULT 0 CHECK (ventilators_available >= 0 AND ventilators_available <= ventilators_total),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. User profiles (1-to-1 with Supabase auth.users)
CREATE TABLE IF NOT EXISTS public.profiles (
    id UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    email TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL DEFAULT 'patient'
        CHECK (role IN ('ambulance', 'doctor', 'hospital_admin', 'super_admin', 'patient')),
    hospital_id UUID NULL REFERENCES public.hospitals(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 3. Blood inventory per hospital
CREATE TABLE IF NOT EXISTS public.blood_inventory (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    hospital_id UUID NOT NULL REFERENCES public.hospitals(id) ON DELETE CASCADE,
    blood_group TEXT NOT NULL
        CHECK (blood_group IN ('O-', 'O+', 'A-', 'A+', 'B-', 'B+', 'AB-', 'AB+')),
    units_available INTEGER NOT NULL DEFAULT 0 CHECK (units_available >= 0),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (hospital_id, blood_group)
);

-- 4. Doctors per hospital
CREATE TABLE IF NOT EXISTS public.doctors (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    hospital_id UUID NOT NULL REFERENCES public.hospitals(id) ON DELETE CASCADE,
    profile_id UUID NULL REFERENCES public.profiles(id) ON DELETE SET NULL,
    full_name TEXT NOT NULL,
    specialty TEXT NOT NULL,
    is_available BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 5. Equipment per hospital
CREATE TABLE IF NOT EXISTS public.equipment (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    hospital_id UUID NOT NULL REFERENCES public.hospitals(id) ON DELETE CASCADE,
    equipment_name TEXT NOT NULL,
    total_count INTEGER NOT NULL DEFAULT 0 CHECK (total_count >= 0),
    available_count INTEGER NOT NULL DEFAULT 0 CHECK (available_count >= 0 AND available_count <= total_count),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (hospital_id, equipment_name)
);

-- 6. Emergency cases (fake ambulance cases; can link to a patient login)
CREATE TABLE IF NOT EXISTS public.emergency_cases (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    case_code TEXT NOT NULL UNIQUE,
    created_by UUID NULL REFERENCES public.profiles(id) ON DELETE SET NULL,
    patient_user_id UUID NULL REFERENCES public.profiles(id) ON DELETE SET NULL,
    patient_name TEXT NOT NULL,
    age INTEGER NOT NULL CHECK (age >= 0 AND age <= 130),
    sex TEXT NOT NULL CHECK (sex IN ('male', 'female', 'other', 'unknown')),
    is_pregnant BOOLEAN NOT NULL DEFAULT FALSE,
    injury_type TEXT NOT NULL,
    injury_notes TEXT NOT NULL DEFAULT '',
    needs_blood BOOLEAN NOT NULL DEFAULT FALSE,
    blood_group TEXT NOT NULL DEFAULT 'Unknown'
        CHECK (blood_group IN ('O-', 'O+', 'A-', 'A+', 'B-', 'B+', 'AB-', 'AB+', 'Unknown')),
    allergies TEXT NOT NULL DEFAULT '',
    pickup_address TEXT NOT NULL DEFAULT '',
    pickup_lat DOUBLE PRECISION NOT NULL,
    pickup_lng DOUBLE PRECISION NOT NULL,
    respiratory_rate INTEGER NULL,
    spo2 INTEGER NULL,
    on_oxygen BOOLEAN NULL,
    systolic_bp INTEGER NULL,
    heart_rate INTEGER NULL,
    consciousness TEXT NULL
        CHECK (consciousness IS NULL OR consciousness IN ('alert', 'confusion', 'voice', 'pain', 'unresponsive')),
    temperature_c NUMERIC(4,1) NULL,
    news2_score INTEGER NULL,
    calculated_severity TEXT NOT NULL DEFAULT 'pending'
        CHECK (calculated_severity IN ('pending', 'low', 'medium', 'high')),
    final_severity TEXT NOT NULL DEFAULT 'pending'
        CHECK (final_severity IN ('pending', 'low', 'medium', 'high')),
    manual_assessment_required BOOLEAN NOT NULL DEFAULT FALSE,
    severity_override_reason TEXT NOT NULL DEFAULT '',
    assigned_hospital_id UUID NULL REFERENCES public.hospitals(id) ON DELETE SET NULL,
    match_reason TEXT NOT NULL DEFAULT '',
    travel_minutes NUMERIC(6,1) NULL,
    travel_is_estimate BOOLEAN NOT NULL DEFAULT FALSE,
    status TEXT NOT NULL DEFAULT 'created'
        CHECK (status IN (
            'created', 'awaiting_hospital', 'accepted', 'en_route',
            'arrived', 'discharged', 'cancelled', 'manual_control_room'
        )),
    ai_handover_draft TEXT NOT NULL DEFAULT '',
    ai_is_fallback BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 7. Hospital transfer / booking requests (used in Phase 5 & 6)
CREATE TABLE IF NOT EXISTS public.hospital_requests (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id UUID NOT NULL REFERENCES public.emergency_cases(id) ON DELETE CASCADE,
    hospital_id UUID NOT NULL REFERENCES public.hospitals(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'accepted', 'rejected', 'timed_out', 'rerouted', 'released', 'cancelled')),
    bed_type_reserved TEXT NULL CHECK (bed_type_reserved IS NULL OR bed_type_reserved IN ('icu', 'trauma')),
    blood_group_reserved TEXT NULL,
    blood_units_reserved INTEGER NOT NULL DEFAULT 0 CHECK (blood_units_reserved >= 0),
    doctor_id_reserved UUID NULL REFERENCES public.doctors(id) ON DELETE SET NULL,
    match_reason TEXT NOT NULL DEFAULT '',
    decision_note TEXT NOT NULL DEFAULT '',
    decided_by UUID NULL REFERENCES public.profiles(id) ON DELETE SET NULL,
    expires_at TIMESTAMPTZ NOT NULL DEFAULT (NOW() + INTERVAL '2 minutes'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 8. Case event timeline (triage, bed, blood, doctor, routing, booking)
CREATE TABLE IF NOT EXISTS public.case_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id UUID NOT NULL REFERENCES public.emergency_cases(id) ON DELETE CASCADE,
    hospital_id UUID NULL REFERENCES public.hospitals(id) ON DELETE SET NULL,
    step_name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'info' CHECK (status IN ('info', 'ok', 'warn', 'error')),
    message TEXT NOT NULL,
    actor_id UUID NULL REFERENCES public.profiles(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 9. Audit log (views and changes)
CREATE TABLE IF NOT EXISTS public.audit_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    actor_id UUID NULL REFERENCES public.profiles(id) ON DELETE SET NULL,
    actor_role TEXT NOT NULL DEFAULT 'anonymous',
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL DEFAULT '',
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Helpful indexes
CREATE INDEX IF NOT EXISTS idx_profiles_role ON public.profiles(role);
CREATE INDEX IF NOT EXISTS idx_profiles_hospital ON public.profiles(hospital_id);
CREATE INDEX IF NOT EXISTS idx_blood_hospital ON public.blood_inventory(hospital_id);
CREATE INDEX IF NOT EXISTS idx_doctors_hospital ON public.doctors(hospital_id);
CREATE INDEX IF NOT EXISTS idx_equipment_hospital ON public.equipment(hospital_id);
CREATE INDEX IF NOT EXISTS idx_cases_hospital ON public.emergency_cases(assigned_hospital_id);
CREATE INDEX IF NOT EXISTS idx_cases_patient_user ON public.emergency_cases(patient_user_id);
CREATE INDEX IF NOT EXISTS idx_requests_hospital_status ON public.hospital_requests(hospital_id, status);
CREATE INDEX IF NOT EXISTS idx_requests_case ON public.hospital_requests(case_id);
CREATE INDEX IF NOT EXISTS idx_events_case ON public.case_events(case_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_created ON public.audit_logs(created_at DESC);

-- Auto-update updated_at timestamp
CREATE OR REPLACE FUNCTION public.touch_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.updated_at := NOW();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_hospitals_updated ON public.hospitals;
CREATE TRIGGER trg_hospitals_updated BEFORE UPDATE ON public.hospitals
    FOR EACH ROW EXECUTE FUNCTION public.touch_updated_at();

DROP TRIGGER IF EXISTS trg_profiles_updated ON public.profiles;
CREATE TRIGGER trg_profiles_updated BEFORE UPDATE ON public.profiles
    FOR EACH ROW EXECUTE FUNCTION public.touch_updated_at();

DROP TRIGGER IF EXISTS trg_blood_updated ON public.blood_inventory;
CREATE TRIGGER trg_blood_updated BEFORE UPDATE ON public.blood_inventory
    FOR EACH ROW EXECUTE FUNCTION public.touch_updated_at();

DROP TRIGGER IF EXISTS trg_doctors_updated ON public.doctors;
CREATE TRIGGER trg_doctors_updated BEFORE UPDATE ON public.doctors
    FOR EACH ROW EXECUTE FUNCTION public.touch_updated_at();

DROP TRIGGER IF EXISTS trg_equipment_updated ON public.equipment;
CREATE TRIGGER trg_equipment_updated BEFORE UPDATE ON public.equipment
    FOR EACH ROW EXECUTE FUNCTION public.touch_updated_at();

DROP TRIGGER IF EXISTS trg_cases_updated ON public.emergency_cases;
CREATE TRIGGER trg_cases_updated BEFORE UPDATE ON public.emergency_cases
    FOR EACH ROW EXECUTE FUNCTION public.touch_updated_at();

DROP TRIGGER IF EXISTS trg_requests_updated ON public.hospital_requests;
CREATE TRIGGER trg_requests_updated BEFORE UPDATE ON public.hospital_requests
    FOR EACH ROW EXECUTE FUNCTION public.touch_updated_at();

-- Public signup trigger: ALWAYS creates a 'patient' profile (never trusts client role)
CREATE OR REPLACE FUNCTION public.handle_new_auth_user()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    INSERT INTO public.profiles (id, email, full_name, role)
    VALUES (
        NEW.id,
        COALESCE(NEW.email, ''),
        COALESCE(NEW.raw_user_meta_data ->> 'full_name', ''),
        'patient'
    )
    ON CONFLICT (id) DO NOTHING;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
CREATE TRIGGER on_auth_user_created
    AFTER INSERT ON auth.users
    FOR EACH ROW EXECUTE FUNCTION public.handle_new_auth_user();
