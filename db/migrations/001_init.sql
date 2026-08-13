-- ============================================================
--  001_init.sql — Commitment Crawler initial schema
--  Run this in: Supabase Dashboard → SQL Editor → New Query
-- ============================================================

-- Enable UUID generation
create extension if not exists "uuid-ossp";

-- ── users ──────────────────────────────────────────────────
-- Stores per-user settings and linked credentials.
create table if not exists users (
    id              uuid primary key default uuid_generate_v4(),
    slack_user_id   text unique not null,
    display_name    text,
    composio_entity text,              -- legacy calendar-auth field from an earlier integration
    created_at      timestamptz default now()
);

-- ── commitments ────────────────────────────────────────────
-- Core table. Every detected commitment lives here.
create table if not exists commitments (
    id                      uuid primary key default uuid_generate_v4(),
    user_id                 text not null,              -- Slack user ID
    channel_id              text not null,              -- Slack channel ID
    message_ts              text not null,              -- Slack message TS (unique msg ID)
    source_platform         text not null default 'slack',

    -- Extraction fields (mirrors CommitmentExtraction schema)
    is_commitment           boolean not null default true,
    task_summary            text not null default '',
    deadline                timestamptz,
    recipient_identity      text not null default '',
    urgency_classification  text not null default 'low' check (
                                urgency_classification in ('high', 'medium', 'low')
                            ),
    raw_context_snippet     text not null default '',
    confidence_score        float not null default 0.0 check (
                                confidence_score >= 0.0 and confidence_score <= 1.0
                            ),

    -- Pipeline state
    confirmed               boolean not null default false,
    completed               boolean not null default false,
    calendar_event_id       text,                       -- Google Calendar event ID after blocking

    created_at              timestamptz default now(),
    updated_at              timestamptz default now(),

    -- Prevent double-processing the same message
    unique(source_platform, message_ts)
);

-- ── Updated-at trigger ─────────────────────────────────────
create or replace function set_updated_at()
returns trigger as $$
begin
    new.updated_at = now();
    return new;
end;
$$ language plpgsql;

drop trigger if exists commitments_updated_at on commitments;
create trigger commitments_updated_at
    before update on commitments
    for each row execute function set_updated_at();

-- ── Row Level Security ─────────────────────────────────────
-- Enable RLS so the service role key bypasses it but anon keys cannot read data.
alter table commitments enable row level security;
alter table users enable row level security;

-- Service role can do everything
create policy "service_role_all" on commitments for all using (true);
create policy "service_role_all" on users for all using (true);

-- ── Indexes ────────────────────────────────────────────────
create index if not exists idx_commitments_user_id       on commitments(user_id);
create index if not exists idx_commitments_created_at    on commitments(created_at desc);
create index if not exists idx_commitments_confirmed     on commitments(confirmed);
create index if not exists idx_commitments_completed     on commitments(completed);
