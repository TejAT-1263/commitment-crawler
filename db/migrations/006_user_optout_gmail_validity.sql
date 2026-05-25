-- Migration 006: user opt-out flag + Gmail token validity flag
-- Run once in Supabase SQL editor

ALTER TABLE users
    ADD COLUMN IF NOT EXISTS opted_out boolean NOT NULL DEFAULT false;

ALTER TABLE gmail_tokens
    ADD COLUMN IF NOT EXISTS is_valid boolean NOT NULL DEFAULT true;

-- Partial index — only rows where opted_out is true need fast lookup
CREATE INDEX IF NOT EXISTS idx_users_opted_out
    ON users(opted_out) WHERE opted_out = true;

-- Index for filtering valid tokens during polling
CREATE INDEX IF NOT EXISTS idx_gmail_tokens_valid
    ON gmail_tokens(is_valid) WHERE is_valid = true;
