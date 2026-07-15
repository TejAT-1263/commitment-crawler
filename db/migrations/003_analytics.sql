-- ============================================================
--  003_analytics.sql — Richer engagement analytics
--  Run AFTER 002_multitenancy.sql in Supabase SQL Editor
-- ============================================================

-- ── analytics_events ──────────────────────────────────────
-- Tracks granular visitor behaviour: scroll depth, CTA clicks,
-- session duration, etc. Complements the existing page_views table.
create table if not exists analytics_events (
    id              uuid primary key default uuid_generate_v4(),
    session_id      text not null,              -- anonymous UUID generated client-side
    page            text not null default '/',
    event_type      text not null,              -- 'scroll_depth' | 'cta_click' | 'session_end' | 'section_view'
    event_value     text,                       -- e.g. "50" for 50% scroll, "hero_cta" for CTA name
    referrer        text not null default '',
    ua              text not null default '',
    created_at      timestamptz default now()
);

alter table analytics_events enable row level security;
create policy "service_role_all" on analytics_events for all using (true);

create index if not exists idx_events_session_id   on analytics_events(session_id);
create index if not exists idx_events_event_type   on analytics_events(event_type);
create index if not exists idx_events_created_at   on analytics_events(created_at desc);
create index if not exists idx_events_page         on analytics_events(page);
