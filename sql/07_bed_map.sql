-- ============================================================
-- Clinova Phase 10: Bed Map (free, booked, cleaning)
-- Prototype - fake data - not for real medical use
-- Run this ONCE in Supabase SQL Editor. Safe to re-run.
-- ============================================================

CREATE TABLE IF NOT EXISTS public.hospital_beds (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    hospital_id UUID NOT NULL REFERENCES public.hospitals(id) ON DELETE CASCADE,
    bed_code TEXT NOT NULL,
    bed_type TEXT NOT NULL CHECK (bed_type IN ('icu', 'trauma')),
    status TEXT NOT NULL DEFAULT 'free' CHECK (status IN ('free', 'booked', 'cleaning')),
    case_id UUID NULL REFERENCES public.emergency_cases(id) ON DELETE SET NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (hospital_id, bed_code)
);

CREATE INDEX IF NOT EXISTS idx_hospital_beds_hosp ON public.hospital_beds(hospital_id, bed_type, bed_code);

DROP TRIGGER IF EXISTS trg_hospital_beds_updated ON public.hospital_beds;
CREATE TRIGGER trg_hospital_beds_updated BEFORE UPDATE ON public.hospital_beds
    FOR EACH ROW EXECUTE FUNCTION public.touch_updated_at();

-- Enable Row Level Security (strict, zero cross-table policy subqueries)
ALTER TABLE public.hospital_beds ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS beds_select ON public.hospital_beds;
CREATE POLICY beds_select ON public.hospital_beds
FOR SELECT USING (
    public.current_user_role() IN ('ambulance', 'doctor', 'hospital_admin', 'super_admin')
);

DROP POLICY IF EXISTS beds_modify ON public.hospital_beds;
CREATE POLICY beds_modify ON public.hospital_beds
FOR ALL USING (
    public.current_user_role() = 'super_admin'
    OR (
        public.current_user_role() IN ('hospital_admin', 'doctor')
        AND hospital_id = public.current_user_hospital_id()
    )
)
WITH CHECK (
    public.current_user_role() = 'super_admin'
    OR (
        public.current_user_role() IN ('hospital_admin', 'doctor')
        AND hospital_id = public.current_user_hospital_id()
    )
);

-- Seed individual ICU and Trauma bed cards matching each hospital's counts
DO $$
DECLARE
    h RECORD;
    i INT;
    st TEXT;
BEGIN
    FOR h IN SELECT * FROM public.hospitals LOOP
        -- ICU beds
        FOR i IN 1..GREATEST(h.icu_beds_total, 0) LOOP
            IF i <= h.icu_beds_available THEN
                st := 'free';
            ELSIF i = h.icu_beds_total AND (h.icu_beds_total - h.icu_beds_available) >= 2 THEN
                st := 'cleaning';
            ELSE
                st := 'booked';
            END IF;
            INSERT INTO public.hospital_beds (hospital_id, bed_code, bed_type, status)
            VALUES (h.id, 'ICU-' || LPAD(i::TEXT, 2, '0'), 'icu', st)
            ON CONFLICT (hospital_id, bed_code) DO NOTHING;
        END LOOP;

        -- Trauma beds
        FOR i IN 1..GREATEST(h.trauma_beds_total, 0) LOOP
            IF i <= h.trauma_beds_available THEN
                st := 'free';
            ELSIF i = h.trauma_beds_total AND (h.trauma_beds_total - h.trauma_beds_available) >= 2 THEN
                st := 'cleaning';
            ELSE
                st := 'booked';
            END IF;
            INSERT INTO public.hospital_beds (hospital_id, bed_code, bed_type, status)
            VALUES (h.id, 'TRM-' || LPAD(i::TEXT, 2, '0'), 'trauma', st)
            ON CONFLICT (hospital_id, bed_code) DO NOTHING;
        END LOOP;
    END LOOP;
END;
$$;

-- Verify RLS is enabled and beds were seeded
SELECT tablename, rowsecurity
FROM pg_tables
WHERE schemaname = 'public' AND tablename = 'hospital_beds';
