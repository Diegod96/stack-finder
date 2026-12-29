-- An AI call is one attempt, so that a crash can never pay for the same work twice (ai/spending.py).
-- reserved: nothing was sent. dispatching: it may have been. answered: `reply` or `failed` says how
-- it went. unsure: it may have been charged, and is never sent again. closed: nothing more to do.
alter table ai_calls
    add column attempt text,            -- which work this is, the same on every try
    add column digest text,             -- of the exact request
    add column state text not null default 'closed'
        check (state in ('reserved', 'dispatching', 'answered', 'unsure', 'closed')),
    add column reply json,              -- not jsonb, which refuses \u0000
    add column failed text;
create unique index one_open_attempt on ai_calls (attempt) where state <> 'closed';
create index on ai_calls (created_at);  -- for the month's sum

update ai_calls set state = 'unsure'
where actual_usd is null and scope in (select id from runs where status = 'running');

-- What a run sends to the AI for one tool, so that after a restart it asks exactly the same.
create table run_inputs (
    run_id text not null references runs (id),
    product_id text not null,
    inputs json not null,
    primary key (run_id, product_id)
);

-- The most that may be spent in one UTC month. These are proposed values, Diego has not chosen
-- them; change the row to change the cap.
create table month_limits (
    bucket text primary key,
    limit_usd numeric not null check (limit_usd >= 0)
);
insert into month_limits values ('research', 4), ('prices', 3);
