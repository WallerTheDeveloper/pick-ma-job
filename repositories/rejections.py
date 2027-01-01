"""Queries on `ingest_rejections`, the postings that ingestion turned down."""

from collections.abc import Sequence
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
    content_hash: str | None  # None = not recorded, as for the next one
    rules_version: int | None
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
        content_hash: str,
        rules_version: int,
    ) -> None:
        """Record a rejection made just now, replacing an earlier one of the same posting."""
        await self._db.execute(
            """
            INSERT INTO ingest_rejections (
                board_id, external_id, url, reason, source_updated_at, content_hash, rules_version
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7)
            ON CONFLICT (board_id, external_id) DO UPDATE SET
                url = EXCLUDED.url,
                reason = EXCLUDED.reason,
                source_updated_at = EXCLUDED.source_updated_at,
                content_hash = EXCLUDED.content_hash,
                rules_version = EXCLUDED.rules_version,
                rejected_at = now()
            """,
            board_id,
            external_id,
            url,
            reason,
            source_updated_at,
            content_hash,
            rules_version,
        )

    async def get(self, board_id: int, external_id: str) -> Rejection | None:
        """Return the rejection, or None if there is none."""
        row = await self._db.fetchrow(
            """
            SELECT board_id, external_id, url, reason, source_updated_at, content_hash,
                   rules_version, rejected_at
            FROM ingest_rejections
            WHERE board_id = $1 AND external_id = $2
            """,
            board_id,
            external_id,
        )
        return Rejection(**row) if row else None

    async def of_board(self, board_id: int) -> dict[str, Rejection]:
        """Return a board's rejections by external ID."""
        rows = await self._db.fetch(
            """
            SELECT board_id, external_id, url, reason, source_updated_at, content_hash,
                   rules_version, rejected_at
            FROM ingest_rejections
            WHERE board_id = $1
            """,
            board_id,
        )
        return {row["external_id"]: Rejection(**row) for row in rows}

    async def delete(self, board_id: int, external_ids: Sequence[str]) -> None:
        """Delete the board's rejections of these postings, if there are any."""
        await self._db.execute(
            "DELETE FROM ingest_rejections WHERE board_id = $1 AND external_id = ANY($2::text[])",
            board_id,
            external_ids,
        )
