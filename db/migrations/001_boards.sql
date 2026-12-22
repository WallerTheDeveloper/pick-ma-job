-- Company job boards that the fetchers read.
CREATE TABLE boards (
    id                   bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ats                  text        NOT NULL CHECK (ats IN ('greenhouse', 'ashby')),
    slug                 text        NOT NULL,
    company_name         text,       -- NULL for rejected boards
    status               text        NOT NULL CHECK (status IN ('active', 'unverified', 'rejected')),
    source               text        NOT NULL CHECK (source IN ('common_crawl')),
    last_fetch_at        timestamptz,
    last_success_at      timestamptz,
    last_http_status     integer,
    consecutive_failures integer     NOT NULL DEFAULT 0,
    created_at           timestamptz NOT NULL DEFAULT now(),
    UNIQUE (ats, slug)
);
