-- What tells whether a job must be checked again. NULL = checked before this was recorded.
ALTER TABLE jobs ADD COLUMN rules_version integer;
ALTER TABLE ingest_rejections
    ADD COLUMN content_hash  text,
    ADD COLUMN rules_version integer;
