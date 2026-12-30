-- ============================================================
-- Clinova Phase 11: Patient History (visits, allergies, medicines)
-- Prototype - fake data - not for real medical use
-- Run this ONCE in Supabase SQL Editor. Safe to re-run.
-- ============================================================

CREATE TABLE IF NOT EXISTS public.patient_history_entries (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id UUID NOT NULL REFERENCES public.emergency_cases(id) ON DELETE CASCADE,
    entry_type TEXT NOT NULL CHECK (entry_type IN ('visit', 'allergy', 'medicine')),
    title TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT '',
    recorded_at TEXT NOT NULL DEFAULT '',
    recorded_by UUID NULL REFERENCES public.profiles(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_patient_history_case
    ON public.patient_history_entries(case_id, entry_type, created_at DESC);

-- Enable Row Level Security (uses SECURITY DEFINER helpers — zero policy recursion)
ALTER TABLE public.patient_history_entries ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS history_select ON public.patient_history_entries;
CREATE POLICY history_select ON public.patient_history_entries
FOR SELECT USING (
    public.current_user_role() IN ('super_admin', 'ambulance')
    OR (
        public.current_user_role() IN ('doctor', 'hospital_admin')
        AND public.is_case_at_my_hospital(patient_history_entries.case_id)
    )
    OR (
        public.current_user_role() = 'patient'
        AND public.is_my_patient_case(patient_history_entries.case_id)
    )
);

DROP POLICY IF EXISTS history_insert ON public.patient_history_entries;
CREATE POLICY history_insert ON public.patient_history_entries
FOR INSERT WITH CHECK (
    public.current_user_role() IN ('super_admin', 'ambulance')
    OR (
        public.current_user_role() IN ('doctor', 'hospital_admin')
        AND public.is_case_at_my_hospital(patient_history_entries.case_id)
    )
);

DROP POLICY IF EXISTS history_delete ON public.patient_history_entries;
CREATE POLICY history_delete ON public.patient_history_entries
FOR DELETE USING (
    public.current_user_role() = 'super_admin'
    OR (
        public.current_user_role() IN ('doctor', 'hospital_admin')
        AND public.is_case_at_my_hospital(patient_history_entries.case_id)
    )
);

-- Seed fake demo history entries for the 2 seeded Chennai demo patients
INSERT INTO public.patient_history_entries (id, case_id, entry_type, title, details, recorded_at) VALUES
(
    '55555555-5555-4555-8555-555555555101',
    '33333333-3333-4333-8333-333333333101',
    'visit',
    'Orthopedic Clinic Follow-up (Fake)',
    'Left ankle sprain checkup — healed without surgery.',
    '2025-09-14'
),
(
    '55555555-5555-4555-8555-555555555102',
    '33333333-3333-4333-8333-333333333101',
    'allergy',
    'Penicillin',
    'Reported skin rash during childhood (fake demo entry).',
    'Recorded at intake'
),
(
    '55555555-5555-4555-8555-555555555103',
    '33333333-3333-4333-8333-333333333101',
    'medicine',
    'Vitamin D3 Supplement (Fake)',
    'Taken once weekly — patient-reported fake history.',
    'Ongoing'
),
(
    '55555555-5555-4555-8555-555555555201',
    '33333333-3333-4333-8333-333333333102',
    'visit',
    'Annual Blood Pressure Check (Fake)',
    'Routine cardiology screening at T. Nagar clinic.',
    '2026-02-10'
),
(
    '55555555-5555-4555-8555-555555555202',
    '33333333-3333-4333-8333-333333333102',
    'medicine',
    'BP Tablet — Patient-Reported (Fake)',
    'Daily morning tablet noted in fake demo record.',
    'Ongoing'
)
ON CONFLICT (id) DO NOTHING;

-- Verify RLS is enabled
SELECT tablename, rowsecurity
FROM pg_tables
WHERE schemaname = 'public' AND tablename = 'patient_history_entries';
