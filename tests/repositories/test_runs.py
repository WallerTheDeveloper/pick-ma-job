"""`RunsRepo` against a real database."""

import asyncpg

from repositories.runs import PipelineRun, RunsRepo


async def test_run_that_succeeds(conn: asyncpg.Connection) -> None:
    repo = RunsRepo(conn)
    now = await conn.fetchval("SELECT now()")
    run = await repo.create("manual")
    assert run == PipelineRun(run.id, "manual", "queued", None, None, {}, None)
    assert await repo.get(run.id) == run
    assert await repo.start(run.id) == now
    assert await repo.get(run.id) == PipelineRun(run.id, "manual", "running", now, None, {}, None)
    await repo.finish(run.id, "done", {"stored": 3})
    assert await repo.get(run.id) == PipelineRun(
        run.id, "manual", "done", now, now, {"stored": 3}, None
    )


async def test_run_that_fails_leaves_others_alone(conn: asyncpg.Connection) -> None:
    repo = RunsRepo(conn)
    other = await repo.create("manual")
    run = await repo.create("cleanup")
    await repo.start(run.id)
    await repo.finish(run.id, "failed", {}, "boom")
    failed = await repo.get(run.id)
    assert failed is not None
    assert (failed.kind, failed.status, failed.error) == ("cleanup", "failed", "boom")
    assert await repo.get(other.id) == other


async def test_get_missing(conn: asyncpg.Connection) -> None:
    assert await RunsRepo(conn).get(-1) is None


async def test_only_a_queued_run_starts(conn: asyncpg.Connection) -> None:
    repo = RunsRepo(conn)
    run = await repo.create("manual")
    await repo.start(run.id)
    await repo.finish(run.id, "done", {"stored": 3})
    done = await repo.get(run.id)
    assert await repo.start(run.id) is None
    assert await repo.start(-1) is None
    assert await repo.get(run.id) == done


async def test_fail_abandoned(conn: asyncpg.Connection) -> None:
    repo = RunsRepo(conn)
    abandoned, own, queued = [await repo.create("manual") for _ in range(3)]
    cleanup = await repo.create("cleanup")
    for run in (abandoned, own, cleanup):
        await repo.start(run.id)
    assert await repo.fail_abandoned("manual", own.id, "gone") == 1
    runs = [await repo.get(run.id) for run in (abandoned, own, queued, cleanup)]
    assert [(run.status, run.error) for run in runs if run] == [
        ("failed", "gone"),
        ("running", None),
        ("queued", None),
        ("running", None),
    ]


async def test_the_lock_is_free_again_once_its_connection_returns(
    migrated_database_url: str,
) -> None:
    async with (
        asyncpg.create_pool(migrated_database_url, min_size=2, max_size=2) as pool,
        pool.acquire() as second,
    ):
        async with pool.acquire() as first:
            assert await RunsRepo(first).try_lock_manual()
            assert not await RunsRepo(second).try_lock_manual()
        assert await RunsRepo(second).try_lock_manual()


async def test_cleanups_have_a_lock_of_their_own(migrated_database_url: str) -> None:
    async with (
        asyncpg.create_pool(migrated_database_url, min_size=2, max_size=2) as pool,
        pool.acquire() as second,
    ):
        async with pool.acquire() as first:
            assert await RunsRepo(first).try_lock_cleanup()
            assert not await RunsRepo(second).try_lock_cleanup()
            assert await RunsRepo(second).try_lock_manual()
            assert await RunsRepo(first).manual_lock_held()
        assert await RunsRepo(second).try_lock_cleanup()


async def test_fail_unfinished(conn: asyncpg.Connection) -> None:
    repo = RunsRepo(conn)
    queued, running, done, other = [await repo.create("manual") for _ in range(4)]
    await repo.start(running.id)
    await repo.start(done.id)
    await repo.finish(done.id, "done", {"stored": 3})
    finished = await repo.get(done.id)
    assert [await repo.fail_unfinished(run.id, "gone") for run in (queued, running, done)] == [
        True,
        True,
        False,
    ]
    for run in (queued, running):
        failed = await repo.get(run.id)
        assert failed and failed.finished_at
        assert (failed.status, failed.error) == ("failed", "gone")
    assert await repo.get(done.id) == finished
    assert await repo.get(other.id) == other


async def test_latest_unfinished_and_recent(conn: asyncpg.Connection) -> None:
    repo = RunsRepo(conn)
    assert await repo.latest_unfinished("manual") is None
    first, second, third = [await repo.create("manual") for _ in range(3)]
    cleanup = await repo.create("cleanup")
    await repo.finish(third.id, "done", {})
    assert await repo.latest_unfinished("manual") == second
    await repo.start(second.id)
    assert await repo.latest_unfinished("manual") == await repo.get(second.id)
    await repo.finish(second.id, "failed", {})
    assert await repo.latest_unfinished("manual") == first
    assert [run.id for run in await repo.list_recent(3)] == [cleanup.id, third.id, second.id]


async def test_manual_lock_held(empty_database_url: str) -> None:
    async with (
        asyncpg.create_pool(empty_database_url, min_size=2, max_size=2) as pool,
        pool.acquire() as watching,
    ):
        repo = RunsRepo(watching)
        assert await repo.manual_lock_held() is False
        async with pool.acquire() as other:
            await other.execute("SELECT pg_advisory_lock(hashtext('something else'))")
            # The same number, but as two halves: PostgreSQL counts it as another lock
            await other.execute("SELECT pg_advisory_lock(-1, hashtext('pipeline_manual'))")
            assert await repo.manual_lock_held() is False
            assert await RunsRepo(other).try_lock_manual()  # asking took nothing
            assert await repo.manual_lock_held() is True
        assert await repo.manual_lock_held() is False
