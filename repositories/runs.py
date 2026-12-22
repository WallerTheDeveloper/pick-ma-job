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

    async def start(self, run_id: int) -> None:
        """Mark the run as running from now."""
        await self._db.execute(
            "UPDATE pipeline_runs SET status = 'running', started_at = now() WHERE id = $1", run_id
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
