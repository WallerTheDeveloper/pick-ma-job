"""The `cleanup` command, on a real database."""

import asyncio
import json
import logging
import re
from typing import Any, NoReturn

import asyncpg
import pytest

import cli
from repositories.boards import BoardsRepo
from repositories.runs import RunsRepo
from tests.pipeline.conftest import FakeBoardApis


async def test_cleans_up_without_loading_a_model(
    database_url: str,
    apis: FakeBoardApis,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def refuse(*args: Any, **kwargs: Any) -> NoReturn:
        raise AssertionError("the cleanup must not load this")

    for name in ("build_detector", "JobChecker", "LocationParser", "Embedder"):
        monkeypatch.setattr(cli, name, refuse)
    niceness: list[int] = []
    monkeypatch.setattr(cli.os, "nice", niceness.append)
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("FETCH_RATE_PER_SEC", "1000")
    caplog.set_level(logging.INFO)
    apis.boards["acme"] = []

    connection = await asyncpg.connect(database_url)
    try:
        await BoardsRepo(connection).add("ashby", "acme", None, "active")
        await asyncio.to_thread(cli.main, ["cleanup"])  # it starts an event loop of its own
        run = await connection.fetchrow(
            "SELECT kind, status, counts::text AS counts FROM pipeline_runs"
        )
    finally:
        await connection.close()
    counts = json.loads(run["counts"])
    assert (run["kind"], run["status"], counts["boards_ok"]) == ("cleanup", "done", 1)
    assert json.loads(caplog.messages[-1].removeprefix("The cleanup is done: ")) == counts
    peak = re.fullmatch(r"Peak memory \(RSS\): (\d+) MiB", caplog.messages[-2])
    assert peak is not None and int(peak[1]) > 0
    assert niceness == [cli.PIPELINE_NICENESS]


async def test_exits_with_1_if_another_cleanup_is_in_progress(
    database_url: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(cli.os, "nice", lambda increment: None)
    monkeypatch.setenv("DATABASE_URL", database_url)
    other = await asyncpg.connect(database_url)
    try:
        assert await RunsRepo(other).try_lock_cleanup()
        with pytest.raises(SystemExit) as stopped:
            await asyncio.to_thread(cli.main, ["cleanup"])
        run = await other.fetchrow("SELECT kind, status, error FROM pipeline_runs")
    finally:
        await other.close()
    assert stopped.value.code == 1
    assert caplog.messages[-1] == "The cleanup was refused: a cleanup is already in progress"
    assert tuple(run) == ("cleanup", "failed", "a cleanup is already in progress")
