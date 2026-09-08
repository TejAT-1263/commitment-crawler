-- 013_paddle_customer_id.sql
-- Add paddle_customer_id to organizations for Paddle Retain (pwCustomer).
-- Idempotent: IF NOT EXISTS guard.

ALTER TABLE organizations
  ADD COLUMN IF NOT EXISTS paddle_customer_id TEXT;
