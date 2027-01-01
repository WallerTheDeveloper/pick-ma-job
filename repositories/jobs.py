"""Queries on `jobs`, the shared job corpus."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

import asyncpg

from core.models import Candidate, EmploymentType, SearchProfile, WorkMode
from repositories.boards import Ats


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
    rules_version: int | None = None  # of the checks it passed; None = not recorded


@dataclass(frozen=True, slots=True, kw_only=True)
class Job(NewJob):
    """A row of `jobs`, without its embedding."""

    id: UUID
    first_seen_at: datetime
    last_seen_at: datetime
    effective_posted_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class StoredPosting:
    """What tells whether a stored job must be checked again."""

    content_hash: str
    first_seen_at: datetime
    rules_version: int | None


@dataclass(frozen=True, slots=True)
class Posting:
    """The parts of a job that its postings on several boards have in common."""

    company_name: str
    title: str
    location_text: str


@dataclass(frozen=True, slots=True)
class JobText:
    """The texts of a job that are embedded."""

    id: UUID
    title: str
    company_name: str
    location_text: str
    description_short: str


@dataclass(frozen=True, slots=True, kw_only=True)
class JobCounts:
    """How many jobs are stored. Values that no job has are missing."""

    total: int
    by_language: Mapping[str, int]
    by_work_mode: Mapping[WorkMode, int]
    by_ats: Mapping[Ats, int]


class JobsRepo:
    """Reads and writes jobs."""

    def __init__(self, db: asyncpg.Pool | asyncpg.Connection) -> None:
        self._db = db

    async def upsert(self, job: NewJob) -> UUID:
        """Store a job seen just now and return its ID, which never changes.

        A new `content_hash` or `description_short` moves `updated_at` and clears the
        embedding, so the job is embedded again.
        """
        return await self._db.fetchval(
            """
            INSERT INTO jobs (
                board_id, external_id, url, apply_url, title, title_norm, company_name,
                company_name_norm, location_text, work_mode, country_codes, remote_countries,
                employment_type, language, source_posted_at, description_short, content_hash,
                rules_version
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17,
                    $18)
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
                rules_version = EXCLUDED.rules_version,
                last_seen_at = now(),
                embedding = CASE WHEN jobs.content_hash = EXCLUDED.content_hash
                                  AND jobs.description_short = EXCLUDED.description_short
                                 THEN jobs.embedding END,
                updated_at = CASE WHEN jobs.content_hash = EXCLUDED.content_hash
                                   AND jobs.description_short = EXCLUDED.description_short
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
            job.rules_version,
        )

    async def get(self, job_id: UUID) -> Job | None:
        """Return the job, or None if there is none."""
        row = await self._db.fetchrow(
            """
            SELECT id, board_id, external_id, url, apply_url, title, title_norm, company_name,
                   company_name_norm, location_text, work_mode, country_codes, remote_countries,
                   employment_type, language, source_posted_at, first_seen_at, last_seen_at,
                   effective_posted_at, description_short, content_hash, rules_version, updated_at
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

    async def counts(self) -> JobCounts:
        """Count the jobs in one scan, so that the numbers agree while a run changes them."""
        rows = await self._db.fetch(
            """
            SELECT CASE WHEN GROUPING(jobs.language) = 0 THEN 'language'
                        WHEN GROUPING(jobs.work_mode) = 0 THEN 'work_mode'
                        WHEN GROUPING(boards.ats) = 0 THEN 'ats'
                        ELSE 'total' END AS grouped_by,
                   COALESCE(jobs.language, jobs.work_mode, boards.ats) AS value,
                   count(*) AS jobs
            FROM jobs JOIN boards ON boards.id = jobs.board_id
            GROUP BY GROUPING SETS ((), (jobs.language), (jobs.work_mode), (boards.ats))
            """
        )
        counts: dict[str, dict[str | None, int]] = {
            "total": {},
            "language": {},
            "work_mode": {},
            "ats": {},
        }
        for row in rows:
            counts[row["grouped_by"]][row["value"]] = row["jobs"]
        return JobCounts(
            total=counts["total"][None],
            by_language=counts["language"],
            by_work_mode=counts["work_mode"],
            by_ats=counts["ats"],
        )

    async def stored_postings(self, board_id: int) -> dict[str, StoredPosting]:
        """Return the board's stored jobs by external ID."""
        rows = await self._db.fetch(
            """
            SELECT external_id, content_hash, first_seen_at, rules_version
            FROM jobs
            WHERE board_id = $1
            """,
            board_id,
        )
        return {
            row["external_id"]: StoredPosting(
                row["content_hash"], row["first_seen_at"], row["rules_version"]
            )
            for row in rows
        }

    async def postings_on_other_boards(
        self, company_name_norm: str, board_id: int
    ) -> list[Posting]:
        """Return the company's jobs that are stored from any board but this one."""
        rows = await self._db.fetch(
            """
            SELECT company_name, title, location_text
            FROM jobs
            WHERE company_name_norm = $1 AND board_id <> $2
            """,
            company_name_norm,
            board_id,
        )
        return [Posting(**row) for row in rows]

    async def mark_seen(self, board_id: int, external_ids: Sequence[str]) -> None:
        """Mark the board's jobs with these external IDs as seen just now."""
        await self._db.execute(
            """
            UPDATE jobs SET last_seen_at = now()
            WHERE board_id = $1 AND external_id = ANY($2::text[])
            """,
            board_id,
            external_ids,
        )

    async def delete(self, board_id: int, external_ids: Sequence[str]) -> int:
        """Delete the board's jobs with these external IDs; return how many were stored."""
        return _row_count(
            await self._db.execute(
                "DELETE FROM jobs WHERE board_id = $1 AND external_id = ANY($2::text[])",
                board_id,
                external_ids,
            )
        )

    async def delete_dead(self, board_ids: Sequence[int], seen_since: datetime) -> int:
        """Delete the jobs of these boards last seen before `seen_since`; return how many."""
        return _row_count(
            await self._db.execute(
                "DELETE FROM jobs WHERE board_id = ANY($1::bigint[]) AND last_seen_at < $2",
                board_ids,
                seen_since,
            )
        )

    async def delete_stale(self, max_age: timedelta) -> int:
        """Delete the jobs of all boards posted longer ago than `max_age`; return how many."""
        return _row_count(
            await self._db.execute(
                "DELETE FROM jobs WHERE effective_posted_at < now() - $1::interval", max_age
            )
        )

    async def delete_over_cap(self, cap: int) -> int:
        """Delete all but the `cap` newest jobs; return how many."""
        return _row_count(
            await self._db.execute(
                """
                DELETE FROM jobs
                WHERE id IN (
                    SELECT id FROM jobs ORDER BY effective_posted_at DESC, id OFFSET $1
                )
                """,
                cap,
            )
        )

    async def list_without_embedding(self, limit: int, after: UUID | None = None) -> list[JobText]:
        """Return a page of the jobs waiting to be embedded, by ID, that follow `after`."""
        rows = await self._db.fetch(
            """
            SELECT id, title, company_name, location_text, description_short
            FROM jobs
            WHERE embedding IS NULL AND id > $1
            ORDER BY id
            LIMIT $2
            """,
            after or UUID(int=0),
            limit,
        )
        return [JobText(**row) for row in rows]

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
        vector. Jobs without an embedding come last. An on-site or hybrid job without a country
        passes the country filters and is marked. The profile must be normalized as
        `SearchService` does it: the values are compared with the stored ones as they are.
        """
        # Compares with every job that passes; an index would rank first and filter afterwards.
        rows = await self._db.fetch(
            """
            SELECT id AS job_id, title, company_name AS company, location_text, work_mode,
                   country_codes, remote_countries,
                   work_mode = 'remote' AND remote_countries IS NULL AS remote_check_needed,
                   work_mode <> 'remote' AND country_codes = '{}' AS country_check_needed,
                   employment_type,
                   (effective_posted_at AT TIME ZONE 'UTC')::date AS posted_date,
                   language, left(description_short, 600) AS snippet, url,
                   1 - (embedding <=> $1::text::halfvec) AS similarity
            FROM jobs
            WHERE language = ANY($2::text[])
              AND (work_mode <> 'remote' AND (country_codes = '{}' OR country_codes && $3::text[])
                   OR work_mode = 'remote' AND (remote_countries IS NULL
                                                OR remote_countries && ARRAY['*', $4::text]))
              AND company_name_norm <> ALL($5::text[])
              AND id <> ALL($6::uuid[])
              AND (cardinality($7::text[]) = 0 OR work_mode = ANY($7::text[]))
              AND (cardinality($8::text[]) = 0 OR employment_type = 'unknown'
                   OR employment_type = ANY($8::text[]))
              AND (cardinality($9::text[]) = 0 OR work_mode = 'remote'
                   OR country_codes = '{}' OR country_codes && $9::text[])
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


def _row_count(status: str) -> int:
    """Read the number of rows from a command status such as `DELETE 3`."""
    return int(status.split()[-1])


def _vector_text(vector: Sequence[float]) -> str:
    """Write a vector as text, because asyncpg has no halfvec codec."""
    return f"[{','.join(str(float(value)) for value in vector)}]"
