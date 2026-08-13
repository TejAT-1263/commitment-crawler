-- Migration 011: Promo codes + trial support
-- Run in Supabase SQL editor or via CLI: supabase db push

-- 1. promo_codes — admin-generated unique codes
CREATE TABLE IF NOT EXISTS promo_codes (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code         TEXT UNIQUE NOT NULL,             -- the code users type in (e.g. "BETACC01")
    created_by   TEXT NOT NULL,                    -- admin email who generated it
    description  TEXT,                             -- internal note (e.g. "for YC W26 batch")
    max_uses     INT DEFAULT 1,                    -- NULL = unlimited
    uses_count   INT NOT NULL DEFAULT 0,
    trial_days   INT NOT NULL DEFAULT 30,
    expires_at   TIMESTAMPTZ,                      -- when the CODE expires (not the trial)
    is_active    BOOLEAN NOT NULL DEFAULT TRUE,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. promo_code_redemptions — which user used which code
CREATE TABLE IF NOT EXISTS promo_code_redemptions (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code_id     UUID NOT NULL REFERENCES promo_codes(id) ON DELETE RESTRICT,
    user_id     UUID NOT NULL REFERENCES app_users(id) ON DELETE CASCADE,
    redeemed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (user_id)   -- one redemption per user, ever
);

-- 3. Add trial_ends_at to app_users
ALTER TABLE app_users ADD COLUMN IF NOT EXISTS trial_ends_at TIMESTAMPTZ;

-- 4. Index for fast code lookup
CREATE INDEX IF NOT EXISTS idx_promo_codes_code ON promo_codes (code);

-- 5. RPC: atomically increment uses_count (avoids race conditions)
CREATE OR REPLACE FUNCTION increment_promo_uses(code_id_arg UUID)
RETURNS VOID
LANGUAGE sql
SECURITY DEFINER
AS $$
  UPDATE promo_codes
  SET uses_count = uses_count + 1
  WHERE id = code_id_arg;
$$;
