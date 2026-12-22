"""`BoardsRepo` against a real database."""

import asyncpg

from repositories.boards import BoardsRepo


async def test_add_and_get(conn: asyncpg.Connection) -> None:
    repo = BoardsRepo(conn)
    board = await repo.add("ashby", "acme", "Acme", "active")
    assert board is not None
    assert (board.ats, board.slug, board.company_name) == ("ashby", "acme", "Acme")
    assert (board.status, board.source, board.consecutive_failures) == ("active", "common_crawl", 0)
    assert board.last_fetch_at is board.last_success_at is board.last_http_status is None
    assert await repo.get("ashby", "acme") == board


async def test_get_missing(conn: asyncpg.Connection) -> None:
    assert await BoardsRepo(conn).get("ashby", "missing") is None


async def test_duplicate_is_not_added(conn: asyncpg.Connection) -> None:
    repo = BoardsRepo(conn)
    board = await repo.add("ashby", "acme", "Acme", "active")
    assert await repo.add("ashby", "acme", "Other", "unverified") is None
    assert await repo.get("ashby", "acme") == board
    assert await conn.fetchval("SELECT count(*) FROM boards") == 1


async def test_same_slug_on_another_ats(conn: asyncpg.Connection) -> None:
    repo = BoardsRepo(conn)
    assert await repo.add("ashby", "acme", "Acme", "active") is not None
    assert await repo.add("greenhouse", "acme", "Acme", "active") is not None


async def test_rejected_board_without_company_name(conn: asyncpg.Connection) -> None:
    board = await BoardsRepo(conn).add("ashby", "spam", None, "rejected")
    assert board is not None
    assert board.company_name is None
