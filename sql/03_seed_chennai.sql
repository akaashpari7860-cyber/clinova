-- ============================================================
-- Clinova Phase 1: Fake Seed Data (5 Hospitals in Chennai)
-- Prototype - fake data - not for real medical use
-- Run this THIRD in Supabase SQL Editor (after 02_rls.sql).
-- Safe to re-run (uses fixed UUIDs + ON CONFLICT DO NOTHING).
-- ============================================================

-- 5 Fake Chennai Hospitals
INSERT INTO public.hospitals (
    id, name, area, address, phone, lat, lng,
    icu_beds_total, icu_beds_available,
    trauma_beds_total, trauma_beds_available,
    operating_rooms_total, operating_rooms_available,
    ventilators_total, ventilators_available
) VALUES
(
    '11111111-1111-4111-8111-111111111101',
    'Guindy Trauma Care Center (Demo)',
    'Guindy, Chennai',
    '42 Mount Road (Fake Address), Guindy, Chennai 600032',
    '044-0000-1001',
    13.0067, 80.2206,
    6, 3,
    10, 5,
    4, 2,
    8, 4
),
(
    '11111111-1111-4111-8111-111111111102',
    'Adyar Metro Emergency Hospital (Demo)',
    'Adyar, Chennai',
    '18 Sardar Patel Rd (Fake Address), Adyar, Chennai 600020',
    '044-0000-1002',
    13.0012, 80.2565,
    8, 5,
    12, 7,
    5, 3,
    10, 6
),
(
    '11111111-1111-4111-8111-111111111103',
    'Anna Nagar Acute Care Hospital (Demo)',
    'Anna Nagar, Chennai',
    '90 2nd Avenue (Fake Address), Anna Nagar, Chennai 600040',
    '044-0000-1003',
    13.0850, 80.2101,
    5, 2,
    8, 4,
    3, 2,
    6, 3
),
(
    '11111111-1111-4111-8111-111111111104',
    'Velachery City Trauma Institute (Demo)',
    'Velachery, Chennai',
    '15 Bypass Road (Fake Address), Velachery, Chennai 600042',
    '044-0000-1004',
    12.9815, 80.2180,
    4, 1,
    6, 3,
    2, 1,
    5, 2
),
(
    '11111111-1111-4111-8111-111111111105',
    'T. Nagar General & Cardiac Center (Demo)',
    'T. Nagar, Chennai',
    '77 North Usman Rd (Fake Address), T. Nagar, Chennai 600017',
    '044-0000-1005',
    13.0418, 80.2341,
    7, 4,
    9, 6,
    4, 2,
    9, 5
)
ON CONFLICT (id) DO NOTHING;

-- Blood inventory (fake units across all 8 groups for each hospital)
INSERT INTO public.blood_inventory (hospital_id, blood_group, units_available) VALUES
-- Guindy
('11111111-1111-4111-8111-111111111101', 'O-', 4),
('11111111-1111-4111-8111-111111111101', 'O+', 8),
('11111111-1111-4111-8111-111111111101', 'A-', 2),
('11111111-1111-4111-8111-111111111101', 'A+', 6),
('11111111-1111-4111-8111-111111111101', 'B-', 1),
('11111111-1111-4111-8111-111111111101', 'B+', 5),
('11111111-1111-4111-8111-111111111101', 'AB-', 1),
('11111111-1111-4111-8111-111111111101', 'AB+', 3),
-- Adyar
('11111111-1111-4111-8111-111111111102', 'O-', 6),
('11111111-1111-4111-8111-111111111102', 'O+', 10),
('11111111-1111-4111-8111-111111111102', 'A-', 3),
('11111111-1111-4111-8111-111111111102', 'A+', 7),
('11111111-1111-4111-8111-111111111102', 'B-', 2),
('11111111-1111-4111-8111-111111111102', 'B+', 8),
('11111111-1111-4111-8111-111111111102', 'AB-', 2),
('11111111-1111-4111-8111-111111111102', 'AB+', 4),
-- Anna Nagar
('11111111-1111-4111-8111-111111111103', 'O-', 0),
('11111111-1111-4111-8111-111111111103', 'O+', 5),
('11111111-1111-4111-8111-111111111103', 'A-', 2),
('11111111-1111-4111-8111-111111111103', 'A+', 4),
('11111111-1111-4111-8111-111111111103', 'B-', 0),
('11111111-1111-4111-8111-111111111103', 'B+', 6),
('11111111-1111-4111-8111-111111111103', 'AB-', 0),
('11111111-1111-4111-8111-111111111103', 'AB+', 2),
-- Velachery
('11111111-1111-4111-8111-111111111104', 'O-', 2),
('11111111-1111-4111-8111-111111111104', 'O+', 4),
('11111111-1111-4111-8111-111111111104', 'A-', 0),
('11111111-1111-4111-8111-111111111104', 'A+', 3),
('11111111-1111-4111-8111-111111111104', 'B-', 1),
('11111111-1111-4111-8111-111111111104', 'B+', 4),
('11111111-1111-4111-8111-111111111104', 'AB-', 0),
('11111111-1111-4111-8111-111111111104', 'AB+', 1),
-- T. Nagar
('11111111-1111-4111-8111-111111111105', 'O-', 3),
('11111111-1111-4111-8111-111111111105', 'O+', 9),
('11111111-1111-4111-8111-111111111105', 'A-', 2),
('11111111-1111-4111-8111-111111111105', 'A+', 5),
('11111111-1111-4111-8111-111111111105', 'B-', 2),
('11111111-1111-4111-8111-111111111105', 'B+', 7),
('11111111-1111-4111-8111-111111111105', 'AB-', 1),
('11111111-1111-4111-8111-111111111105', 'AB+', 3)
ON CONFLICT (hospital_id, blood_group) DO NOTHING;

