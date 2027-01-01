"""`CleanupService` against a real database, with fake board APIs."""

import asyncio
from datetime import timedelta
from typing import Any

import asyncpg
import httpx
import pytest

from core.models import FetchResult
from repositories.boards import Board
from repositories.runs import PipelineRun, RunsRepo
from services import cleanup as cleanup_module
from services.pipeline import RunRefused
from sources.http import SourceClient
from sources.robots import RobotsClient
from tests.cleanup.conftest import Cleanup
from tests.pipeline.conftest import OUTAGES, Pipeline, ashby_job, greenhouse_job


async def last_cleanup(pipeline: Pipeline) -> PipelineRun:
    run_id = await pipeline.pool.fetchval(
        "SELECT max(id) FROM pipeline_runs WHERE kind = 'cleanup'"
    )
    return await pipeline.stored_run(run_id)


async def make_old(pipeline: Pipeline, title: str) -> None:
    await pipeline.pool.execute(
        "UPDATE jobs SET first_seen_at = now() - interval '61 days' WHERE title = $1", title
    )


async def test_removes_dead_and_stale_jobs_and_changes_nothing_else(
    pipeline: Pipeline, cleanup: Cleanup
) -> None:
    await pipeline.add_board("acme", [ashby_job(number) for number in (1, 2, 3)])
    await pipeline.add_board("beta", [greenhouse_job(4), greenhouse_job(5)], ats="greenhouse")
    await pipeline.run()
    await make_old(pipeline, "Engineer 2")
    kept = [job for job in await pipeline.jobs() if job["title"] in ("Engineer 3", "Engineer 4")]

    pipeline.apis.boards |= {
        "acme": [ashby_job(2), ashby_job(3, title="Changed"), ashby_job(6)],
        "beta": [greenhouse_job(4), greenhouse_job(7)],
    }
    counts = await cleanup()
    assert (counts.dead, counts.stale) == (2, 1)
    assert await pipeline.jobs() == kept

    run = await last_cleanup(pipeline)
    assert (run.status, run.error, run.counts) == ("done", None, counts.to_dict())
    assert run.counts == {
        "boards_ok": 2,
        "boards_failed": 0,
        "removed": {"dead": 2, "stale": 1},
        "seconds": round(counts.seconds, 2),
    }
    assert counts.seconds > 0


async def test_removes_unlisted_jobs(pipeline: Pipeline, cleanup: Cleanup) -> None:
    await pipeline.add_board("acme", [ashby_job(1), ashby_job(2), ashby_job(3)])
    await pipeline.run()
    pipeline.apis.boards["acme"] = [
        ashby_job(1, isListed=False),
        ashby_job(2, isListed=True),
        ashby_job(3),
    ]
    counts = await cleanup()
    assert (counts.boards_ok, counts.dead, counts.stale) == (1, 1, 0)
    assert await pipeline.titles() == ["Engineer 2", "Engineer 3"]
    assert (await last_cleanup(pipeline)).counts["removed"] == {"dead": 1, "stale": 0}


@pytest.mark.parametrize("failure", [500, 404, httpx.ConnectError("no route"), [{"id": "x"}]])
async def test_failed_board_keeps_its_jobs(
    pipeline: Pipeline, cleanup: Cleanup, failure: int | Exception | list
) -> None:
    await pipeline.add_board("acme", [ashby_job(1)])
    await pipeline.add_board("beta", [ashby_job(2)])
    await pipeline.run()
    pipeline.apis.boards |= {"acme": failure, "beta": []}
    counts = await cleanup()
    assert (counts.boards_ok, counts.boards_failed, counts.dead) == (1, 1, 1)
    assert await pipeline.titles() == ["Engineer 1"]


async def test_updates_the_board_health(pipeline: Pipeline, cleanup: Cleanup) -> None:
    await pipeline.add_board("acme", 404)
    await cleanup()
    await cleanup()
    board = await pipeline.board("acme")
    assert (board.consecutive_failures, board.status) == (2, "active")
    assert (board.last_http_status, board.last_success_at) == (404, None)

    pipeline.apis.boards["acme"] = []
    await cleanup()
    board = await pipeline.board("acme")
    assert (board.consecutive_failures, board.last_http_status) == (0, 200)
    assert board.last_fetch_at == board.last_success_at is not None

    pipeline.apis.boards["acme"] = 404
    for _ in range(3):
        await cleanup()
    assert (await pipeline.board("acme")).status == "unverified"
    pipeline.apis.fetched.clear()
    await cleanup()
    assert pipeline.apis.fetched == []


