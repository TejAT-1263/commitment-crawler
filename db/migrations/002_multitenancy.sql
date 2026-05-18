-- ============================================================
--  002_multitenancy.sql — Multi-tenant support
--  Run AFTER 001_init.sql in Supabase SQL Editor
-- ============================================================

-- ── organizations ──────────────────────────────────────────
-- One row per Slack workspace that installs the app.
create table if not exists organizations (
    id                      uuid primary key default uuid_generate_v4(),
    slack_team_id           text unique not null,
    slack_team_name         text not null default '',
    bot_token               text not null,           -- encrypted at rest via Supabase vault
    admin_slack_user_id     text not null,
    plan_tier               text not null default 'free'
                                check (plan_tier in ('free', 'professional', 'workspace', 'self_hosted')),
    monitor_all_channels    boolean not null default true,
    confidence_threshold    float not null default 0.50,
    integrity_report_day    int not null default 0    -- 0=Sunday, 1=Mon ... 6=Sat
                                check (integrity_report_day between 0 and 6),
    manager_visibility      boolean not null default false,
    created_at              timestamptz default now()
);

alter table organizations enable row level security;
create policy "service_role_all" on organizations for all using (true);
create index if not exists idx_orgs_slack_team_id on organizations(slack_team_id);

-- ── Add org_id to users ────────────────────────────────────
alter table users
    add column if not exists org_id              uuid references organizations(id),
    add column if not exists calendar_connected  boolean not null default false,
    add column if not exists onboarded_at        timestamptz,
    add column if not exists last_reminded_at    timestamptz;   -- throttle calendar re-prompts

-- Composite unique: one user record per workspace
create unique index if not exists idx_users_slack_org
    on users(slack_user_id, org_id);
create index if not exists idx_users_org_id on users(org_id);

-- ── Add org_id to commitments ──────────────────────────────
alter table commitments
    add column if not exists org_id uuid references organizations(id);

create index if not exists idx_commitments_org_id on commitments(org_id);

-- ── Drop old unique constraint and replace with org-scoped one ──
-- (The original unique was (source_platform, message_ts) which is still valid
--  because Slack message_ts values are globally unique within a workspace,
--  and WhatsApp/Gmail message IDs are unique within their own systems.)

-- ── gmail_tokens ───────────────────────────────────────────
-- Stores per-user Gmail OAuth refresh tokens.
create table if not exists gmail_tokens (
    id              uuid primary key default uuid_generate_v4(),
    user_id         uuid references users(id) on delete cascade,
    org_id          uuid references organizations(id),
    access_token    text,
    refresh_token   text not null,
    token_expiry    timestamptz,
    gmail_address   text,
    last_history_id text,      -- Gmail API history ID for incremental sync
    created_at      timestamptz default now(),
    updated_at      timestamptz default now()
);

alter table gmail_tokens enable row level security;
create policy "service_role_all" on gmail_tokens for all using (true);
create unique index if not exists idx_gmail_tokens_user on gmail_tokens(user_id);

drop trigger if exists gmail_tokens_updated_at on gmail_tokens;
create trigger gmail_tokens_updated_at
    before update on gmail_tokens
    for each row execute function set_updated_at();

-- ── integrity_scores ───────────────────────────────────────
-- Stores weekly integrity score snapshots for trend tracking.
create table if not exists integrity_scores (
    id              uuid primary key default uuid_generate_v4(),
    org_id          uuid references organizations(id),
    user_id         text not null,
    week_start      date not null,
    total           int not null default 0,
    completed       int not null default 0,
    score           float generated always as (
                        case when total = 0 then 1.0
                        else completed::float / total::float end
                    ) stored,
    created_at      timestamptz default now(),
    unique(org_id, user_id, week_start)
);

alter table integrity_scores enable row level security;
create policy "service_role_all" on integrity_scores for all using (true);
create index if not exists idx_scores_org_user on integrity_scores(org_id, user_id);