-- Fake Doctors per hospital
INSERT INTO public.doctors (id, hospital_id, full_name, specialty, is_available) VALUES
-- Guindy
('22222222-2222-4222-8222-222222222101', '11111111-1111-4111-8111-111111111101', 'Dr. Karthik Subramanian (Demo)', 'Trauma Surgeon', TRUE),
('22222222-2222-4222-8222-222222222102', '11111111-1111-4111-8111-111111111101', 'Dr. Priya Natarajan (Demo)', 'Neurosurgeon', TRUE),
('22222222-2222-4222-8222-222222222103', '11111111-1111-4111-8111-111111111101', 'Dr. Arun Velu (Demo)', 'Emergency Physician', TRUE),
-- Adyar
('22222222-2222-4222-8222-222222222201', '11111111-1111-4111-8111-111111111102', 'Dr. Lakshmi Narayanan (Demo)', 'Trauma Surgeon', TRUE),
('22222222-2222-4222-8222-222222222202', '11111111-1111-4111-8111-111111111102', 'Dr. Sanjay Krishnan (Demo)', 'Cardiologist', TRUE),
('22222222-2222-4222-8222-222222222203', '11111111-1111-4111-8111-111111111102', 'Dr. Deepa Ramesh (Demo)', 'Burn Specialist', TRUE),
('22222222-2222-4222-8222-222222222204', '11111111-1111-4111-8111-111111111102', 'Dr. Vikram Mohan (Demo)', 'Emergency Physician', TRUE),
-- Anna Nagar
('22222222-2222-4222-8222-222222222301', '11111111-1111-4111-8111-111111111103', 'Dr. Revathi Sankar (Demo)', 'Trauma Surgeon', TRUE),
('22222222-2222-4222-8222-222222222302', '11111111-1111-4111-8111-111111111103', 'Dr. Naveen Balaji (Demo)', 'Orthopedic Surgeon', TRUE),
('22222222-2222-4222-8222-222222222303', '11111111-1111-4111-8111-111111111103', 'Dr. Divya Prasad (Demo)', 'Emergency Physician', TRUE),
-- Velachery
('22222222-2222-4222-8222-222222222401', '11111111-1111-4111-8111-111111111104', 'Dr. Suresh Kumar (Demo)', 'Trauma Surgeon', TRUE),
('22222222-2222-4222-8222-222222222402', '11111111-1111-4111-8111-111111111104', 'Dr. Anitha Raj (Demo)', 'Emergency Physician', TRUE),
('22222222-2222-4222-8222-222222222403', '11111111-1111-4111-8111-111111111104', 'Dr. Manoj Selvam (Demo)', 'Orthopedic Surgeon', FALSE),
-- T. Nagar
('22222222-2222-4222-8222-222222222501', '11111111-1111-4111-8111-111111111105', 'Dr. Kavitha Venkat (Demo)', 'Cardiologist', TRUE),
('22222222-2222-4222-8222-222222222502', '11111111-1111-4111-8111-111111111105', 'Dr. Hariharan Iyer (Demo)', 'Neurosurgeon', TRUE),
('22222222-2222-4222-8222-222222222503', '11111111-1111-4111-8111-111111111105', 'Dr. Meenakshi Sundaram (Demo)', 'Trauma Surgeon', TRUE),
('22222222-2222-4222-8222-222222222504', '11111111-1111-4111-8111-111111111105', 'Dr. Rajeshwari Devi (Demo)', 'Emergency Physician', TRUE)
ON CONFLICT (id) DO NOTHING;

