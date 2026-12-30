"""Queries on `jobs`, the shared job corpus."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import asyncpg

from core.models import Candidate, EmploymentType, SearchProfile, WorkMode


@dataclass(frozen=True, slots=True, kw_only=True)
class NewJob:
    """The values a caller supplies for a job."""

    board_id: int
    external_id: str
    url: str
    apply_url: str | None
    title: str
    title_norm: str
    company_name: str
    company_name_norm: str
    location_text: str
    work_mode: WorkMode
    country_codes: tuple[str, ...]
    remote_countries: tuple[str, ...] | None  # None = not stated; ("*",) = open to all
    employment_type: EmploymentType
    language: str  # ISO 639-1
    source_posted_at: datetime | None
    description_short: str  # at most 4,000 characters
    content_hash: str


@dataclass(frozen=True, slots=True, kw_only=True)
class Job(NewJob):
    """A row of `jobs`, without its embedding."""

    id: UUID
    first_seen_at: datetime
    last_seen_at: datetime
    effective_posted_at: datetime
    updated_at: datetime


class JobsRepo:
    """Reads and writes jobs."""

    def __init__(self, db: asyncpg.Pool | asyncpg.Connection) -> None:
        self._db = db

    async def upsert(self, job: NewJob) -> UUID:
        """Store a job seen just now and return its ID, which never changes.

        A new `content_hash` moves `updated_at` and clears the embedding, so the
        job is embedded again.
        """
        return await self._db.fetchval(
            """
            INSERT INTO jobs (
                board_id, external_id, url, apply_url, title, title_norm, company_name,
                company_name_norm, location_text, work_mode, country_codes, remote_countries,
                employment_type, language, source_posted_at, description_short, content_hash
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17)
            ON CONFLICT (board_id, external_id) DO UPDATE SET
                url = EXCLUDED.url,
                apply_url = EXCLUDED.apply_url,
                title = EXCLUDED.title,
                title_norm = EXCLUDED.title_norm,
                company_name = EXCLUDED.company_name,
                company_name_norm = EXCLUDED.company_name_norm,
                location_text = EXCLUDED.location_text,
                work_mode = EXCLUDED.work_mode,
                country_codes = EXCLUDED.country_codes,
                remote_countries = EXCLUDED.remote_countries,
                employment_type = EXCLUDED.employment_type,
                language = EXCLUDED.language,
                source_posted_at = EXCLUDED.source_posted_at,
                description_short = EXCLUDED.description_short,
                content_hash = EXCLUDED.content_hash,
                last_seen_at = now(),
                embedding = CASE WHEN jobs.content_hash = EXCLUDED.content_hash
                                 THEN jobs.embedding END,
                updated_at = CASE WHEN jobs.content_hash = EXCLUDED.content_hash
                                  THEN jobs.updated_at ELSE now() END
            RETURNING id
            """,
            job.board_id,
            job.external_id,
            job.url,
            job.apply_url,
            job.title,
            job.title_norm,
            job.company_name,
            job.company_name_norm,
            job.location_text,
            job.work_mode,
            job.country_codes,
            job.remote_countries,
            job.employment_type,
            job.language,
            job.source_posted_at,
            job.description_short,
            job.content_hash,
        )

    async def get(self, job_id: UUID) -> Job | None:
        """Return the job, or None if there is none."""
        row = await self._db.fetchrow(
            """
            SELECT id, board_id, external_id, url, apply_url, title, title_norm, company_name,
                   company_name_norm, location_text, work_mode, country_codes, remote_countries,
                   employment_type, language, source_posted_at, first_seen_at, last_seen_at,
                   effective_posted_at, description_short, content_hash, updated_at
            FROM jobs
            WHERE id = $1
            """,
            job_id,
        )
        if row is None:
            return None
        values = dict(row) | {
            "country_codes": tuple(row["country_codes"]),
            "remote_countries": _optional_tuple(row["remote_countries"]),
        }
        return Job(**values)

    async def set_embeddings(self, embeddings: Mapping[UUID, Sequence[float]]) -> None:
        """Store all the 384-value embeddings, or none if one fails.

        IDs without a job are ignored.
        """
        await self._db.executemany(
            "UPDATE jobs SET embedding = $2::text::halfvec WHERE id = $1",
            [(job_id, _vector_text(vector)) for job_id, vector in embeddings.items()],
        )

    async def search(
        self, profile: SearchProfile, query_vector: Sequence[float] | None
    ) -> list[Candidate]:
        """Return the jobs that pass every hard filter, most similar first.

        Jobs of equal similarity are sorted newest first, and so are all jobs without a query
        vector. Jobs without an embedding come last. The profile must be normalized as
        `SearchService` does it: the values are compared with the stored ones as they are.
        """
        # Compares with every job that passes; an index would rank first and filter afterwards.
        rows = await self._db.fetch(
            """
            SELECT id AS job_id, title, company_name AS company, location_text, work_mode,
                   country_codes, remote_countries,
                   work_mode = 'remote' AND remote_countries IS NULL AS remote_check_needed,
                   employment_type,
                   (effective_posted_at AT TIME ZONE 'UTC')::date AS posted_date,
                   language, left(description_short, 600) AS snippet, url,
                   1 - (embedding <=> $1::text::halfvec) AS similarity
            FROM jobs
            WHERE language = ANY($2::text[])
              AND (work_mode <> 'remote' AND country_codes && $3::text[]
                   OR work_mode = 'remote' AND (remote_countries IS NULL
                                                OR remote_countries && ARRAY['*', $4::text]))
              AND company_name_norm <> ALL($5::text[])
              AND id <> ALL($6::uuid[])
              AND (cardinality($7::text[]) = 0 OR work_mode = ANY($7::text[]))
              AND (cardinality($8::text[]) = 0 OR employment_type = 'unknown'
                   OR employment_type = ANY($8::text[]))
              AND (cardinality($9::text[]) = 0 OR work_mode = 'remote'
                   OR country_codes && $9::text[])
            ORDER BY embedding <=> $1::text::halfvec, effective_posted_at DESC, id
            LIMIT $10
            """,
            None if query_vector is None else _vector_text(query_vector),
            profile.languages,
            profile.work_rights_countries,
            profile.residence_country,
            profile.blacklist,
            profile.seen_job_ids,
            profile.work_modes,
            profile.employment_types,
            profile.preferred_countries,
            profile.limit,
        )
        return [
            Candidate(
                **dict(row)
                | {
                    "country_codes": tuple(row["country_codes"]),
                    "remote_countries": _optional_tuple(row["remote_countries"]),
                }
            )
            for row in rows
        ]


def _optional_tuple(values: list[str] | None) -> tuple[str, ...] | None:
    return None if values is None else tuple(values)


def _vector_text(vector: Sequence[float]) -> str:
    """Write a vector as text, because asyncpg has no halfvec codec."""
    return f"[{','.join(str(float(value)) for value in vector)}]"
