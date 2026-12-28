-- The sign-in that started a run, so that its paid work stops when that ends. Never the token.
-- An older run has none, so it does no more work.
alter table runs add column session_id text check (session_id <> '');

-- How many projects a member had read on a UTC day, whether or not it worked.
create table imports (
    owner_id uuid not null references members (id),
    day date not null,
    used int not null check (used > 0),
    primary key (owner_id, day)
);
