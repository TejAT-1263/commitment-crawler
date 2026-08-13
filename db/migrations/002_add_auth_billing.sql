-- ============================================================
-- Migration 002: App user auth + plan/billing columns
-- Run this once in your Supabase SQL editor.
-- ============================================================

-- Table for web app accounts (separate from Slack users).
-- One account per team admin / billing owner.
CREATE TABLE IF NOT EXISTS app_users (
  id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  email            TEXT UNIQUE NOT NULL,
  full_name        TEXT DEFAULT '',
  hashed_password  TEXT NOT NULL,
  created_at       TIMESTAMPTZ DEFAULT now(),
  last_login_at    TIMESTAMPTZ
);

-- Billing / plan columns on organizations
ALTER TABLE organizations
  ADD COLUMN IF NOT EXISTS plan             TEXT DEFAULT 'sandbox'
    CHECK (plan IN ('sandbox','professional','workspace','self_hosted')),
  ADD COLUMN IF NOT EXISTS plan_status      TEXT DEFAULT 'active'
    CHECK (plan_status IN ('active','trialing','past_due','canceled')),
  ADD COLUMN IF NOT EXISTS admin_user_id    UUID REFERENCES app_users(id) ON DELETE SET NULL,
  ADD COLUMN IF NOT EXISTS admin_email      TEXT,
  -- when the current paid period ends; NULL = sandbox / no expiry
  ADD COLUMN IF NOT EXISTS plan_expires_at  TIMESTAMPTZ,
  -- throttle: track when the admin was last DM'd about a plan limit / expiry
  ADD COLUMN IF NOT EXISTS plan_notified_at TIMESTAMPTZ,
  -- Legacy subscription ID column kept for backward compatibility with older billing flows
  ADD COLUMN IF NOT EXISTS razorpay_subscription_id TEXT;

-- Index so /api/me can quickly look up org by auth user
CREATE INDEX IF NOT EXISTS idx_orgs_admin_user_id ON organizations(admin_user_id);
CREATE INDEX IF NOT EXISTS idx_orgs_admin_email   ON organizations(admin_email);
