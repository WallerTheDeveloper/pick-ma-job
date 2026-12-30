"""The `run-pipeline` command, on a real database and with its real HTTP client and checker."""

import asyncio
import json
import logging
import weakref
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import asyncpg
import pytest
from lingua import Language

import cli
from core.checks import JobChecker, build_detector
from repositories.boards import BoardsRepo
from repositories.runs import PipelineRun, RunsRepo
from sources.http import SourceClient
from tests.pipeline.conftest import GEONAMES_DIR, FakeBoardApis, FakeEmbedder, ashby_job


@pytest.fixture
def nice(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """The changes of the CPU priority, which would outlast the test."""
    changes: list[int] = []
    monkeypatch.setattr(cli.os, "nice", changes.append)
    return changes


class Detector:
    """The real language detector, but it notes when its models are unloaded."""

    def __init__(self) -> None:
        self._detector = build_detector()
        self.unloaded = False

    def detect_language_of(self, text: str) -> Language | None:
        return self._detector.detect_language_of(text)

    def unload_language_models(self) -> None:
        self._detector.unload_language_models()
        self.unloaded = True


@pytest.fixture
def detector(monkeypatch: pytest.MonkeyPatch) -> Detector:
    """The one that the command uses."""
    detector = Detector()
    monkeypatch.setattr(cli, "build_detector", lambda: detector)
    return detector


@pytest.fixture(autouse=True)
def environment(
    monkeypatch: pytest.MonkeyPatch,
    database_url: str,
    nice: list[int],
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("GEONAMES_DIR", str(GEONAMES_DIR))
    monkeypatch.setenv("FETCH_RATE_PER_SEC", "1000")
    caplog.set_level(logging.INFO)


async def in_database[T](url: str, action: Callable[[asyncpg.Connection], Awaitable[T]]) -> T:
    connection = await asyncpg.connect(url)
    try:
        return await action(connection)
    finally:
        await connection.close()


async def run_command(*arguments: str) -> None:
    """Run the command in a thread, because it starts an event loop of its own."""
    await asyncio.to_thread(cli.main, ["run-pipeline", *arguments])


async def the_run(url: str) -> PipelineRun:
    """The only run."""

    async def read(connection: asyncpg.Connection) -> PipelineRun | None:
        return await RunsRepo(connection).get(
            await connection.fetchval("SELECT id FROM pipeline_runs")
        )

    run = await in_database(url, read)
    assert run is not None
    return run


async def test_creates_a_run_and_frees_what_fetching_needed(
    database_url: str,
    apis: FakeBoardApis,
    detector: Detector,
    nice: list[int],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    clients: list[SourceClient] = []
    checkers: list[weakref.ref[JobChecker]] = []
    model_dirs: list[Path] = []

    def client(*args: Any) -> SourceClient:
        clients.append(SourceClient(*args))
        return clients[-1]

    def checker(*args: Any, **kwargs: Any) -> JobChecker:
        built = JobChecker(*args, **kwargs)
        checkers.append(weakref.ref(built))
        return built

    def embedder(model_dir: Path) -> FakeEmbedder:
        assert [client._client.is_closed for client in clients] == [True]
        assert detector.unloaded
        assert [checker() for checker in checkers] == [None]
        model_dirs.append(model_dir)
        return FakeEmbedder()

    monkeypatch.setattr(cli, "SourceClient", client)
    monkeypatch.setattr(cli, "JobChecker", checker)
    monkeypatch.setattr(cli, "Embedder", embedder)
    apis.boards["acme"] = [ashby_job(1)]
    await in_database(
        database_url, lambda conn: BoardsRepo(conn).add("ashby", "acme", None, "active")
    )

    await run_command()
    assert model_dirs == [Path("models/e5-small-int8")]
    run = await the_run(database_url)
    assert (run.status, run.counts["added"], run.counts["embedded"]) == ("done", 1, 1)
    assert json.loads(caplog.messages[-1].removeprefix("The run is done: ")) == run.counts
    assert nice == [cli.PIPELINE_NICENESS]


async def test_does_the_given_run(database_url: str) -> None:
    created = await in_database(database_url, lambda conn: RunsRepo(conn).create("manual"))
    await run_command("--run-id", str(created.id))
    run = await the_run(database_url)
    assert (run.id, run.status) == (created.id, "done")


async def test_exits_with_1_if_the_run_is_refused(caplog: pytest.LogCaptureFixture) -> None:
    with pytest.raises(SystemExit) as stopped:
        await run_command("--run-id", "999")
    assert stopped.value.code == 1
    assert caplog.messages[-1] == "The run was refused: run 999 is not a queued manual run"


async def test_exits_with_1_if_another_run_is_in_progress(database_url: str) -> None:
    other = await asyncpg.connect(database_url)
    try:
        assert await RunsRepo(other).try_lock_manual()
        with pytest.raises(SystemExit) as stopped:
            await run_command()
    finally:
        await other.close()
    assert stopped.value.code == 1
    run = await the_run(database_url)
    assert (run.status, run.error) == ("failed", "a manual run is already in progress")


async def test_a_crash_propagates(
    database_url: str, detector: Detector, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Python then exits with 1."""
    monkeypatch.setenv("GEONAMES_DIR", "missing")
    with pytest.raises(FileNotFoundError):
        await run_command()
    assert detector.unloaded
    run = await the_run(database_url)
    assert run.status == "failed"
    assert run.error is not None and run.error.startswith("FileNotFoundError")