@pytest.mark.parametrize(("robots", "answer", "http_status"), OUTAGES)
async def test_outage_does_not_count_against_the_board(
    pipeline: Pipeline,
    cleanup: Cleanup,
    robots: httpx.Response,
    answer: Any,
    http_status: int | None,
) -> None:
    await pipeline.add_board("acme", 404)
    await cleanup()
    before = await pipeline.board("acme")
    assert before.consecutive_failures == 1
    pipeline.apis.boards["acme"] = answer
    pipeline.apis.robots = robots
    for _ in range(3):
        counts = await cleanup()
        assert (counts.boards_ok, counts.boards_failed) == (0, 1)
    board = await pipeline.board("acme")
    assert (board.consecutive_failures, board.status) == (1, "active")
    assert board.last_http_status == http_status
    assert board.last_fetch_at > before.last_fetch_at


@pytest.mark.parametrize("answer", [404, [{"id": "x"}]], ids=["404", "unreadable"])
async def test_third_other_failure_in_a_row_unverifies(
    pipeline: Pipeline, cleanup: Cleanup, answer: Any
) -> None:
    await pipeline.add_board("acme", answer)
    for failures, status in ((1, "active"), (2, "active"), (3, "unverified")):
        assert (await cleanup()).boards_failed == 1
        board = await pipeline.board("acme")
        assert (board.consecutive_failures, board.status) == (failures, status)


async def test_unverified_board_is_retried_after_a_week(
    pipeline: Pipeline, cleanup: Cleanup
) -> None:
    for slug, fetched_ago in (
        ("due", timedelta(days=7)),
        ("recent", timedelta(days=7) - timedelta(minutes=5)),
    ):
        await pipeline.add_board(slug, [])
        await pipeline.unverify(slug, fetched_ago)
    recent = await pipeline.board("recent")
    await cleanup()
    assert pipeline.apis.fetched == ["due"]
    board = await pipeline.board("due")
    assert (board.status, board.consecutive_failures) == ("active", 0)
    assert await pipeline.board("recent") == recent


@pytest.mark.parametrize("answer", [404, 500])
async def test_retried_board_that_fails_stays_unverified(
    pipeline: Pipeline, cleanup: Cleanup, answer: int
) -> None:
    await pipeline.add_board("acme", answer)
    await pipeline.unverify("acme", timedelta(days=8))
    assert (await cleanup()).boards_failed == 1
    assert (await pipeline.board("acme")).status == "unverified"
    await cleanup()
    assert pipeline.apis.fetched.count("acme") == (4 if answer == 500 else 1)  # with its retries


async def test_greenhouse_is_fetched_without_descriptions(
    pipeline: Pipeline, cleanup: Cleanup, monkeypatch: pytest.MonkeyPatch
) -> None:
    await pipeline.add_board("acme", [], ats="greenhouse")
    urls: list[str] = []
    get = SourceClient.get

    async def note(client: SourceClient, url: str) -> httpx.Response:
        urls.append(url)
        return await get(client, url)

    monkeypatch.setattr(SourceClient, "get", note)
    await cleanup()
    assert urls == [
        "https://boards-api.greenhouse.io/robots.txt",
        "https://boards-api.greenhouse.io/v1/boards/acme/jobs",
    ]


async def test_works_while_a_manual_run_holds_its_lock(
    pipeline: Pipeline, cleanup: Cleanup, database_url: str
) -> None:
    await pipeline.add_board("acme", [ashby_job(1), ashby_job(2)])
    await pipeline.run()
    pipeline.apis.boards["acme"] = [ashby_job(1)]
    manual = await pipeline.runs.create("manual")
    await pipeline.runs.start(manual.id)
    other = await asyncpg.connect(database_url)
    try:
        assert await RunsRepo(other).try_lock_manual()
        counts = await asyncio.wait_for(cleanup(), timeout=10)
    finally:
        await other.close()
    assert counts.dead == 1
    assert (await last_cleanup(pipeline)).status == "done"
    assert (await pipeline.stored_run(manual.id)).status == "running"


