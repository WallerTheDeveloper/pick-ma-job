"""`RunsRepo` against a real database."""

import asyncpg

from repositories.runs import PipelineRun, RunsRepo


async def test_run_that_succeeds(conn: asyncpg.Connection) -> None:
    repo = RunsRepo(conn)
    now = await conn.fetchval("SELECT now()")
    run = await repo.create("manual")
    assert run == PipelineRun(run.id, "manual", "queued", None, None, {}, None)
    assert await repo.get(run.id) == run
    await repo.start(run.id)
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
