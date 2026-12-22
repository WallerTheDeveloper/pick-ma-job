"""Queries on `jobs`, the shared job corpus."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

import asyncpg

WorkMode = Literal["onsite", "hybrid", "remote"]
EmploymentType = Literal["full_time", "part_time", "intern", "contract", "temporary", "unknown"]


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
        remote = row["remote_countries"]
        values = dict(row) | {
            "country_codes": tuple(row["country_codes"]),
            "remote_countries": None if remote is None else tuple(remote),
        }
        return Job(**values)

    async def set_embeddings(self, embeddings: Mapping[UUID, Sequence[float]]) -> None:
        """Store all the 384-value embeddings, or none if one fails.

        IDs without a job are ignored.
        """
        # asyncpg has no halfvec codec, so the vectors travel as text.
        await self._db.executemany(
            "UPDATE jobs SET embedding = $2::text::halfvec WHERE id = $1",
            [
                (job_id, f"[{','.join(str(float(value)) for value in vector)}]")
                for job_id, vector in embeddings.items()
            ],
        )
