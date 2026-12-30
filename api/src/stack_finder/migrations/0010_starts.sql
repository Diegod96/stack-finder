-- The key that the page sent with a start, and what was asked for with it. Asking again finds this
-- run and never begins a second one. Both go only when the run goes, so they are known for longer
-- than our Worker remembers a start (cloud/src/capacity.js). Runs from before this have none.
alter table runs
    add column start_key uuid,
    add column start_digest text check (start_digest ~ '^[0-9a-f]{64}$'),
    add constraint has_a_whole_start check ((start_key is null) = (start_digest is null)),
    add constraint one_run_for_each_start unique (owner_id, start_key);
