"""Queries on `boards`, the company job boards that are fetched."""

from dataclasses import dataclass
from datetime import datetime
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