-- Fake Equipment per hospital
INSERT INTO public.equipment (hospital_id, equipment_name, total_count, available_count) VALUES
('11111111-1111-4111-8111-111111111101', 'CT Scanner', 2, 1),
('11111111-1111-4111-8111-111111111101', 'Defibrillator', 6, 4),
('11111111-1111-4111-8111-111111111101', 'Portable X-Ray', 3, 2),
('11111111-1111-4111-8111-111111111102', 'CT Scanner', 2, 2),
('11111111-1111-4111-8111-111111111102', 'MRI', 1, 1),
('11111111-1111-4111-8111-111111111102', 'Defibrillator', 8, 6),
('11111111-1111-4111-8111-111111111103', 'CT Scanner', 1, 1),
('11111111-1111-4111-8111-111111111103', 'Defibrillator', 5, 3),
('11111111-1111-4111-8111-111111111103', 'Portable X-Ray', 2, 2),
('11111111-1111-4111-8111-111111111104', 'CT Scanner', 1, 1),
('11111111-1111-4111-8111-111111111104', 'Defibrillator', 4, 2),
('11111111-1111-4111-8111-111111111105', 'CT Scanner', 2, 2),
('11111111-1111-4111-8111-111111111105', 'Cath Lab', 2, 1),
('11111111-1111-4111-8111-111111111105', 'Defibrillator', 7, 5)
ON CONFLICT (hospital_id, equipment_name) DO NOTHING;

-- 2 Fake Sample Cases so Patient Linking & Care Timeline work in Phase 1
INSERT INTO public.emergency_cases (
    id, case_code, patient_name, age, sex, is_pregnant,
    injury_type, injury_notes, needs_blood, blood_group, allergies,
    pickup_address, pickup_lat, pickup_lng,
    calculated_severity, final_severity,
    assigned_hospital_id, match_reason, status
) VALUES
(
    '33333333-3333-4333-8333-333333333101',
    'CLN-DEMO-001',
    'Ravi Kumar (Fake Demo Patient)',
    34, 'male', FALSE,
    'Road Traffic Accident', 'Fake demo record for testing patient portal linking.',
    TRUE, 'O+', 'Penicillin',
    'Kathipara Junction, Chennai', 13.0076, 80.2055,
    'high', 'high',
    '11111111-1111-4111-8111-111111111101',
    'Seeded demo case assigned to Guindy Trauma Care Center (Demo)',
    'en_route'
),
(
    '33333333-3333-4333-8333-333333333102',
    'CLN-DEMO-002',
    'Meena Sundaram (Fake Demo Patient)',
    48, 'female', FALSE,
    'Chest Pain / Cardiac', 'Fake demo record for testing patient portal linking.',
    FALSE, 'A+', 'None known',
    'Pondy Bazaar, T. Nagar, Chennai', 13.0405, 80.2337,
    'medium', 'medium',
    '11111111-1111-4111-8111-111111111105',
    'Seeded demo case assigned to T. Nagar General & Cardiac Center (Demo)',
    'accepted'
)
ON CONFLICT (id) DO NOTHING;

INSERT INTO public.case_events (id, case_id, hospital_id, step_name, status, message) VALUES
(
    '44444444-4444-4444-8444-444444444101',
    '33333333-3333-4333-8333-333333333101',
    '11111111-1111-4111-8111-111111111101',
    'TRIAGE', 'warn',
    'Seeded demo case marked HIGH priority for prototype testing.'
),
(
    '44444444-4444-4444-8444-444444444102',
    '33333333-3333-4333-8333-333333333101',
    '11111111-1111-4111-8111-111111111101',
    'ROUTING', 'ok',
    'Assigned to Guindy Trauma Care Center (Demo) — ICU bed & Trauma Surgeon available.'
),
(
    '44444444-4444-4444-8444-444444444201',
    '33333333-3333-4333-8333-333333333102',
    '11111111-1111-4111-8111-111111111105',
    'TRIAGE', 'info',
    'Seeded demo case marked MEDIUM priority for prototype testing.'
),
(
    '44444444-4444-4444-8444-444444444202',
    '33333333-3333-4333-8333-333333333102',
    '11111111-1111-4111-8111-111111111105',
    'BOOKING', 'ok',
    'Accepted by T. Nagar General & Cardiac Center (Demo).'
)
ON CONFLICT (id) DO NOTHING;
