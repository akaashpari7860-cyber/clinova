-- ============================================================
-- Clinova Phase 1: Promote First User to Super Admin
-- Prototype - fake data - not for real medical use
--
-- Public signup ONLY creates 'patient' accounts for safety.
-- After you sign up once on /login.html with your email,
-- replace 'your-email@example.com' below (in BOTH places) and
-- run this entire file in Supabase SQL Editor.
--
-- Step 1 updates guard_profile_role_change() so the Supabase
-- SQL Editor owner (session_user = postgres/supabase_admin with
-- no website JWT) can bootstrap the first super_admin, while
-- keeping the guard strictly active for ALL website users.
-- ============================================================

-- 1. Keep role-change guard active for all website users, allow SQL Editor owner
CREATE OR REPLACE FUNCTION public.guard_profile_role_change()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    -- Website users always connect via PostgREST as session_user = 'authenticator',
    -- never as 'postgres' or 'supabase_admin'.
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

-- 2. Promote your email to the first Super Admin (replace the email below!)
UPDATE public.profiles
SET role = 'super_admin',
    full_name = 'Clinova Super Admin'
WHERE email = 'your-email@example.com';

-- 3. Verify it worked (should show role = 'super_admin'):
SELECT id, email, full_name, role, hospital_id
FROM public.profiles
WHERE email = 'your-email@example.com';
