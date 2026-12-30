-- Our Worker asks for the runs that are not finished every 30 seconds, and there are few of those.
create index runs_running on runs (created_at) where status = 'running';
