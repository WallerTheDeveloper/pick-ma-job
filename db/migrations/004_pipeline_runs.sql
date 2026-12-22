-- Pipeline runs and their outcome.
CREATE TABLE pipeline_runs (
    id          bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind        text        NOT NULL CHECK (kind IN ('manual', 'cleanup')),
    status      text        NOT NULL CHECK (status IN ('queued', 'running', 'done', 'failed')),
    started_at  timestamptz,
    finished_at timestamptz,
    counts      jsonb       NOT NULL DEFAULT '{}',
    error       text
);
