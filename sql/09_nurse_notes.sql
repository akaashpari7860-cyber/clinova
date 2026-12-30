-- ============================================================
-- Clinova Phase 13: Nurse Handover Notes (Staff Only)
-- Prototype - fake data - not for real medical use
-- Run this ONCE in Supabase SQL Editor. Safe to re-run.
-- ============================================================

CREATE TABLE IF NOT EXISTS public.nurse_handover_notes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id UUID NOT NULL REFERENCES public.emergency_cases(id) ON DELETE CASCADE,
    author_id UUID NULL REFERENCES public.profiles(id) ON DELETE SET NULL,
    author_name TEXT NOT NULL DEFAULT '',
    shift TEXT NOT NULL DEFAULT 'Transfer'
        CHECK (shift IN ('Morning', 'Evening', 'Night', 'Transfer')),
    summary TEXT NOT NULL,
    watch_items TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_nurse_notes_case
    ON public.nurse_handover_notes(case_id, created_at DESC);

-- Enable Row Level Security (staff only; uses SECURITY DEFINER helper — zero recursion)
ALTER TABLE public.nurse_handover_notes ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS nurse_notes_select ON public.nurse_handover_notes;
CREATE POLICY nurse_notes_select ON public.nurse_handover_notes
FOR SELECT USING (
    public.current_user_role() IN ('super_admin', 'ambulance')
    OR (
        public.current_user_role() IN ('doctor', 'hospital_admin')
        AND public.is_case_at_my_hospital(nurse_handover_notes.case_id)
    )
);

DROP POLICY IF EXISTS nurse_notes_insert ON public.nurse_handover_notes;
CREATE POLICY nurse_notes_insert ON public.nurse_handover_notes
FOR INSERT WITH CHECK (
    public.current_user_role() IN ('super_admin', 'ambulance')
    OR (
        public.current_user_role() IN ('doctor', 'hospital_admin')
        AND public.is_case_at_my_hospital(nurse_handover_notes.case_id)
    )
);

-- Seed fake demo nurse handover notes
INSERT INTO public.nurse_handover_notes (id, case_id, author_name, shift, summary, watch_items) VALUES
(
    '66666666-6666-4666-8666-666666666101',
    '33333333-3333-4333-8333-333333333101',
    'Nurse Priya (Fake Demo)',
    'Transfer',
    'Patient stable on stretcher, bleeding dressing dry and intact during transfer.',
    'Re-check SpO2 and BP immediately on ER arrival; Penicillin allergy band placed.'
),
(
    '66666666-6666-4666-8666-666666666201',
    '33333333-3333-4333-8333-333333333102',
    'Nurse Kavitha (Fake Demo)',
    'Morning',
    'Patient calm and alert in cardiac observation bay.',
    'Repeat ECG and vitals check at shift handover.'
)
ON CONFLICT (id) DO NOTHING;

-- Verify RLS is enabled
SELECT tablename, rowsecurity
FROM pg_tables
WHERE schemaname = 'public' AND tablename = 'nurse_handover_notes';
