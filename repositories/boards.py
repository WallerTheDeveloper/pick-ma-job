"""Queries on `boards`, the company job boards that are fetched."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

import asyncpg

Ats = Literal["greenhouse", "ashby"]
BoardStatus = Literal["active", "unverified", "rejected"]
BoardSource = Literal["common_crawl"]


@dataclass(frozen=True, slots=True)
class Board:
    """A row of `boards`."""

    id: int
    ats: Ats
    slug: str
    company_name: str | None
    status: BoardStatus
    source: BoardSource
    last_fetch_at: datetime | None
    last_success_at: datetime | None
    last_http_status: int | None
    consecutive_failures: int
    created_at: datetime


class BoardsRepo:
    """Reads and writes boards."""

    def __init__(self, db: asyncpg.Pool | asyncpg.Connection) -> None:
        self._db = db

    async def add(
        self,
        ats: Ats,
        slug: str,
        company_name: str | None,
        status: BoardStatus,
        source: BoardSource = "common_crawl",
    ) -> Board | None:
        """Add a board; return None, changing nothing, if it already exists."""
        row = await self._db.fetchrow(
            """
            INSERT INTO boards (ats, slug, company_name, status, source)
            VALUES ($1, $2, $3, $4, $5)
            ON CONFLICT (ats, slug) DO NOTHING
            RETURNING id, ats, slug, company_name, status, source, last_fetch_at,
                      last_success_at, last_http_status, consecutive_failures, created_at
            """,
            ats,
            slug,
            company_name,
            status,
            source,
        )
        return Board(**row) if row else None

    async def get(self, ats: Ats, slug: str) -> Board | None:
        """Return the board, or None if there is none."""
        row = await self._db.fetchrow(
            """
            SELECT id, ats, slug, company_name, status, source, last_fetch_at,
                   last_success_at, last_http_status, consecutive_failures, created_at
            FROM boards
            WHERE ats = $1 AND slug = $2
            """,
            ats,
            slug,
        )
        return Board(**row) if row else None

    async def list_due(self, retry_after: timedelta) -> list[Board]:
        """Return the active boards and the unverified ones last fetched `retry_after` ago or more.

        The least recently fetched come first, and new ones before all.
        """
        rows = await self._db.fetch(
            """
            SELECT id, ats, slug, company_name, status, source, last_fetch_at,
                   last_success_at, last_http_status, consecutive_failures, created_at
            FROM boards
            WHERE status = 'active'
               OR (status = 'unverified' AND last_fetch_at <= now() - $1::interval)
            ORDER BY last_fetch_at NULLS FIRST, id
            """,
            retry_after,
        )
        return [Board(**row) for row in rows]

    async def count_by_status(self) -> dict[BoardStatus, int]:
        """Count the boards by status; a status that no board has is missing."""
        rows = await self._db.fetch("SELECT status, count(*) AS boards FROM boards GROUP BY status")
        return {row["status"]: row["boards"] for row in rows}

    async def record_success(
        self, board_id: int, http_status: int | None, company_name: str | None = None
    ) -> None:
        """Record a fetch that worked just now, and the company's name if one is given.

        An unverified board becomes active again.
        """
        await self._db.execute(
            """
            UPDATE boards
            SET last_fetch_at = now(), last_success_at = now(), last_http_status = $2,
                consecutive_failures = 0, company_name = COALESCE($3, company_name),
                status = CASE WHEN status = 'unverified' THEN 'active' ELSE status END
            WHERE id = $1
            """,
            board_id,
            http_status,
            company_name,
        )

    async def record_failure(
        self, board_id: int, http_status: int | None, failure_limit: int
    ) -> None:
        """Record a fetch that failed just now; the `failure_limit`th in a row unverifies."""
        await self._db.execute(
            """
            UPDATE boards
            SET last_fetch_at = now(), last_http_status = $2,
                consecutive_failures = consecutive_failures + 1,
                status = CASE WHEN consecutive_failures + 1 >= $3 THEN 'unverified'
                              ELSE status END
            WHERE id = $1
            """,
            board_id,
            http_status,
            failure_limit,
        )

    async def record_outage(self, board_id: int, http_status: int | None) -> None:
        """Record a fetch that failed just now for a reason that says nothing about the board."""
        await self._db.execute(
            "UPDATE boards SET last_fetch_at = now(), last_http_status = $2 WHERE id = $1",
            board_id,
            http_status,
        )
