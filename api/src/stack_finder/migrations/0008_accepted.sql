-- When the process that started a run knew that its session was saved. Without this nobody can tell
-- whether the start was accepted, so after a restart the run does no work and ends as failed.
alter table runs add column accepted_at timestamptz;
