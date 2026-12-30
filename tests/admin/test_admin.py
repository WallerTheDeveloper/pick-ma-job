"""The admin API against a real database."""

import asyncio
import subprocess
import sys
from datetime import datetime
from typing import Any
from unittest.mock import AsyncMock

import asyncpg
import httpx
import pytest

from main import create_app
from repositories.boards import Board, BoardsRepo
from repositories.runs import RunsRepo
from services.admin import AdminService
from tests.admin.conftest import BASE_URL, CAP, FakeSpawn, eventually
from tests.pipeline.conftest import GEONAMES_DIR
from tests.search.test_search import AddJob

SAME_ORIGIN = {"Origin": BASE_URL}


async def get_stats(client: httpx.AsyncClient) -> dict[str, Any]:
    response = await client.get("/api/admin/stats")
    assert response.status_code == 200
    return response.json()


async def press(
    client: httpx.AsyncClient, headers: dict[str, str] = SAME_ORIGIN
) -> httpx.Response:
    return await client.post("/api/admin/run", headers=headers)


async def test_counts_equal_direct_ones(
    client: httpx.AsyncClient, pool: asyncpg.Pool, board: Board, add_job: AddJob
) -> None:
    boards = BoardsRepo(pool)
    ashby = await boards.add("ashby", "acme", "Acme", "unverified")
    await boards.add("ashby", "other", None, "unverified")
    assert ashby
    await add_job(language="de", work_mode="remote")
    await add_job(language="de")
    await add_job(language="en", board_id=ashby.id)

    stats = await get_stats(client)
    assert stats["corpus"] == {
        "total": 3,
        "cap": CAP,
        "by_language": {"de": 2, "en": 1},
        "by_work_mode": {"onsite": 2, "hybrid": 0, "remote": 1},
        "by_ats": {"greenhouse": 2, "ashby": 1},
    }
    assert stats["boards"] == {"active": 1, "unverified": 2, "rejected": 0}

    async def count(condition: str) -> int:
        return await pool.fetchval(
            f"SELECT count(*) FROM jobs JOIN boards ON boards.id = board_id WHERE {condition}"
        )

    corpus = stats["corpus"]
    assert corpus["total"] == await count("true")
    for column, name in (("language", "by_language"), ("work_mode", "by_work_mode")):
        for value, jobs in corpus[name].items():
            assert jobs == await count(f"{column} = '{value}'")
    for ats, jobs in corpus["by_ats"].items():
        assert jobs == await count(f"ats = '{ats}'")


async def test_empty_database(client: httpx.AsyncClient) -> None:
    assert await get_stats(client) == {
        "corpus": {
            "total": 0,
            "cap": CAP,
            "by_language": {},
            "by_work_mode": {"onsite": 0, "hybrid": 0, "remote": 0},
            "by_ats": {"greenhouse": 0, "ashby": 0},
        },
        "boards": {"active": 0, "unverified": 0, "rejected": 0},
        "current_run": None,
        "runs": [],
    }


async def test_lists_are_limited_and_ordered(
    client: httpx.AsyncClient, runs: RunsRepo, add_job: AddJob
) -> None:
    codes = [f"l{letter}" for letter in "abcdefghijklmnopq"]
    for code in reversed(codes):
        await add_job(language=code)
    await add_job(language="lq")
    created = [await runs.create("cleanup" if n % 2 else "manual") for n in range(12)]

    stats = await get_stats(client)
    assert list(stats["corpus"]["by_language"].items()) == [
        ("lq", 2),
        *((code, 1) for code in codes[:14]),
    ]
    assert [run["id"] for run in stats["runs"]] == [run.id for run in reversed(created[2:])]
    assert {run["kind"] for run in stats["runs"]} == {"manual", "cleanup"}


