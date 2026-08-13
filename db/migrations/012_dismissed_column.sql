-- 012_dismissed_column.sql
-- Adds an explicit dismissed flag so "not a real commitment" is no longer
-- encoded as completed=true on an unconfirmed row.

ALTER TABLE commitments
    ADD COLUMN IF NOT EXISTS dismissed boolean NOT NULL DEFAULT false;

-- Repair legacy rows created before the dismissed column existed:
--   confirmed = false, completed = true  meant "dismissed"
UPDATE commitments
SET dismissed = true,
    completed = false
WHERE confirmed = false
  AND completed = true
  AND dismissed = false;

CREATE INDEX IF NOT EXISTS idx_commitments_dismissed ON commitments(dismissed);
