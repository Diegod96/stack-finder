-- Shapes named here are in shapes.py. jsonb columns hold them exactly.

-- Reader. Only pages that loaded are stored.
create table page_cache (
    url text not null,
    settings jsonb not null,            -- ReaderSettings
    page jsonb not null,                -- Page
    fetched_at timestamptz not null,
    primary key (url, settings)
);

-- AI spending. scope is a run id, or 'prices:' and a date for the daily job.
create table spend_limits (
    scope text primary key,
    limit_usd numeric not null check (limit_usd >= 0)
);

create table ai_calls (
    id bigint generated always as identity primary key,
    scope text not null references spend_limits (scope),
    purpose text not null,
    model text not null,
    estimate_usd numeric not null check (estimate_usd >= 0),
    actual_usd numeric check (actual_usd >= 0),  -- null until a reply gives usage numbers
    created_at timestamptz not null default now()
);
create index on ai_calls (scope);

-- Price list. One row for each version of a plan. Old versions are the price history.
create table plan_versions (
    id bigint generated always as identity primary key,
    plan_id text not null,
    product_id text not null,
    plan jsonb not null,                -- Plan
    state text not null check (state in ('published', 'held', 'replaced', 'rejected')),
    held_because text,
    set_by_person boolean not null default false,
    created_at timestamptz not null default now(),
    decided_at timestamptz,
    check ((state = 'held') <= (held_because is not null))
);
create unique index one_published_version on plan_versions (plan_id) where state = 'published';
create unique index one_held_version on plan_versions (plan_id) where state = 'held';

-- One row for each vendor page or price feed the job reads.
create table source_checks (
    product_id text not null,
    url text not null,
    content_hash text,                  -- of the price section, from the last good read
    last_checked_at timestamptz,        -- last good read
    last_tried_at timestamptz not null,
    last_failure text check (last_failure in ('blocked', 'timed_out', 'empty', 'error')),
    primary key (product_id, url)
);

-- Projects, runs and saved reports.
create table projects (
    id text primary key,
    project jsonb not null,             -- Project
    created_at timestamptz not null default now()
);

create table runs (
    id text primary key,                -- also the AI spending scope
    request jsonb not null,             -- RunRequest
    status text not null check (status in ('running', 'done', 'failed', 'stopped_at_limit')),
    error text,
    created_at timestamptz not null default now(),
    finished_at timestamptz
);

create table run_events (
    run_id text not null references runs (id) on delete cascade,
    seq integer not null,
    event jsonb not null,               -- RunEvent
    primary key (run_id, seq)
);

create table reports (
    id text primary key,
    run_id text unique references runs (id) on delete set null,
    report jsonb not null,              -- Report
    created_at timestamptz not null default now()
);
