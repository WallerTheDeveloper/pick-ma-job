"""`RejectionsRepo` against a real database."""

from datetime import timedelta

import asyncpg

from repositories.boards import Board
from repositories.rejections import Rejection, RejectionsRepo


async def test_record_and_get(conn: asyncpg.Connection, board: Board) -> None:
    repo = RejectionsRepo(conn)
    await repo.record(board.id, "42", "https://example.com/42", "language", None)
    now = await conn.fetchval("SELECT now()")
    assert await repo.get(board.id, "42") == Rejection(
        board.id, "42", "https://example.com/42", "language", None, now
    )


async def test_get_missing(conn: asyncpg.Connection, board: Board) -> None:
    assert await RejectionsRepo(conn).get(board.id, "missing") is None


async def test_record_twice_keeps_the_newest(conn: asyncpg.Connection, board: Board) -> None:
    repo = RejectionsRepo(conn)
    await repo.record(board.id, "42", "https://example.com/42", "language", None)
    # now() is fixed in a transaction, so backdate the row to see its time move.
    await conn.execute("UPDATE ingest_rejections SET rejected_at = now() - interval '1 day'")
    now = await conn.fetchval("SELECT now()")
    updated_at = now - timedelta(hours=1)
    await repo.record(board.id, "42", "https://example.com/new", "location", updated_at)
    assert await repo.get(board.id, "42") == Rejection(
        board.id, "42", "https://example.com/new", "location", updated_at, now
    )
    assert await conn.fetchval("SELECT count(*) FROM ingest_rejections") == 1
