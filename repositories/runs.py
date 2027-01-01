"""Queries on `pipeline_runs`."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

import asyncpg

RunKind = Literal["manual", "cleanup"]
RunStatus = Literal["queued", "running", "done", "failed"]


@dataclass(frozen=True, slots=True)
class PipelineRun:
    """A row of `pipeline_runs`."""

    id: int
    kind: RunKind
    status: RunStatus
    started_at: datetime | None
    finished_at: datetime | None
    counts: Mapping[str, Any]
    error: str | None


def _to_run(row: asyncpg.Record) -> PipelineRun:
    return PipelineRun(**dict(row) | {"counts": json.loads(row["counts"])})


class RunsRepo:
    """Reads and writes pipeline runs."""

    def __init__(self, db: asyncpg.Pool | asyncpg.Connection) -> None:
        self._db = db

    async def create(self, kind: RunKind) -> PipelineRun:
        """Add a queued run."""
        row = await self._db.fetchrow(
            """
            INSERT INTO pipeline_runs (kind, status)
            VALUES ($1, 'queued')
            RETURNING id, kind, status, started_at, finished_at, counts::text AS counts, error
            """,
            kind,
        )
        return _to_run(row)

    async def start(self, run_id: int) -> datetime | None:
        """Mark a queued run as running from now, and return that time.

        Return None, changing nothing, if there is no such run or it isn't queued.
        """
        return await self._db.fetchval(
            """
            UPDATE pipeline_runs
            SET status = 'running', started_at = now()
            WHERE id = $1 AND status = 'queued'
            RETURNING started_at
            """,
            run_id,
        )

    async def fail_abandoned(self, kind: RunKind, own_run_id: int, error: str) -> int:
        """Mark all running runs of a kind but the caller's as failed; return how many.

        Only for a caller that holds the kind's lock: without it they may still be alive.
        """
        status = await self._db.execute(
            """
            UPDATE pipeline_runs
            SET status = 'failed', finished_at = now(), error = $2
            WHERE kind = $1 AND status = 'running' AND id <> $3
            """,
            kind,
            error,
            own_run_id,
        )
        return int(status.split()[-1])

    async def fail_unfinished(self, run_id: int, error: str) -> bool:
        """Mark the run as failed unless it has ended already; return whether that was needed."""
        status = await self._db.execute(
            """
            UPDATE pipeline_runs
            SET status = 'failed', finished_at = now(), error = $2
            WHERE id = $1 AND status IN ('queued', 'running')
            """,
            run_id,
            error,
        )
        return status != "UPDATE 0"

    async def try_lock_manual(self) -> bool:
        """Take the lock that lets one manual run at a time work, unless another one has it.

        Needs a repo on a connection, not on a pool. The lock is held until the connection is
        closed or returned to its pool, so a killed process can't leave it behind.
        """
        return await self._db.fetchval("SELECT pg_try_advisory_lock(hashtext('pipeline_manual'))")

    async def try_lock_cleanup(self) -> bool:
        """Like `try_lock_manual`, but for cleanups; neither lock blocks the other."""
        return await self._db.fetchval("SELECT pg_try_advisory_lock(hashtext('pipeline_cleanup'))")

    async def manual_lock_held(self) -> bool:
        """Return whether a manual run is at work, without taking its lock even for a moment."""
        # PostgreSQL shows the 64-bit key of the lock as two halves.
        return await self._db.fetchval(
            """
            SELECT EXISTS (
                SELECT FROM pg_locks
                WHERE locktype = 'advisory' AND granted AND objsubid = 1
                  AND database = (SELECT oid FROM pg_database WHERE datname = current_database())
                  AND ((classid::bigint << 32) | objid::bigint)
                      = hashtext('pipeline_manual')::bigint
            )
            """
        )

    async def finish(
        self,
        run_id: int,
        status: Literal["done", "failed"],
        counts: Mapping[str, Any],
        error: str | None = None,
    ) -> None:
        """Mark the run as ended now, with its outcome."""
        await self._db.execute(
            """
            UPDATE pipeline_runs
            SET status = $2, finished_at = now(), counts = $3::text::jsonb, error = $4
            WHERE id = $1
            """,
            run_id,
            status,
            json.dumps(dict(counts)),
            error,
        )

    async def get(self, run_id: int) -> PipelineRun | None:
        """Return the run, or None if there is none."""
        row = await self._db.fetchrow(
            """
            SELECT id, kind, status, started_at, finished_at, counts::text AS counts, error
            FROM pipeline_runs
            WHERE id = $1
            """,
            run_id,
        )
        return _to_run(row) if row else None

    async def list_recent(self, limit: int) -> list[PipelineRun]:
        """Return the newest runs of every kind, newest first."""
        rows = await self._db.fetch(
            """
            SELECT id, kind, status, started_at, finished_at, counts::text AS counts, error
            FROM pipeline_runs
            ORDER BY id DESC
            LIMIT $1
            """,
            limit,
        )
        return [_to_run(row) for row in rows]

    async def latest_unfinished(self, kind: RunKind) -> PipelineRun | None:
        """Return the kind's newest run that is stored as queued or running.

        Its process may be dead: the status alone doesn't prove that the run goes on.
        """
        row = await self._db.fetchrow(
            """
            SELECT id, kind, status, started_at, finished_at, counts::text AS counts, error
            FROM pipeline_runs
            WHERE kind = $1 AND status IN ('queued', 'running')
            ORDER BY id DESC
            LIMIT 1
            """,
            kind,
        )
        return _to_run(row) if row else None
