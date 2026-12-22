"""Queries on `ingest_rejections`, the postings that ingestion turned down."""

from dataclasses import dataclass
from datetime import datetime

import asyncpg


@dataclass(frozen=True, slots=True)
class Rejection:
    """A row of `ingest_rejections`."""

    board_id: int
    external_id: str
    url: str
    reason: str
    source_updated_at: datetime | None
    rejected_at: datetime


class RejectionsRepo:
    """Reads and writes rejections."""

    def __init__(self, db: asyncpg.Pool | asyncpg.Connection) -> None:
        self._db = db

    async def record(
        self,
        board_id: int,
        external_id: str,
        url: str,
        reason: str,
        source_updated_at: datetime | None,
    ) -> None:
        """Record a rejection made just now, replacing an earlier one of the same posting."""
        await self._db.execute(
            """
            INSERT INTO ingest_rejections (board_id, external_id, url, reason, source_updated_at)
            VALUES ($1, $2, $3, $4, $5)
            ON CONFLICT (board_id, external_id) DO UPDATE SET
                url = EXCLUDED.url,
                reason = EXCLUDED.reason,
                source_updated_at = EXCLUDED.source_updated_at,
                rejected_at = now()
            """,
            board_id,
            external_id,
            url,
            reason,
            source_updated_at,
        )

    async def get(self, board_id: int, external_id: str) -> Rejection | None:
        """Return the rejection, or None if there is none."""
        row = await self._db.fetchrow(
            """
            SELECT board_id, external_id, url, reason, source_updated_at, rejected_at
            FROM ingest_rejections
            WHERE board_id = $1 AND external_id = $2
            """,
            board_id,
            external_id,
        )
        return Rejection(**row) if row else None
