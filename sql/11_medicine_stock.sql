-- =====================================================================
-- Clinova Phase 15: Emergency Medicine & Supplies Stock + Alerts
-- Run this in Supabase SQL Editor AFTER sql/01..10.
-- Safe to re-run (idempotent).
-- All seeded rows are FAKE demo stock for 5 Chennai hospitals.
-- =====================================================================

CREATE TABLE IF NOT EXISTS public.medicine_inventory (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  hospital_id uuid NOT NULL REFERENCES public.hospitals(id) ON DELETE CASCADE,
  medicine_name text NOT NULL,
  category text NOT NULL DEFAULT 'Emergency',
  units_available integer NOT NULL DEFAULT 0 CHECK (units_available >= 0 AND units_available <= 10000),
  min_threshold integer NOT NULL DEFAULT 5 CHECK (min_threshold >= 0 AND min_threshold <= 1000),
  unit_label text NOT NULL DEFAULT 'units',
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (hospital_id, medicine_name)
);

CREATE INDEX IF NOT EXISTS idx_medicine_inventory_hospital
  ON public.medicine_inventory (hospital_id);

-- Auto-update updated_at if touch_updated_at exists
DROP TRIGGER IF EXISTS trg_medicine_inventory_updated_at ON public.medicine_inventory;
CREATE TRIGGER trg_medicine_inventory_updated_at
  BEFORE UPDATE ON public.medicine_inventory
  FOR EACH ROW EXECUTE FUNCTION public.touch_updated_at();

-- =====================================================================
-- Row Level Security (cycle-free: uses ONLY current_user_role / hospital)
-- =====================================================================
ALTER TABLE public.medicine_inventory ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS medicine_inventory_select ON public.medicine_inventory;
CREATE POLICY medicine_inventory_select ON public.medicine_inventory
  FOR SELECT TO authenticated
  USING (
    public.current_user_role() IN ('super_admin', 'hospital_admin', 'doctor', 'ambulance')
  );

DROP POLICY IF EXISTS medicine_inventory_write_super ON public.medicine_inventory;
CREATE POLICY medicine_inventory_write_super ON public.medicine_inventory
  FOR ALL TO authenticated
  USING (public.current_user_role() = 'super_admin')
  WITH CHECK (public.current_user_role() = 'super_admin');

DROP POLICY IF EXISTS medicine_inventory_write_hosp_admin ON public.medicine_inventory;
CREATE POLICY medicine_inventory_write_hosp_admin ON public.medicine_inventory
  FOR ALL TO authenticated
  USING (
    public.current_user_role() = 'hospital_admin'
    AND hospital_id = public.current_user_hospital_id()
  )
  WITH CHECK (
    public.current_user_role() = 'hospital_admin'
    AND hospital_id = public.current_user_hospital_id()
  );

-- =====================================================================
-- Fake Demo Seed Stock for the 5 Chennai Hospitals
-- =====================================================================
INSERT INTO public.medicine_inventory (
  hospital_id, medicine_name, category, units_available, min_threshold, unit_label
) VALUES
  -- Guindy Trauma Care Center
  ('11111111-1111-4111-8111-111111111101', 'IV Normal Saline 500ml (Demo)', 'Fluids', 24, 15, 'bottles'),
  ('11111111-1111-4111-8111-111111111101', 'Sterile Trauma Gauze Packs (Demo)', 'Trauma', 6, 10, 'packs'),
  ('11111111-1111-4111-8111-111111111101', 'Medical Oxygen Cylinders (Demo)', 'Airway', 12, 8, 'cylinders'),
  ('11111111-1111-4111-8111-111111111101', 'Emergency Splint & Tourniquet Kits (Demo)', 'Trauma', 3, 5, 'kits'),

  -- Adyar Metro Emergency Hospital
  ('11111111-1111-4111-8111-111111111102', 'IV Normal Saline 500ml (Demo)', 'Fluids', 40, 15, 'bottles'),
  ('11111111-1111-4111-8111-111111111102', 'Sterile Trauma Gauze Packs (Demo)', 'Trauma', 22, 10, 'packs'),
  ('11111111-1111-4111-8111-111111111102', 'Medical Oxygen Cylinders (Demo)', 'Airway', 18, 8, 'cylinders'),
  ('11111111-1111-4111-8111-111111111102', 'Burn Dressing Sterile Kits (Demo)', 'Trauma', 4, 6, 'kits'),

  -- Anna Nagar Acute Care Hospital
  ('11111111-1111-4111-8111-111111111103', 'IV Normal Saline 500ml (Demo)', 'Fluids', 8, 15, 'bottles'),
  ('11111111-1111-4111-8111-111111111103', 'Sterile Trauma Gauze Packs (Demo)', 'Trauma', 14, 10, 'packs'),
  ('11111111-1111-4111-8111-111111111103', 'Medical Oxygen Cylinders (Demo)', 'Airway', 0, 8, 'cylinders'),
  ('11111111-1111-4111-8111-111111111103', 'Emergency Splint & Tourniquet Kits (Demo)', 'Trauma', 7, 5, 'kits'),

  -- Velachery City Trauma Institute
  ('11111111-1111-4111-8111-111111111104', 'IV Normal Saline 500ml (Demo)', 'Fluids', 19, 15, 'bottles'),
  ('11111111-1111-4111-8111-111111111104', 'Sterile Trauma Gauze Packs (Demo)', 'Trauma', 2, 10, 'packs'),
  ('11111111-1111-4111-8111-111111111104', 'Medical Oxygen Cylinders (Demo)', 'Airway', 6, 8, 'cylinders'),
  ('11111111-1111-4111-8111-111111111104', 'Emergency Splint & Tourniquet Kits (Demo)', 'Trauma', 6, 5, 'kits'),

  -- T. Nagar General & Cardiac Center
  ('11111111-1111-4111-8111-111111111105', 'IV Normal Saline 500ml (Demo)', 'Fluids', 30, 15, 'bottles'),
  ('11111111-1111-4111-8111-111111111105', 'Sterile Trauma Gauze Packs (Demo)', 'Trauma', 18, 10, 'packs'),
  ('11111111-1111-4111-8111-111111111105', 'Medical Oxygen Cylinders (Demo)', 'Airway', 15, 8, 'cylinders'),
  ('11111111-1111-4111-8111-111111111105', 'Cardiac Monitor Lead Packs (Demo)', 'Cardiac', 3, 6, 'packs')
ON CONFLICT (hospital_id, medicine_name) DO NOTHING;
