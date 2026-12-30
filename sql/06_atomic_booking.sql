-- ============================================================
-- Clinova Phase 6: Atomic Booking & Resource Release RPCs
-- Prototype - fake data - not for real medical use
--
-- Reserves bed, safe blood unit (if bleeding), and specialist
-- doctor in ONE Postgres transaction with row-level FOR UPDATE
-- locks so two patients can NEVER book the same resource.
--
-- Run this ONCE in Supabase SQL Editor. Safe to re-run.
-- ============================================================

-- Helper: compatible red cell donor groups in safe preference order
CREATE OR REPLACE FUNCTION public.compatible_blood_groups(p_patient_group TEXT)
RETURNS TEXT[]
LANGUAGE sql
IMMUTABLE
AS $$
    SELECT CASE COALESCE(p_patient_group, 'Unknown')
        WHEN 'O-'  THEN ARRAY['O-']
        WHEN 'O+'  THEN ARRAY['O+', 'O-']
        WHEN 'A-'  THEN ARRAY['A-', 'O-']
        WHEN 'A+'  THEN ARRAY['A+', 'A-', 'O+', 'O-']
        WHEN 'B-'  THEN ARRAY['B-', 'O-']
        WHEN 'B+'  THEN ARRAY['B+', 'B-', 'O+', 'O-']
        WHEN 'AB-' THEN ARRAY['AB-', 'A-', 'B-', 'O-']
        WHEN 'AB+' THEN ARRAY['AB+', 'AB-', 'A+', 'A-', 'B+', 'B-', 'O+', 'O-']
        ELSE ARRAY['O-']
    END;
$$;

-- Helper: map injury type to needed specialist (mirrors backend/matching.py)
CREATE OR REPLACE FUNCTION public.needed_specialty_for_injury(p_injury_type TEXT)
RETURNS TEXT
LANGUAGE sql
IMMUTABLE
AS $$
    SELECT CASE TRIM(COALESCE(p_injury_type, ''))
        WHEN 'Road Traffic Accident'              THEN 'Trauma Surgeon'
        WHEN 'Severe Bleeding / Stab Wound'       THEN 'Trauma Surgeon'
        WHEN 'Head / Brain Injury'                THEN 'Neurosurgeon'
        WHEN 'Stroke / Neurological'              THEN 'Neurosurgeon'
        WHEN 'Chest Pain / Cardiac'               THEN 'Cardiologist'
        WHEN 'Severe Burns'                       THEN 'Burn Specialist'
        WHEN 'Fracture / Orthopedic Trauma'       THEN 'Orthopedic Surgeon'
        WHEN 'Breathing Difficulty / Respiratory' THEN 'Emergency Physician'
        ELSE 'Emergency Physician'
    END;
$$;

