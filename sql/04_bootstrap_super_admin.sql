-- ============================================================
-- Clinova Phase 1: Promote First User to Super Admin
-- Prototype - fake data - not for real medical use
--
-- Public signup ONLY creates 'patient' accounts for safety.
-- After you sign up once on the website with your email,
-- replace 'your-email@example.com' below and run this in
-- Supabase SQL Editor to make yourself the first Super Admin.
-- ============================================================

UPDATE public.profiles
SET role = 'super_admin',
    full_name = 'Clinova Super Admin'
WHERE email = 'your-email@example.com';

-- Verify it worked (should show role = 'super_admin'):
SELECT id, email, full_name, role, hospital_id
FROM public.profiles
WHERE email = 'your-email@example.com';
