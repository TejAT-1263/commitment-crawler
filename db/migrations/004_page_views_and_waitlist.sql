-- ============================================================
--  004_page_views_and_waitlist.sql
--  Creates the page_views and waitlist tables used by the
--  landing page analytics and waitlist flow.
--  Run in Supabase SQL Editor. Safe to re-run.
-- ============================================================

-- ── page_views ─────────────────────────────────────────────
create table if not exists page_views (
    id          uuid primary key default uuid_generate_v4(),
    page        text not null default '',
    referrer    text not null default '',
    ua          text not null default '',
    created_at  timestamptz default now()
);

alter table page_views enable row level security;

do $$ begin
    create policy "service_role_all" on page_views for all using (true);
exception when duplicate_object then null;
end $$;

create index if not exists idx_page_views_created_at on page_views(created_at desc);

-- ── waitlist ───────────────────────────────────────────────
create table if not exists waitlist (
    id          uuid primary key default uuid_generate_v4(),
    email       text unique not null,
    source      text not null default 'landing',
    created_at  timestamptz default now()
);

alter table waitlist enable row level security;

do $$ begin
    create policy "service_role_all" on waitlist for all using (true);
exception when duplicate_object then null;
end $$;

create index if not exists idx_waitlist_created_at on waitlist(created_at desc);
