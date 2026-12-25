-- What the hand-kept list said when this version was published, so that a later edit is seen.
-- Null in older versions: then the plan itself is compared with the list.
alter table plan_versions add column listed jsonb;  -- Plan
