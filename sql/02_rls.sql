-- ============================================================
-- Clinova Phase 1: Row Level Security (RLS) Policies
-- Prototype - fake data - not for real medical use
-- Run this SECOND in Supabase SQL Editor (after 01_schema.sql).
-- ============================================================

-- Helper functions (SECURITY DEFINER avoids infinite RLS recursion on profiles)
CREATE OR REPLACE FUNCTION public.current_user_role()
RETURNS TEXT
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT role FROM public.profiles WHERE id = auth.uid();
$$;

CREATE OR REPLACE FUNCTION public.current_user_hospital_id()
RETURNS UUID
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT hospital_id FROM public.profiles WHERE id = auth.uid();
$$;

-- Scoped cross-table RLS helpers (prevent policy-to-policy infinite recursion)
CREATE OR REPLACE FUNCTION public.my_hospital_has_request_for_case(p_case_id UUID)
RETURNS BOOLEAN
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.hospital_requests r
        WHERE r.case_id = p_case_id
          AND r.hospital_id = public.current_user_hospital_id()
    );
$$;

CREATE OR REPLACE FUNCTION public.is_my_patient_case(p_case_id UUID)
RETURNS BOOLEAN
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.emergency_cases c
        WHERE c.id = p_case_id
          AND c.patient_user_id = auth.uid()
    );
$$;

CREATE OR REPLACE FUNCTION public.is_my_assigned_hospital(p_hospital_id UUID)
RETURNS BOOLEAN
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.emergency_cases c
        WHERE c.patient_user_id = auth.uid()
          AND c.assigned_hospital_id = p_hospital_id
    );
$$;

CREATE OR REPLACE FUNCTION public.is_case_at_my_hospital(p_case_id UUID)
RETURNS BOOLEAN
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.emergency_cases c
        WHERE c.id = p_case_id
          AND c.assigned_hospital_id = public.current_user_hospital_id()
    );
$$;

REVOKE ALL ON FUNCTION public.my_hospital_has_request_for_case(UUID) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.is_my_patient_case(UUID) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.is_my_assigned_hospital(UUID) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.is_case_at_my_hospital(UUID) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION public.my_hospital_has_request_for_case(UUID) TO authenticated;
GRANT EXECUTE ON FUNCTION public.is_my_patient_case(UUID) TO authenticated;
GRANT EXECUTE ON FUNCTION public.is_my_assigned_hospital(UUID) TO authenticated;
GRANT EXECUTE ON FUNCTION public.is_case_at_my_hospital(UUID) TO authenticated;

-- Prevent non-super-admins from elevating their own role or changing hospital_id
CREATE OR REPLACE FUNCTION public.guard_profile_role_change()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    -- Allow service_role, direct SQL Editor owner (no JWT/auth.uid), or super_admin.
    -- Website users always connect via PostgREST as session_user = 'authenticator',
    -- so this guard stays strictly active for all website users.
    IF current_setting('request.jwt.claim.role', true) = 'service_role'
       OR (
           session_user IN ('postgres', 'supabase_admin')
           AND auth.uid() IS NULL
           AND COALESCE(current_setting('request.jwt.claim.role', true), '') = ''
       )
       OR public.current_user_role() = 'super_admin' THEN
        RETURN NEW;
    END IF;

    IF NEW.role IS DISTINCT FROM OLD.role OR NEW.hospital_id IS DISTINCT FROM OLD.hospital_id THEN
        RAISE EXCEPTION 'Only super_admin can change role or hospital assignment';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_guard_profile_role_change ON public.profiles;
CREATE TRIGGER trg_guard_profile_role_change
    BEFORE UPDATE ON public.profiles
    FOR EACH ROW EXECUTE FUNCTION public.guard_profile_role_change();

-- Enable RLS on ALL tables
ALTER TABLE public.hospitals ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.blood_inventory ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.doctors ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.equipment ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.emergency_cases ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.hospital_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.case_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.audit_logs ENABLE ROW LEVEL SECURITY;

-- -------------------- PROFILES --------------------
DROP POLICY IF EXISTS profiles_select ON public.profiles;
CREATE POLICY profiles_select ON public.profiles
FOR SELECT USING (
    id = auth.uid()
    OR public.current_user_role() = 'super_admin'
    OR (
        public.current_user_role() = 'hospital_admin'
        AND (hospital_id = public.current_user_hospital_id() OR role = 'patient')
    )
);

