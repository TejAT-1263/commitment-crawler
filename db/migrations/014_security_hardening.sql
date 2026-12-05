-- 014_security_hardening.sql
-- 1. Enable Row Level Security on every application table.
--    The backend uses the Supabase SERVICE ROLE key, which bypasses RLS, so the
--    app keeps working unchanged. With RLS on and no policies, the public
--    "anon" key (which Supabase exposes by design) can read/write NOTHING —
--    previously app_users (password hashes), google_tokens, promo_codes and
--    promo_code_redemptions had no RLS.
-- 2. Persist logout / password-reset session revocation across restarts.
-- Idempotent: safe to run more than once. Tables that don't exist are skipped.

DO $$
DECLARE
  t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'analytics_events', 'app_users', 'commitments', 'gmail_tokens',
    'google_tokens', 'integrity_scores', 'organizations', 'page_views',
    'password_reset_tokens', 'promo_code_redemptions', 'promo_codes',
    'reddit_posts', 'users', 'waitlist'
  ]
  LOOP
    IF to_regclass('public.' || t) IS NOT NULL THEN
      EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t);
    END IF;
  END LOOP;
END $$;

ALTER TABLE app_users
  ADD COLUMN IF NOT EXISTS tokens_invalid_before TIMESTAMPTZ;

-- 3. increment_promo_uses is SECURITY DEFINER (bypasses RLS). By default
--    PostgreSQL lets PUBLIC execute functions, and Supabase exposes them over
--    the REST API, so anyone with the anon key could burn promo code uses.
--    Only the backend (service_role) needs it.
DO $$
BEGIN
  IF to_regprocedure('public.increment_promo_uses(uuid)') IS NOT NULL THEN
    REVOKE EXECUTE ON FUNCTION public.increment_promo_uses(uuid) FROM PUBLIC, anon, authenticated;
    GRANT EXECUTE ON FUNCTION public.increment_promo_uses(uuid) TO service_role;
  END IF;
END $$;
