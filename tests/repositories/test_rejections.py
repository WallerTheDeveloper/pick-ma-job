"""`RejectionsRepo` against a real database."""

from datetime import timedelta

import asyncpg

from repositories.boards import Board, BoardsRepo
from repositories.rejections import Rejection, RejectionsRepo


async def test_record_and_get(conn: asyncpg.Connection, board: Board) -> None:
    repo = RejectionsRepo(conn)
    await repo.record(board.id, "42", "https://example.com/42", "language", None, "hash-1", 1)
    now = await conn.fetchval("SELECT now()")
    assert await repo.get(board.id, "42") == Rejection(
        board.id, "42", "https://example.com/42", "language", None, "hash-1", 1, now
    )


async def test_get_missing(conn: asyncpg.Connection, board: Board) -> None:
    assert await RejectionsRepo(conn).get(board.id, "missing") is None


async def test_record_twice_keeps_the_newest(conn: asyncpg.Connection, board: Board) -> None:
    repo = RejectionsRepo(conn)
    await repo.record(board.id, "42", "https://example.com/42", "language", None, "hash-1", 1)
    # now() is fixed in a transaction, so backdate the row to see its time move.
    await conn.execute("UPDATE ingest_rejections SET rejected_at = now() - interval '1 day'")
    now = await conn.fetchval("SELECT now()")
    updated_at = now - timedelta(hours=1)
    await repo.record(
        board.id, "42", "https://example.com/new", "location", updated_at, "hash-2", 2
    )
    assert await repo.get(board.id, "42") == Rejection(
        board.id, "42", "https://example.com/new", "location", updated_at, "hash-2", 2, now
    )
    assert await conn.fetchval("SELECT count(*) FROM ingest_rejections") == 1


async def test_of_board_and_delete_touch_one_board(conn: asyncpg.Connection, board: Board) -> None:
    repo = RejectionsRepo(conn)
    other = await BoardsRepo(conn).add("ashby", "other", None, "active")
    assert other is not None
    for board_id, external_id in ((board.id, "1"), (board.id, "2"), (other.id, "1")):
        await repo.record(board_id, external_id, "https://example.com", "stale", None, "hash", 1)
    assert await repo.of_board(board.id) == {
        "1": await repo.get(board.id, "1"),
        "2": await repo.get(board.id, "2"),
    }
    await repo.delete(board.id, ["1", "missing"])
    assert set(await repo.of_board(board.id)) == {"2"}
    assert set(await repo.of_board(other.id)) == {"1"}
