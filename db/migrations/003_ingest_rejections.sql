-- Postings that ingestion turned down, one row per posting.
CREATE TABLE ingest_rejections (
    board_id          bigint      NOT NULL REFERENCES boards (id),
    external_id       text        NOT NULL,
    url               text        NOT NULL,
    reason            text        NOT NULL,
    source_updated_at timestamptz,
    rejected_at       timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (board_id, external_id)
);