async def test_stale_jobs_locked_by_a_manual_run(
    pipeline: Pipeline, cleanup: Cleanup, database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The manual run can lock a second job meanwhile: the cleanup doesn't sit on it."""
    monkeypatch.setattr(cleanup_module, "STALE_RETRY_SECONDS", 0.05)
    await pipeline.add_board("acme", [ashby_job(1), ashby_job(2)])
    await pipeline.run()
    await make_old(pipeline, "Engineer 1")
    await make_old(pipeline, "Engineer 2")
    lock = "SELECT FROM jobs WHERE title = $1 FOR UPDATE"
    manual = await asyncpg.connect(database_url)
    try:
        async with manual.transaction():
            await manual.execute(lock, "Engineer 2")
            running = asyncio.create_task(cleanup())
            await asyncio.sleep(0.4)
            assert not running.done()
            await manual.execute(lock, "Engineer 1")
        counts = await asyncio.wait_for(running, timeout=10)
    finally:
        await manual.close()
    assert counts.stale == 2
    assert await pipeline.titles() == []


async def test_job_that_a_manual_run_adds_meanwhile_is_kept(
    pipeline: Pipeline, cleanup: Cleanup, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The cleanup's own fetch came too early to list it."""
    await pipeline.add_board("acme", [])
    fetch = cleanup_module._fetch

    async def fetch_before_a_manual_run(client: RobotsClient, board: Board) -> FetchResult:
        result = await fetch(client, board)
        pipeline.apis.boards["acme"] = [ashby_job(1)]
        await pipeline.run()
        assert (await last_cleanup(pipeline)).status == "running"
        return result

    monkeypatch.setattr(cleanup_module, "_fetch", fetch_before_a_manual_run)
    counts = await cleanup()
    assert (counts.boards_ok, counts.dead) == (1, 0)
    assert await pipeline.titles() == ["Engineer 1"]


async def test_earlier_cleanup_that_was_killed_is_marked_as_failed(
    pipeline: Pipeline, cleanup: Cleanup
) -> None:
    killed = await pipeline.runs.create("cleanup")
    manual = await pipeline.runs.create("manual")
    for run in (killed, manual):
        await pipeline.runs.start(run.id)
    await cleanup()
    stored = await pipeline.stored_run(killed.id)
    assert (stored.status, stored.error) == ("failed", "the run stopped without finishing")
    assert stored.finished_at is not None
    assert (await pipeline.stored_run(manual.id)).status == "running"
    assert (await last_cleanup(pipeline)).status == "done"


async def test_second_cleanup_is_refused_and_does_nothing(
    pipeline: Pipeline, cleanup: Cleanup, monkeypatch: pytest.MonkeyPatch
) -> None:
    await pipeline.add_board("acme", [ashby_job(1), ashby_job(2)])
    await pipeline.add_board("beta", [])
    await pipeline.run()
    await make_old(pipeline, "Engineer 1")
    pipeline.apis.boards |= {"acme": [ashby_job(1)], "beta": 404}
    fetching, go_on = asyncio.Event(), asyncio.Event()
    fetch = cleanup_module._fetch

    async def wait_and_fetch(client: RobotsClient, board: Board) -> FetchResult:
        fetching.set()
        await go_on.wait()
        return await fetch(client, board)

    monkeypatch.setattr(cleanup_module, "_fetch", wait_and_fetch)
    first = asyncio.create_task(cleanup())
    try:
        await asyncio.wait_for(fetching.wait(), timeout=10)
        running = await last_cleanup(pipeline)
        pipeline.apis.fetched.clear()
        with pytest.raises(RunRefused, match="a cleanup is already in progress"):
            await asyncio.wait_for(cleanup(), timeout=10)
        assert pipeline.apis.fetched == []
        assert await pipeline.titles() == ["Engineer 1", "Engineer 2"]
        assert (await pipeline.board("beta")).consecutive_failures == 0
        refused = await last_cleanup(pipeline)
        assert refused.id != running.id
        assert (refused.status, refused.error) == ("failed", "a cleanup is already in progress")
        assert (await pipeline.stored_run(running.id)).status == "running"
    finally:
        go_on.set()
        counts = await asyncio.wait_for(first, timeout=10)
    assert (counts.dead, counts.stale, counts.boards_failed) == (1, 1, 1)
    assert (await pipeline.board("beta")).consecutive_failures == 1
    assert (await pipeline.stored_run(running.id)).status == "done"


async def test_crash_fails_the_run(
    pipeline: Pipeline, cleanup: Cleanup, monkeypatch: pytest.MonkeyPatch
) -> None:
    await pipeline.add_board("acme", [])

    async def crash(client: RobotsClient, board: Board) -> FetchResult:
        raise asyncio.CancelledError

    monkeypatch.setattr(cleanup_module, "_fetch", crash)
    with pytest.raises(asyncio.CancelledError):
        await cleanup()
    run = await last_cleanup(pipeline)
    assert (run.status, run.error) == ("failed", "CancelledError: ")
    assert run.finished_at is not None