async def test_run_durations(
    client: httpx.AsyncClient, pool: asyncpg.Pool, runs: RunsRepo
) -> None:
    done, running, _ = [await runs.create("cleanup") for _ in range(3)]
    for run in (done, running):
        await runs.start(run.id)
    await runs.finish(done.id, "done", {"boards_ok": 2, "removed": {"dead": 1}, "seconds": 90.5})
    await pool.execute(
        "UPDATE pipeline_runs SET started_at = finished_at - interval '90.5 s' WHERE id = $1",
        done.id,
    )
    await pool.execute(
        "UPDATE pipeline_runs SET started_at = now() - interval '1 hour' WHERE id = $1", running.id
    )
    queued, unfinished, finished = (await get_stats(client))["runs"]
    assert (queued["status"], queued["started_at"], queued["duration_seconds"]) == (
        "queued",
        None,
        None,
    )
    assert unfinished["duration_seconds"] == pytest.approx(3600, abs=30)
    assert finished["duration_seconds"] == 90.5
    assert finished["counts"] == {"boards_ok": 2, "removed": {"dead": 1}, "seconds": 90.5}
    assert datetime.fromisoformat(finished["finished_at"]).tzinfo is not None


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": BASE_URL},
        {"Origin": "https://pickmajob.cc:443"},
        {"Referer": f"{BASE_URL}/admin?x=1"},
    ],
)
async def test_start(
    client: httpx.AsyncClient, spawn: FakeSpawn, headers: dict[str, str]
) -> None:
    response = await press(client, headers)
    assert response.status_code == 202
    run = response.json()
    assert (run["kind"], run["status"], run["duration_seconds"]) == ("manual", "queued", None)
    assert spawn.run_ids == [run["id"]]
    stats = await get_stats(client)
    assert stats["current_run"] == run
    assert stats["runs"] == [run]


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Origin": ""},
        {"Origin": "null"},
        {"Origin": "https://evil.example"},
        {"Origin": "https://pickmajob.cc.evil.example"},
        {"Origin": "https://pickmajob.cc@evil.example"},
        {"Origin": "https://evil@pickmajob.cc"},
        {"Origin": "http://pickmajob.cc"},
        {"Origin": "http://pickmajob.cc:443"},
        {"Origin": "https://pickmajob.cc:8443"},
        {"Origin": "https://pickmajob.cc:0"},
        {"Origin": "https://pickmajob.cc:port"},
        {"Origin": "https://[pickmajob.cc"},
        {"Origin": "pickmajob.cc"},
        {"Origin": "https://evil.example", "Referer": f"{BASE_URL}/admin"},
        {"Origin": "null", "Referer": f"{BASE_URL}/admin"},
        {"Referer": f"https://evil.example/?{BASE_URL}"},
        {"Referer": ""},
    ],
)
async def test_foreign_requests_are_refused(
    client: httpx.AsyncClient, spawn: FakeSpawn, runs: RunsRepo, headers: dict[str, str]
) -> None:
    assert (await press(client, headers)).status_code == 403
    assert spawn.run_ids == []
    assert await runs.list_recent(1) == []


async def test_invalid_base_url_matches_nothing(client: httpx.AsyncClient) -> None:
    state = client._transport.app.state  # type: ignore[attr-defined]
    state.settings = state.settings.model_copy(update={"public_base_url": "pickmajob.cc"})
    assert (await press(client, {"Origin": "pickmajob.cc"})).status_code == 403


async def test_only_one_run_at_a_time(
    client: httpx.AsyncClient, spawn: FakeSpawn, runs: RunsRepo
) -> None:
    responses = await asyncio.gather(*(press(client) for _ in range(4)))
    assert sorted(response.status_code for response in responses) == [202, 409, 409, 409]
    assert (await press(client)).status_code == 409
    assert len(spawn.run_ids) == len(await runs.list_recent(10)) == 1


async def test_run_started_elsewhere_is_active(
    client: httpx.AsyncClient, pool: asyncpg.Pool, runs: RunsRepo, spawn: FakeSpawn
) -> None:
    await runs.create("manual")  # abandoned
    run = await runs.create("manual")
    await runs.start(run.id)
    await runs.create("cleanup")
    async with pool.acquire() as connection:
        assert await RunsRepo(connection).try_lock_manual()
        current = (await get_stats(client))["current_run"]
        assert (current["id"], current["status"]) == (run.id, "running")
        assert (await press(client)).status_code == 409
        assert spawn.run_ids == []
    assert (await press(client)).status_code == 202


@pytest.mark.parametrize("started", [True, False])
async def test_abandoned_run_blocks_nothing(
    client: httpx.AsyncClient, runs: RunsRepo, spawn: FakeSpawn, started: bool
) -> None:
    abandoned = await runs.create("manual")
    if started:
        await runs.start(abandoned.id)
    assert (await get_stats(client))["current_run"] is None
    response = await press(client)
    assert response.status_code == 202
    assert spawn.run_ids == [response.json()["id"]] != [abandoned.id]


@pytest.mark.parametrize("exit_code", [1, -9])
@pytest.mark.parametrize("started", [True, False])
async def test_process_that_dies_fails_its_run(
    client: httpx.AsyncClient, runs: RunsRepo, spawn: FakeSpawn, exit_code: int, started: bool
) -> None:
    run_id = (await press(client)).json()["id"]
    if started:
        await runs.start(run_id)
    spawn.processes[0].exit_code = exit_code

    async def is_over() -> bool:
        stats = await get_stats(client)
        # Never a time without a current run and without its outcome: the page stops asking then.
        assert stats["current_run"] or stats["runs"][0]["status"] == "failed"
        return stats["current_run"] is None

    await eventually(is_over)
    [run] = (await get_stats(client))["runs"]
    assert run["error"] == f"the process ended with exit code {exit_code}"
    assert run["finished_at"] is not None
    assert (await press(client)).status_code == 202


async def test_finished_run_keeps_its_outcome(
    client: httpx.AsyncClient, admin: AdminService, runs: RunsRepo, spawn: FakeSpawn
) -> None:
    run_id = (await press(client)).json()["id"]
    await runs.start(run_id)
    await runs.finish(run_id, "failed", {"fetched": 3}, "RuntimeError: no memory left")
    before = await runs.get(run_id)
    spawn.processes[0].exit_code = 1
    assert admin._watcher
    await admin._watcher
    assert await runs.get(run_id) == before