DROP POLICY IF EXISTS profiles_update_self ON public.profiles;
CREATE POLICY profiles_update_self ON public.profiles
FOR UPDATE USING (
    id = auth.uid()
    OR public.current_user_role() = 'super_admin'
)
WITH CHECK (
    id = auth.uid()
    OR public.current_user_role() = 'super_admin'
);

-- -------------------- HOSPITALS --------------------
DROP POLICY IF EXISTS hospitals_select ON public.hospitals;
CREATE POLICY hospitals_select ON public.hospitals
FOR SELECT USING (
    public.current_user_role() IN ('ambulance', 'doctor', 'hospital_admin', 'super_admin')
    OR (
        public.current_user_role() = 'patient'
        AND public.is_my_assigned_hospital(hospitals.id)
    )
);

DROP POLICY IF EXISTS hospitals_insert ON public.hospitals;
CREATE POLICY hospitals_insert ON public.hospitals
FOR INSERT WITH CHECK (
    public.current_user_role() = 'super_admin'
);

DROP POLICY IF EXISTS hospitals_update ON public.hospitals;
CREATE POLICY hospitals_update ON public.hospitals
FOR UPDATE USING (
    public.current_user_role() = 'super_admin'
    OR (
        public.current_user_role() = 'hospital_admin'
        AND id = public.current_user_hospital_id()
    )
)
WITH CHECK (
    public.current_user_role() = 'super_admin'
    OR (
        public.current_user_role() = 'hospital_admin'
        AND id = public.current_user_hospital_id()
    )
);

DROP POLICY IF EXISTS hospitals_delete ON public.hospitals;
CREATE POLICY hospitals_delete ON public.hospitals
FOR DELETE USING (
    public.current_user_role() = 'super_admin'
);

-- -------------------- BLOOD INVENTORY --------------------
DROP POLICY IF EXISTS blood_select ON public.blood_inventory;
CREATE POLICY blood_select ON public.blood_inventory
FOR SELECT USING (
    public.current_user_role() IN ('ambulance', 'doctor', 'hospital_admin', 'super_admin')
);

DROP POLICY IF EXISTS blood_modify ON public.blood_inventory;
CREATE POLICY blood_modify ON public.blood_inventory
FOR ALL USING (
    public.current_user_role() = 'super_admin'
    OR (
        public.current_user_role() = 'hospital_admin'
        AND hospital_id = public.current_user_hospital_id()
    )
)
WITH CHECK (
    public.current_user_role() = 'super_admin'
    OR (
        public.current_user_role() = 'hospital_admin'
        AND hospital_id = public.current_user_hospital_id()
    )
);

-- -------------------- DOCTORS --------------------
DROP POLICY IF EXISTS doctors_select ON public.doctors;
CREATE POLICY doctors_select ON public.doctors
FOR SELECT USING (
    public.current_user_role() IN ('ambulance', 'doctor', 'hospital_admin', 'super_admin')
);

DROP POLICY IF EXISTS doctors_modify ON public.doctors;
CREATE POLICY doctors_modify ON public.doctors
FOR ALL USING (
    public.current_user_role() = 'super_admin'
    OR (
        public.current_user_role() = 'hospital_admin'
        AND hospital_id = public.current_user_hospital_id()
    )
)
WITH CHECK (
    public.current_user_role() = 'super_admin'
    OR (
        public.current_user_role() = 'hospital_admin'
        AND hospital_id = public.current_user_hospital_id()
    )
);

-- -------------------- EQUIPMENT --------------------
DROP POLICY IF EXISTS equipment_select ON public.equipment;
CREATE POLICY equipment_select ON public.equipment
FOR SELECT USING (
    public.current_user_role() IN ('ambulance', 'doctor', 'hospital_admin', 'super_admin')
);

DROP POLICY IF EXISTS equipment_modify ON public.equipment;
CREATE POLICY equipment_modify ON public.equipment
FOR ALL USING (
    public.current_user_role() = 'super_admin'
    OR (
        public.current_user_role() = 'hospital_admin'
        AND hospital_id = public.current_user_hospital_id()
    )
)
WITH CHECK (
    public.current_user_role() = 'super_admin'
    OR (
        public.current_user_role() = 'hospital_admin'
        AND hospital_id = public.current_user_hospital_id()
    )
);

