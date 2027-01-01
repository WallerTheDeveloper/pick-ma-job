"""`BoardsRepo` against a real database."""

from dataclasses import replace
from datetime import timedelta

import asyncpg

from repositories.boards import Board, BoardsRepo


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


async def test_list_due_is_least_recently_fetched_first(conn: asyncpg.Connection) -> None:
    repo = BoardsRepo(conn)
    for slug, status, hours_ago in (
        ("recent", "active", 1),
        ("old", "active", 5),
        ("new", "active", None),
        ("unverified", "unverified", 3),
        ("unverified-recent", "unverified", 2),
        ("unverified-new", "unverified", None),
        ("rejected", "rejected", 9),
    ):
        await repo.add("ashby", slug, None, status)
        if hours_ago is not None:
            await conn.execute(
                "UPDATE boards SET last_fetch_at = now() - $2::interval WHERE slug = $1",
                slug,
                timedelta(hours=hours_ago),
            )
    boards = await repo.list_due(timedelta(hours=3))
    assert [board.slug for board in boards] == ["new", "old", "unverified", "recent"]
    assert boards[0] == await repo.get("ashby", "new")


async def test_record_success(conn: asyncpg.Connection, board: Board) -> None:
    repo = BoardsRepo(conn)
    other = await repo.add("ashby", "other", None, "active")
    now = await conn.fetchval("SELECT now()")
    await repo.record_failure(board.id, 500, 3)
    await repo.record_success(board.id, 200)
    success = replace(board, last_fetch_at=now, last_success_at=now, last_http_status=200)
    assert await repo.get("greenhouse", "acme") == success
    await repo.record_success(board.id, 200, "Acme Labs")
    assert await repo.get("greenhouse", "acme") == replace(success, company_name="Acme Labs")
    assert await repo.get("ashby", "other") == other


async def test_record_failure_unverifies_at_the_limit(
    conn: asyncpg.Connection, board: Board
) -> None:
    repo = BoardsRepo(conn)
    now = await conn.fetchval("SELECT now()")
    failed = replace(board, last_fetch_at=now, last_http_status=500, consecutive_failures=1)
    await repo.record_failure(board.id, 500, 2)
    assert await repo.get("greenhouse", "acme") == failed
    await repo.record_failure(board.id, None, 2)
    assert await repo.get("greenhouse", "acme") == replace(
        failed, last_http_status=None, consecutive_failures=2, status="unverified"
    )


async def test_record_success_activates_only_an_unverified_board(
    conn: asyncpg.Connection,
) -> None:
    repo = BoardsRepo(conn)
    for status, after in (("unverified", "active"), ("rejected", "rejected")):
        board = await repo.add("ashby", status, None, status)
        assert board is not None
        await repo.record_success(board.id, 200)
        stored = await repo.get("ashby", status)
        assert stored is not None
        assert stored.status == after


async def test_record_outage_keeps_the_failures(conn: asyncpg.Connection, board: Board) -> None:
    repo = BoardsRepo(conn)
    now = await conn.fetchval("SELECT now()")
    await repo.record_failure(board.id, 404, 3)
    await repo.record_outage(board.id, 503)
    assert await repo.get("greenhouse", "acme") == replace(
        board, last_fetch_at=now, last_http_status=503, consecutive_failures=1
    )


async def test_count_by_status(conn: asyncpg.Connection) -> None:
    repo = BoardsRepo(conn)
    assert await repo.count_by_status() == {}
    await repo.add("greenhouse", "one", None, "active")
    await repo.add("ashby", "one", None, "active")
    await repo.add("ashby", "two", None, "rejected")
    assert await repo.count_by_status() == {"active": 2, "rejected": 1}
