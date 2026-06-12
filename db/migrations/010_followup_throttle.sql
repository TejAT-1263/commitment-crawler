-- Track when an accountability follow-up DM was last sent for a commitment,
-- so the 30-min scheduler doesn't re-ping the same overdue commitment repeatedly.

ALTER TABLE commitments
    ADD COLUMN IF NOT EXISTS last_followup_at TIMESTAMPTZ;
