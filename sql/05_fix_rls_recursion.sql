-- ============================================================
-- Clinova Hotfix: Fix RLS Infinite Recursion on emergency_cases
-- Prototype - fake data - not for real medical use
--
-- WHY THIS HAPPENED:
--   cases_select (on emergency_cases) queried hospital_requests,
--   and requests_select (on hospital_requests) queried emergency_cases.
--   Postgres detects that 2-table policy loop as infinite recursion.
--
-- HOW THIS FIXES IT:
--   Adds SECURITY DEFINER helper functions (scoped strictly to
--   auth.uid() and the caller's own hospital_id) and replaces all
--   cross-table subqueries inside RLS policies with those helpers.
--   Row Level Security stays ENABLED on every table.
--
-- Run this ONCE in Supabase SQL Editor. Safe to re-run.
-- ============================================================

-- 1. Helper functions (all scoped strictly to the logged-in user)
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

-- Restrict helper execution to authenticated users only
REVOKE ALL ON FUNCTION public.my_hospital_has_request_for_case(UUID) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.is_my_patient_case(UUID) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.is_my_assigned_hospital(UUID) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.is_case_at_my_hospital(UUID) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION public.my_hospital_has_request_for_case(UUID) TO authenticated;
GRANT EXECUTE ON FUNCTION public.is_my_patient_case(UUID) TO authenticated;
GRANT EXECUTE ON FUNCTION public.is_my_assigned_hospital(UUID) TO authenticated;
GRANT EXECUTE ON FUNCTION public.is_case_at_my_hospital(UUID) TO authenticated;

-- 2. Replace cross-table RLS policies (RLS remains ENABLED on all tables)

-- HOSPITALS
DROP POLICY IF EXISTS hospitals_select ON public.hospitals;
CREATE POLICY hospitals_select ON public.hospitals
FOR SELECT USING (
    public.current_user_role() IN ('ambulance', 'doctor', 'hospital_admin', 'super_admin')
    OR (
        public.current_user_role() = 'patient'
        AND public.is_my_assigned_hospital(hospitals.id)
    )
);

-- EMERGENCY CASES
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

-- HOSPITAL REQUESTS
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

-- CASE EVENTS (TIMELINE)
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

-- 3. Quick verification query: confirms RLS is still enabled on all 9 tables
SELECT tablename, rowsecurity
FROM pg_tables
WHERE schemaname = 'public'
  AND tablename IN (
      'hospitals', 'profiles', 'blood_inventory', 'doctors',
      'equipment', 'emergency_cases', 'hospital_requests',
      'case_events', 'audit_logs'
  )
ORDER BY tablename;
