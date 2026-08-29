-- Migration: create reddit_posts table
-- Run this once in your Supabase SQL editor or via the CLI.

create table if not exists public.reddit_posts (
    id                  text primary key,          -- Reddit post ID (e.g. "1a2b3c")
    subreddit           text not null,
    title               text not null,
    body                text default '',
    author              text default '[deleted]',
    url                 text not null,
    score               integer default 0,
    num_comments        integer default 0,

    -- LLM classification scores (0-10)
    is_opportunity      boolean not null default false,
    problem_score       smallint not null default 0,
    icp_score           smallint not null default 0,
    commercial_intent   smallint not null default 0,
    self_promotion_risk smallint not null default 0,
    response_opportunity smallint not null default 0,

    -- LLM classification labels
    persona             text default 'other',
    pain_summary        text default '',
    exact_language      text[] default '{}',       -- up to 3 verbatim phrases
    recommended_action  text default 'skip',
    reply_angle         text default '',
    draft_reply         text default '',

    -- Human review flags
    reply_approved      boolean not null default false,
    reply_posted        boolean not null default false,

    -- Timestamps
    scanned_at          timestamptz not null default now(),
    updated_at          timestamptz not null default now()
);

-- Index for the approval queue (opportunities awaiting reply)
create index if not exists reddit_posts_opportunity_idx
    on public.reddit_posts (is_opportunity, reply_approved, reply_posted)
    where is_opportunity = true;

-- Index for time-based queries
create index if not exists reddit_posts_scanned_at_idx
    on public.reddit_posts (scanned_at desc);

-- Auto-update updated_at on any row change
create or replace function public.set_updated_at()
returns trigger language plpgsql as $$
begin
    new.updated_at = now();
    return new;
end;
$$;

drop trigger if exists reddit_posts_set_updated_at on public.reddit_posts;
create trigger reddit_posts_set_updated_at
    before update on public.reddit_posts
    for each row execute function public.set_updated_at();

-- RLS: service role has full access; no public access needed
alter table public.reddit_posts enable row level security;

create policy "Service role full access"
    on public.reddit_posts
    for all
    to service_role
    using (true)
    with check (true);
