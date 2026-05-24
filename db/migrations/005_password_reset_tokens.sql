-- ============================================================
--  005_password_reset_tokens.sql
--  Stores time-limited tokens for the password reset flow.
--  Run in Supabase SQL Editor.
-- ============================================================

CREATE TABLE IF NOT EXISTS password_reset_tokens (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email       TEXT NOT NULL,
    token       TEXT UNIQUE NOT NULL,
    expires_at  TIMESTAMPTZ NOT NULL,
    used_at     TIMESTAMPTZ,
    created_at  TIMESTAMPTZ DEFAULT now()
);

ALTER TABLE password_reset_tokens ENABLE ROW LEVEL SECURITY;

DO $$ BEGIN
    CREATE POLICY "service_role_all" ON password_reset_tokens FOR ALL USING (true);
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

-- Expire tokens automatically via index (no cron needed — just filter in queries)
CREATE INDEX IF NOT EXISTS idx_prt_token     ON password_reset_tokens(token);
CREATE INDEX IF NOT EXISTS idx_prt_expires   ON password_reset_tokens(expires_at);