-- 1. Atomic Accept & Reserve (bed + blood + doctor in ONE DB transaction)
CREATE OR REPLACE FUNCTION public.accept_hospital_request_atomic(
    p_request_id UUID,
    p_decision_note TEXT DEFAULT ''
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_role TEXT;
    v_user_hosp UUID;
    v_req public.hospital_requests%ROWTYPE;
    v_case public.emergency_cases%ROWTYPE;
    v_hosp public.hospitals%ROWTYPE;
    v_bed_type TEXT;
    v_specialty TEXT;
    v_doc public.doctors%ROWTYPE;
    v_blood_groups TEXT[];
    v_bg TEXT;
    v_blood_row public.blood_inventory%ROWTYPE;
    v_blood_reserved TEXT := NULL;
    v_blood_units INT := 0;
BEGIN
    v_role := public.current_user_role();
    v_user_hosp := public.current_user_hospital_id();

    IF v_role NOT IN ('doctor', 'hospital_admin', 'super_admin') THEN
        RAISE EXCEPTION 'Only doctor, hospital_admin, or super_admin can accept requests';
    END IF;

    -- Lock the request row
    SELECT * INTO v_req
    FROM public.hospital_requests
    WHERE id = p_request_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Hospital request not found';
    END IF;

    IF v_role IN ('doctor', 'hospital_admin') AND v_req.hospital_id <> v_user_hosp THEN
        RAISE EXCEPTION 'You can only accept requests sent to your own hospital';
    END IF;

    IF v_req.status <> 'pending' THEN
        RAISE EXCEPTION 'Request is no longer pending (current status: %)', v_req.status;
    END IF;

    IF v_req.expires_at <= NOW() THEN
        RAISE EXCEPTION 'Request has expired (2-minute reply window passed)';
    END IF;

    -- Lock the case row
    SELECT * INTO v_case
    FROM public.emergency_cases
    WHERE id = v_req.case_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Emergency case not found';
    END IF;

    IF v_case.status IN ('cancelled', 'discharged') THEN
        RAISE EXCEPTION 'Case is already %', v_case.status;
    END IF;

    -- Lock the hospital row and verify free bed
    SELECT * INTO v_hosp
    FROM public.hospitals
    WHERE id = v_req.hospital_id
    FOR UPDATE;

    v_bed_type := CASE WHEN v_case.final_severity = 'high' THEN 'icu' ELSE 'trauma' END;

    IF v_bed_type = 'icu' THEN
        IF v_hosp.icu_beds_available < 1 THEN
            RAISE EXCEPTION 'No free ICU bed available at %', v_hosp.name;
        END IF;
    ELSE
        IF v_hosp.trauma_beds_available < 1 THEN
            RAISE EXCEPTION 'No free trauma bed available at %', v_hosp.name;
        END IF;
    END IF;

    -- Lock one available specialist doctor row
    v_specialty := public.needed_specialty_for_injury(v_case.injury_type);
    SELECT * INTO v_doc
    FROM public.doctors
    WHERE hospital_id = v_req.hospital_id
      AND specialty = v_specialty
      AND is_available = TRUE
    ORDER BY full_name ASC
    LIMIT 1
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'No available % at %', v_specialty, v_hosp.name;
    END IF;

    -- Lock compatible blood row if bleeding / needs_blood
    IF v_case.needs_blood THEN
        v_blood_groups := public.compatible_blood_groups(v_case.blood_group);
        FOREACH v_bg IN ARRAY v_blood_groups LOOP
            SELECT * INTO v_blood_row
            FROM public.blood_inventory
            WHERE hospital_id = v_req.hospital_id
              AND blood_group = v_bg
              AND units_available >= 1
            FOR UPDATE;
            IF FOUND THEN
                v_blood_reserved := v_bg;
                v_blood_units := 1;
                EXIT;
            END IF;
        END LOOP;

        IF v_blood_reserved IS NULL THEN
            RAISE EXCEPTION 'No compatible blood unit available for % at %', v_case.blood_group, v_hosp.name;
        END IF;
    END IF;

    -- All checks passed: reserve bed, doctor, and blood atomically in THIS transaction
    IF v_bed_type = 'icu' THEN
        UPDATE public.hospitals
        SET icu_beds_available = icu_beds_available - 1
        WHERE id = v_req.hospital_id;
    ELSE
        UPDATE public.hospitals
        SET trauma_beds_available = trauma_beds_available - 1
        WHERE id = v_req.hospital_id;
    END IF;

    UPDATE public.doctors
    SET is_available = FALSE
    WHERE id = v_doc.id;

    IF v_blood_units > 0 THEN
        UPDATE public.blood_inventory
        SET units_available = units_available - v_blood_units
        WHERE id = v_blood_row.id;
    END IF;

    UPDATE public.hospital_requests
    SET status = 'accepted',
        bed_type_reserved = v_bed_type,
        blood_group_reserved = v_blood_reserved,
        blood_units_reserved = v_blood_units,
        doctor_id_reserved = v_doc.id,
        decision_note = COALESCE(p_decision_note, ''),
        decided_by = auth.uid()
    WHERE id = v_req.id;

    UPDATE public.emergency_cases
    SET status = 'accepted',
        assigned_hospital_id = v_req.hospital_id
    WHERE id = v_case.id;

    INSERT INTO public.case_events (case_id, hospital_id, step_name, status, message, actor_id)
    VALUES (
        v_case.id,
        v_req.hospital_id,
        'BOOKING',
        'ok',
        format(
            'Accepted by %s — atomically reserved 1 %s bed, %s (%s)%s.',
            v_hosp.name,
            UPPER(v_bed_type),
            v_doc.full_name,
            v_doc.specialty,
            CASE WHEN v_blood_units > 0 THEN ', and 1 unit of ' || v_blood_reserved || ' blood' ELSE '' END
        ),
        auth.uid()
    );

    RETURN jsonb_build_object(
        'ok', TRUE,
        'request_id', v_req.id,
        'case_id', v_case.id,
        'hospital_id', v_req.hospital_id,
        'bed_type_reserved', v_bed_type,
        'blood_group_reserved', v_blood_reserved,
        'blood_units_reserved', v_blood_units,
        'doctor_id_reserved', v_doc.id,
        'doctor_name', v_doc.full_name
    );
END;
$$;

-- 2. Atomic Release (on cancel, discharge, or reroute)
CREATE OR REPLACE FUNCTION public.release_case_resources_atomic(
    p_case_id UUID,
    p_new_case_status TEXT,
    p_reason TEXT DEFAULT ''
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_role TEXT;
    v_user_hosp UUID;
    v_case public.emergency_cases%ROWTYPE;
    v_req public.hospital_requests%ROWTYPE;
    v_released_count INT := 0;
BEGIN
    v_role := public.current_user_role();
    v_user_hosp := public.current_user_hospital_id();

    IF p_new_case_status NOT IN ('cancelled', 'discharged') THEN
        RAISE EXCEPTION 'Release status must be cancelled or discharged';
    END IF;

    IF v_role NOT IN ('ambulance', 'doctor', 'hospital_admin', 'super_admin') THEN
        RAISE EXCEPTION 'Access denied';
    END IF;

    IF p_new_case_status = 'discharged' AND v_role = 'ambulance' THEN
        RAISE EXCEPTION 'Only doctor, hospital_admin, or super_admin can discharge a patient';
    END IF;

    SELECT * INTO v_case
    FROM public.emergency_cases
    WHERE id = p_case_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Emergency case not found';
    END IF;

    IF v_role IN ('doctor', 'hospital_admin') AND v_case.assigned_hospital_id <> v_user_hosp THEN
        RAISE EXCEPTION 'You can only release resources for cases at your own hospital';
    END IF;

    -- Release any accepted reservations atomically
    FOR v_req IN
        SELECT * FROM public.hospital_requests
        WHERE case_id = p_case_id AND status = 'accepted'
        FOR UPDATE
    LOOP
        IF v_req.bed_type_reserved = 'icu' THEN
            UPDATE public.hospitals
            SET icu_beds_available = LEAST(icu_beds_total, icu_beds_available + 1)
            WHERE id = v_req.hospital_id;
        ELSIF v_req.bed_type_reserved = 'trauma' THEN
            UPDATE public.hospitals
            SET trauma_beds_available = LEAST(trauma_beds_total, trauma_beds_available + 1)
            WHERE id = v_req.hospital_id;
        END IF;

        IF v_req.doctor_id_reserved IS NOT NULL THEN
            UPDATE public.doctors
            SET is_available = TRUE
            WHERE id = v_req.doctor_id_reserved;
        END IF;

        IF v_req.blood_units_reserved > 0 AND v_req.blood_group_reserved IS NOT NULL THEN
            UPDATE public.blood_inventory
            SET units_available = units_available + v_req.blood_units_reserved
            WHERE hospital_id = v_req.hospital_id
              AND blood_group = v_req.blood_group_reserved;
        END IF;

        UPDATE public.hospital_requests
        SET status = CASE WHEN p_new_case_status = 'cancelled' THEN 'cancelled' ELSE 'released' END,
            decision_note = COALESCE(NULLIF(p_reason, ''), decision_note)
        WHERE id = v_req.id;

        v_released_count := v_released_count + 1;
    END LOOP;

    -- Cancel any still-pending requests for this case
    UPDATE public.hospital_requests
    SET status = 'cancelled'
    WHERE case_id = p_case_id AND status = 'pending';

    UPDATE public.emergency_cases
    SET status = p_new_case_status
    WHERE id = p_case_id;

    INSERT INTO public.case_events (case_id, hospital_id, step_name, status, message, actor_id)
    VALUES (
        p_case_id,
        v_case.assigned_hospital_id,
        'RELEASE',
        'info',
        format(
            'Case marked %s%s. Released %s active hospital reservation(s).',
            UPPER(p_new_case_status),
            CASE WHEN COALESCE(p_reason, '') <> '' THEN ' (' || p_reason || ')' ELSE '' END,
            v_released_count
        ),
        auth.uid()
    );

    RETURN jsonb_build_object(
        'ok', TRUE,
        'case_id', p_case_id,
        'new_status', p_new_case_status,
        'released_reservations', v_released_count
    );
END;
$$;

REVOKE ALL ON FUNCTION public.accept_hospital_request_atomic(UUID, TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.release_case_resources_atomic(UUID, TEXT, TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.accept_hospital_request_atomic(UUID, TEXT) TO authenticated;
GRANT EXECUTE ON FUNCTION public.release_case_resources_atomic(UUID, TEXT, TEXT) TO authenticated;
