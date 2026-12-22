-- The shared job corpus. `id` is the public job ID and never changes.
CREATE TABLE jobs (
    id                  uuid         PRIMARY KEY DEFAULT gen_random_uuid(),
    board_id            bigint       NOT NULL REFERENCES boards (id),
    external_id         text         NOT NULL,
    url                 text         NOT NULL,
    apply_url           text,
    title               text         NOT NULL,
    title_norm          text         NOT NULL,
    company_name        text         NOT NULL,
    company_name_norm   text         NOT NULL,
    location_text       text         NOT NULL,
    work_mode           text         NOT NULL CHECK (work_mode IN ('onsite', 'hybrid', 'remote')),
    country_codes       text[]       NOT NULL,
    remote_countries    text[],      -- NULL = not stated; {'*'} = open to all
    employment_type     text         NOT NULL CHECK (employment_type IN (
                            'full_time', 'part_time', 'intern', 'contract', 'temporary', 'unknown'
                        )),
    language            text         NOT NULL,  -- ISO 639-1
    source_posted_at    timestamptz,
    first_seen_at       timestamptz  NOT NULL DEFAULT now(),
    last_seen_at        timestamptz  NOT NULL DEFAULT now(),
    -- LEAST ignores NULL, so a missing source date gives first_seen_at.
    effective_posted_at timestamptz  NOT NULL
                        GENERATED ALWAYS AS (LEAST(source_posted_at, first_seen_at)) STORED,
    description_short   text         NOT NULL CHECK (char_length(description_short) <= 4000),
    content_hash        text         NOT NULL,
    embedding           halfvec(384),  -- NULL = waiting to be embedded
    updated_at          timestamptz  NOT NULL DEFAULT now(),
    UNIQUE (board_id, external_id)
);

CREATE INDEX jobs_language_idx ON jobs (language);
CREATE INDEX jobs_work_mode_idx ON jobs (work_mode);
CREATE INDEX jobs_effective_posted_at_idx ON jobs (effective_posted_at);
CREATE INDEX jobs_company_name_norm_idx ON jobs (company_name_norm);
CREATE INDEX jobs_country_codes_idx ON jobs USING gin (country_codes);
CREATE INDEX jobs_remote_countries_idx ON jobs USING gin (remote_countries);
