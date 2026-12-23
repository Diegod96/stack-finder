-- Community stories cache. Stories never affect the ranking.
-- YouTube entries must be refreshed or deleted within 30 days.
create table stories_cache (
    product_id text not null,
    source text not null check (source in ('hacker_news', 'youtube', 'x', 'reddit')),
    stories jsonb not null,             -- list[Story]
    fetched_at timestamptz not null,
    expires_at timestamptz not null,
    primary key (product_id, source),
    check (expires_at >= fetched_at)
);
create index on stories_cache (expires_at);
