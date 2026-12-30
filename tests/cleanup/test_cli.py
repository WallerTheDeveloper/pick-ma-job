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