-- -------------------- EMERGENCY CASES --------------------
DROP POLICY IF EXISTS cases_select ON public.emergency_cases;
CREATE POLICY cases_select ON public.emergency_cases
FOR SELECT USING (
    public.current_user_role() IN ('super_admin', 'ambulance')
    OR (
        public.current_user_role() IN ('doctor', 'hospital_admin')
        AND (
            assigned_hospital_id = public.current_user_hospital_id()
            OR public.my_hospital_has_request_for_case(emergency_cases.id)
        )
    )
    OR (
        public.current_user_role() = 'patient'
        AND patient_user_id = auth.uid()
    )
);

DROP POLICY IF EXISTS cases_insert ON public.emergency_cases;
CREATE POLICY cases_insert ON public.emergency_cases
FOR INSERT WITH CHECK (
    public.current_user_role() IN ('ambulance', 'super_admin')
);

DROP POLICY IF EXISTS cases_update ON public.emergency_cases;
CREATE POLICY cases_update ON public.emergency_cases
FOR UPDATE USING (
    public.current_user_role() IN ('super_admin', 'ambulance')
    OR (
        public.current_user_role() IN ('doctor', 'hospital_admin')
        AND assigned_hospital_id = public.current_user_hospital_id()
    )
)
WITH CHECK (
    public.current_user_role() IN ('super_admin', 'ambulance')
    OR (
        public.current_user_role() IN ('doctor', 'hospital_admin')
        AND assigned_hospital_id = public.current_user_hospital_id()
    )
);

-- -------------------- HOSPITAL REQUESTS --------------------
DROP POLICY IF EXISTS requests_select ON public.hospital_requests;
CREATE POLICY requests_select ON public.hospital_requests
FOR SELECT USING (
    public.current_user_role() IN ('super_admin', 'ambulance')
    OR (
        public.current_user_role() IN ('doctor', 'hospital_admin')
        AND hospital_id = public.current_user_hospital_id()
    )
    OR (
        public.current_user_role() = 'patient'
        AND public.is_my_patient_case(hospital_requests.case_id)
    )
);

DROP POLICY IF EXISTS requests_insert ON public.hospital_requests;
CREATE POLICY requests_insert ON public.hospital_requests
FOR INSERT WITH CHECK (
    public.current_user_role() IN ('ambulance', 'super_admin')
);

DROP POLICY IF EXISTS requests_update ON public.hospital_requests;
CREATE POLICY requests_update ON public.hospital_requests
FOR UPDATE USING (
    public.current_user_role() IN ('super_admin', 'ambulance')
    OR (
        public.current_user_role() IN ('doctor', 'hospital_admin')
        AND hospital_id = public.current_user_hospital_id()
    )
)
WITH CHECK (
    public.current_user_role() IN ('super_admin', 'ambulance')
    OR (
        public.current_user_role() IN ('doctor', 'hospital_admin')
        AND hospital_id = public.current_user_hospital_id()
    )
);

-- -------------------- CASE EVENTS (TIMELINE) --------------------
DROP POLICY IF EXISTS events_select ON public.case_events;
CREATE POLICY events_select ON public.case_events
FOR SELECT USING (
    public.current_user_role() IN ('super_admin', 'ambulance')
    OR (
        public.current_user_role() IN ('doctor', 'hospital_admin')
        AND (
            hospital_id = public.current_user_hospital_id()
            OR public.is_case_at_my_hospital(case_events.case_id)
        )
    )
    OR (
        public.current_user_role() = 'patient'
        AND public.is_my_patient_case(case_events.case_id)
    )
);

DROP POLICY IF EXISTS events_insert ON public.case_events;
CREATE POLICY events_insert ON public.case_events
FOR INSERT WITH CHECK (
    public.current_user_role() IN ('ambulance', 'doctor', 'hospital_admin', 'super_admin')
);

-- -------------------- AUDIT LOGS --------------------
DROP POLICY IF EXISTS audit_select ON public.audit_logs;
CREATE POLICY audit_select ON public.audit_logs
FOR SELECT USING (
    public.current_user_role() = 'super_admin'
    OR (public.current_user_role() = 'hospital_admin' AND actor_id = auth.uid())
);

DROP POLICY IF EXISTS audit_insert ON public.audit_logs;
CREATE POLICY audit_insert ON public.audit_logs
FOR INSERT WITH CHECK (
    auth.uid() IS NOT NULL AND (actor_id IS NULL OR actor_id = auth.uid())
);
