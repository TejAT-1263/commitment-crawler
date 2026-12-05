-- 015_email_verification.sql
-- Email verification for web accounts.
-- New signups start unverified and must click the link in their inbox before
-- they can connect Slack, start a checkout, or send test emails.
-- Everyone who signed up before this migration is treated as verified.
-- Idempotent.

ALTER TABLE app_users
  ADD COLUMN IF NOT EXISTS email_verified BOOLEAN;

UPDATE app_users SET email_verified = TRUE WHERE email_verified IS NULL;

ALTER TABLE app_users ALTER COLUMN email_verified SET DEFAULT FALSE;
ALTER TABLE app_users ALTER COLUMN email_verified SET NOT NULL;
