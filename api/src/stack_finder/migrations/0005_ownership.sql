-- Who owns what. Everything saved before this has no owner. It stays as it was, but nothing reads,
-- resumes or changes it: the checks marked `not valid` skip old rows and hold for every write.
create table members (
    id uuid primary key default gen_random_uuid(),  -- the owner id. Never leaves the API
    issuer text not null check (issuer <> ''),      -- both from a verified sign-in, never an email
    subject text not null check (subject <> ''),
    disabled_at timestamptz,                        -- null for an active member
    created_at timestamptz not null default now(),
    unique (issuer, subject)
);

alter table projects
    add column owner_id uuid references members (id),
    add unique (id, owner_id),
    add constraint has_an_owner check (owner_id is not null) not valid,
    add constraint names_itself check (project ->> 'id' is not distinct from id) not valid;
create index on projects (owner_id);

-- Events, costs (`scope`), checkpoints (`thread_id`) and the report belong to whoever owns the run.
alter table runs
    add column owner_id uuid references members (id),
    add column project_id text,
    add foreign key (project_id, owner_id) references projects (id, owner_id) match full,
    add constraint has_an_owner check (owner_id is not null) not valid,
    add constraint is_about_its_project
        check (project_id is null or request #>> '{project,id}' is not distinct from project_id);
create index on runs (owner_id, project_id);

-- So a run cannot be deleted before its report, which would leave the report with no owner.
alter table reports
    add constraint belongs_to_its_run check (run_id is not distinct from id) not valid;

-- An old project or run gets an owner only after a person wrote down the proof here. The proof is
-- found outside this database: what a row says about itself proves nothing. Blank text is refused.
-- The proof is for the row as it was, so nothing else in it can change at the same time.
create table legacy_claims (
    item text not null check (item in ('projects', 'runs')),
    id text not null,
    owner_id uuid not null references members (id),
    proof text not null check (proof ~ '[[:alnum:]]'),
    -- For a run that was cut off: where its charges were matched with the AI provider's bill.
    spend_proof text check (spend_proof ~ '[[:alnum:]]'),
    approved_by text not null check (approved_by ~ '[[:alnum:]]'),
    approved_at timestamptz not null default now(),
    primary key (item, id)
);

create function keep_owner() returns trigger language plpgsql as $$
declare
    given text[] := '{owner_id,project_id}';
begin
    if old.owner_id is null and exists (
        select from legacy_claims c
        where c.item = tg_table_name and c.id = old.id and c.owner_id = new.owner_id
            and (to_jsonb(old) ->> 'status' is distinct from 'running' or c.spend_proof is not null)
    ) and (to_jsonb(new) - given)::text = (to_jsonb(old) - given)::text then
        return new;
    end if;
    raise exception '% %: an owner is only set on its own, with a proof in legacy_claims, and never changes',
        tg_table_name, old.id;
end $$;
create trigger keep_owner before update on projects for each row
    when (new.owner_id is distinct from old.owner_id) execute function keep_owner();
create trigger keep_owner before update on runs for each row
    when (new.owner_id is distinct from old.owner_id) execute function keep_owner();
