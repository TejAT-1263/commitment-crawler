-- ============================================================
--  003_composio_column_rename.sql
--  Renames composio_entity → composio_entity_id to match code.
--  Run in Supabase SQL Editor after 001 and 002 migrations.
-- ============================================================

ALTER TABLE users
    RENAME COLUMN composio_entity TO composio_entity_id;
