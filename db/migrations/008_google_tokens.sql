-- Migration 008: Google Calendar tokens table
-- Stores OAuth tokens per user for the direct Google Calendar integration.
-- Run once in Supabase SQL editor.

CREATE TABLE IF NOT EXISTS google_tokens (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     TEXT NOT NULL,
    org_id      UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    access_token  TEXT NOT NULL,
    refresh_token TEXT NOT NULL,
    token_expiry  TIMESTAMPTZ,
    created_at  TIMESTAMPTZ DEFAULT now(),
    updated_at  TIMESTAMPTZ DEFAULT now(),
    UNIQUE(user_id, org_id)
);

CREATE INDEX IF NOT EXISTS idx_google_tokens_user ON google_tokens(user_id);
