-- ============================================================
-- Clinova Phase 14: Discharge Summaries (auto-frees booked bed)
-- Prototype - fake data - not for real medical use
-- Run this ONCE in Supabase SQL Editor. Safe to re-run.
-- ============================================================

CREATE TABLE IF NOT EXISTS public.discharge_summaries (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id UUID NOT NULL UNIQUE REFERENCES public.emergency_cases(id) ON DELETE CASCADE,
    hospital_id UUID NULL REFERENCES public.hospitals(id) ON DELETE SET NULL,
    discharged_by UUID NULL REFERENCES public.profiles(id) ON DELETE SET NULL,
    discharged_by_name TEXT NOT NULL DEFAULT '',
    outcome TEXT NOT NULL DEFAULT 'Stable — Discharged Home'
        CHECK (outcome IN (
            'Stable — Discharged Home',
            'Referred / Transferred',
            'Left Against Advice',
            'Other'
        )),
    summary_text TEXT NOT NULL,
    follow_up_instructions TEXT NOT NULL DEFAULT '',
    bed_freed BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_discharge_summaries_case
    ON public.discharge_summaries(case_id);

-- Enable Row Level Security (uses SECURITY DEFINER helpers — zero policy recursion)
ALTER TABLE public.discharge_summaries ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS discharge_select ON public.discharge_summaries;
CREATE POLICY discharge_select ON public.discharge_summaries
FOR SELECT USING (
    public.current_user_role() IN ('super_admin', 'ambulance')
    OR (
        public.current_user_role() IN ('doctor', 'hospital_admin')
        AND public.is_case_at_my_hospital(discharge_summaries.case_id)
    )
    OR (
        public.current_user_role() = 'patient'
        AND public.is_my_patient_case(discharge_summaries.case_id)
    )
);

DROP POLICY IF EXISTS discharge_insert ON public.discharge_summaries;
CREATE POLICY discharge_insert ON public.discharge_summaries
FOR INSERT WITH CHECK (
    public.current_user_role() = 'super_admin'
    OR (
        public.current_user_role() IN ('doctor', 'hospital_admin')
        AND public.is_case_at_my_hospital(discharge_summaries.case_id)
    )
);

DROP POLICY IF EXISTS discharge_update ON public.discharge_summaries;
CREATE POLICY discharge_update ON public.discharge_summaries
FOR UPDATE USING (
    public.current_user_role() = 'super_admin'
    OR (
        public.current_user_role() IN ('doctor', 'hospital_admin')
        AND public.is_case_at_my_hospital(discharge_summaries.case_id)
    )
)
WITH CHECK (
    public.current_user_role() = 'super_admin'
    OR (
        public.current_user_role() IN ('doctor', 'hospital_admin')
        AND public.is_case_at_my_hospital(discharge_summaries.case_id)
    )
);

-- Verify RLS is enabled
SELECT tablename, rowsecurity
FROM pg_tables
WHERE schemaname = 'public' AND tablename = 'discharge_summaries';
