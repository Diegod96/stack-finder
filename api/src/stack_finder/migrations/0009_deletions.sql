-- Members whose data is deleted, or is being deleted. A row outlives the member and is what keeps
-- them out. deletion.py writes it, and suppression.py compares it with a list outside this database.
create table deletions (
    owner_id uuid primary key,
    person text not null unique check (person ~ '^[0-9a-f]{64}$'),  -- see person_of
    started_at timestamptz not null default now(),
    finished_at timestamptz
);

-- What calls cost whose run is gone, by UTC day. It says nothing about who made them.
create table purged_charges (
    day date not null,
    model text not null,
    settled_calls int not null,
    settled_usd numeric not null,
    unresolved_calls int not null,  -- their cost was never known, so this is the high estimate
    unresolved_usd numeric not null,
    primary key (day, model)
);

create function person_of(issuer text, subject text) returns text language sql immutable
    return encode(sha256(convert_to(issuer || chr(10) || subject, 'UTF8')), 'hex');

-- The member's row is locked first. So whoever deletes them, and waits for that lock once the row in
-- `deletions` is saved, sees all that was written before it, and nothing is written after it.
create function not_for_the_deleted() returns trigger language plpgsql as $$
begin
    perform from members where id = new.owner_id for key share;
    if exists (select from deletions where owner_id = new.owner_id) then
        raise exception '%: the data of this owner was deleted', tg_table_name;
    end if;
    return new;
end $$;
create trigger not_for_the_deleted before insert or update of owner_id on projects
    for each row execute function not_for_the_deleted();
create trigger not_for_the_deleted before insert or update of owner_id on runs
    for each row execute function not_for_the_deleted();
create trigger not_for_the_deleted before insert or update of owner_id on imports
    for each row execute function not_for_the_deleted();
create trigger not_for_the_deleted before insert or update of owner_id on legacy_claims
    for each row execute function not_for_the_deleted();

create function stays_deleted() returns trigger language plpgsql as $$
begin
    if exists (
        select from deletions
        where owner_id = new.id or person = person_of(new.issuer, new.subject)
    ) and (
        tg_op = 'INSERT' or new.disabled_at is null
        or (new.id, new.issuer, new.subject) is distinct from (old.id, old.issuer, old.subject)
    ) then
        raise exception 'members: this member was deleted';
    end if;
    return new;
end $$;
create trigger stays_deleted before insert or update on members
    for each row execute function stays_deleted();