async def test_press_waits_for_the_process_of_a_finished_run(
    client: httpx.AsyncClient, admin: AdminService, runs: RunsRepo, spawn: FakeSpawn
) -> None:
    admin._exit_timeout = 30
    await runs.create("manual")  # abandoned, and never the current run
    run_id = (await press(client)).json()["id"]
    await runs.start(run_id)
    assert (await get_stats(client))["current_run"]["id"] == run_id
    await runs.finish(run_id, "done", {})
    assert (await get_stats(client))["current_run"] is None

    second = asyncio.create_task(press(client))
    await asyncio.sleep(0.2)
    assert not second.done()
    assert spawn.run_ids == [run_id]
    spawn.processes[0].exit_code = 0
    response = await second
    assert response.status_code == 202
    assert spawn.run_ids == [run_id, response.json()["id"]]


async def test_press_is_refused_if_the_process_of_a_finished_run_stays(
    client: httpx.AsyncClient, admin: AdminService, runs: RunsRepo, spawn: FakeSpawn
) -> None:
    run_id = (await press(client)).json()["id"]
    await runs.finish(run_id, "done", {})
    assert (await press(client)).status_code == 409
    assert spawn.run_ids == [run_id]
    assert admin._watcher and not admin._watcher.done()


async def test_database_error_while_watching_blocks_nothing(
    client: httpx.AsyncClient,
    admin: AdminService,
    spawn: FakeSpawn,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await press(client)
    monkeypatch.setattr(RunsRepo, "fail_unfinished", AsyncMock(side_effect=OSError("gone")))
    spawn.processes[0].exit_code = 1
    assert admin._watcher
    await admin._watcher
    assert (await get_stats(client))["current_run"] is None
    assert (await press(client)).status_code == 202


async def test_process_that_cannot_be_started(client: httpx.AsyncClient, spawn: FakeSpawn) -> None:
    spawn.error = OSError(12, "Cannot allocate memory")
    assert (await press(client)).status_code == 500
    stats = await get_stats(client)
    assert stats["current_run"] is None
    assert (stats["runs"][0]["status"], stats["runs"][0]["error"]) == (
        "failed",
        "OSError: [Errno 12] Cannot allocate memory",
    )
    spawn.error = None
    assert (await press(client)).status_code == 202


async def test_real_process_does_the_run(
    pool: asyncpg.Pool,
    database_url: str,
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("GEONAMES_DIR", str(GEONAMES_DIR))
    service = AdminService(pool, corpus_cap=CAP)
    client._transport.app.state.admin_service = service  # type: ignore[attr-defined]

    async def current_status() -> str | None:
        current = (await get_stats(client))["current_run"]
        return current and current["status"]

    async def is_running() -> bool:
        return await current_status() == "running"

    async def is_over() -> bool:
        return await current_status() is None

    try:
        async with pool.acquire() as connection, connection.transaction():
            # Lets everyone read, but holds the pipeline up when it deletes the dead jobs.
            await connection.execute("LOCK TABLE jobs IN SHARE MODE")
            assert (await press(client)).status_code == 202
            await eventually(is_running)
            assert (await press(client)).status_code == 409
        await eventually(is_over)
    finally:
        await service.close()
    [run] = (await get_stats(client))["runs"]
    assert (run["status"], run["error"], run["counts"]["boards_ok"]) == ("done", None, 0)


async def test_shutdown_leaves_the_process_alone(pool: asyncpg.Pool, runs: RunsRepo) -> None:
    processes: list[subprocess.Popen[bytes]] = []

    def spawn(run_id: int) -> subprocess.Popen[bytes]:
        command = [sys.executable, "-c", "import time; time.sleep(60)"]
        processes.append(subprocess.Popen(command, start_new_session=True))
        return processes[-1]

    service = AdminService(pool, corpus_cap=CAP, spawn=spawn)
    run = await service.start_run()
    try:
        async with asyncio.timeout(5):
            await service.close()
        assert processes[0].poll() is None
        stored = await runs.get(run.id)
        assert stored and stored.status == "queued"
    finally:
        processes[0].kill()
        processes[0].wait()


async def test_lifespan_stops_the_service_before_the_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    order: list[str] = []
    pool = AsyncMock()
    pool.close.side_effect = lambda: order.append("pool")
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/unused")
    monkeypatch.setenv("MODEL_DIR", "missing")
    monkeypatch.setattr(asyncpg, "create_pool", AsyncMock(return_value=pool))

    async def close(service: AdminService) -> None:
        order.append("service")

    monkeypatch.setattr(AdminService, "close", close)
    app = create_app()
    async with app.router.lifespan_context(app):
        assert isinstance(app.state.admin_service, AdminService)
        assert order == []
    assert order == ["service", "pool"]
