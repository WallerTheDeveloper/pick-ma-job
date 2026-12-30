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
