-- Add 'growth' (and 'enterprise') to the allowed plan values — these exist in
-- PLAN_CONFIG / pricing already but were never added to the DB check constraint,
-- causing Paddle webhook updates to growth to fail with a 23514 violation.

ALTER TABLE organizations DROP CONSTRAINT organizations_plan_check;

ALTER TABLE organizations
    ADD CONSTRAINT organizations_plan_check
    CHECK (plan IN ('sandbox','professional','workspace','growth','enterprise','self_hosted'));
