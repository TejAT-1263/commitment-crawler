-- Migration 007: Add UNIQUE(message_ts, user_id) so the upsert conflict key
-- in insert_commitment works correctly.
--
-- The code uses on_conflict="message_ts,user_id" which requires this index.
-- Without it PostgREST falls back to an insert (duplicates) or throws a
-- constraint error (if the global source_platform,message_ts index fires first).
--
-- Run once in Supabase SQL editor.

CREATE UNIQUE INDEX IF NOT EXISTS idx_commitments_ts_user
    ON commitments(message_ts, user_id);
