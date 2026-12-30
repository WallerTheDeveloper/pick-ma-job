"""The `seed-boards` command, without a database or real pauses."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
import respx

import cli
from sources import commoncrawl
from tests.seed_boards.conftest import CRAWL_IDS, FakeBoardApis, FakeIndex, MemoryBoardsRepo


@pytest.fixture(autouse=True)
def environment(
    monkeypatch: pytest.MonkeyPatch, repo: MemoryBoardsRepo, caplog: pytest.LogCaptureFixture
) -> None:
    @asynccontextmanager
    async def no_pool(*args: Any, **kwargs: Any) -> AsyncIterator[None]:
        yield None

    monkeypatch.setenv("DATABASE_URL", "postgresql://unused.test/unused")
    monkeypatch.setenv("FETCH_RATE_PER_SEC", "1000")
    monkeypatch.setattr(cli.asyncpg, "create_pool", no_pool)
    monkeypatch.setattr(cli, "BoardsRepo", lambda pool: repo)
    monkeypatch.setattr(commoncrawl, "PAUSE_SECONDS", 0.0)
    caplog.set_level(logging.INFO)


def test_reads_two_crawls_and_logs_the_report(
    fake_index: FakeIndex, board_apis: FakeBoardApis, caplog: pytest.LogCaptureFixture
) -> None:
    host = "jobs.ashbyhq.com"
    for crawl_id, slug in zip(CRAWL_IDS, ["a1", "a2", "a3"], strict=True):
        fake_index.pages[crawl_id, host] = [[f"https://{host}/{slug}"]]
    board_apis.boards["a2"] = httpx.Response(404)
    cli.main(["seed-boards"])
    assert "Slugs found on jobs.ashbyhq.com: 2" in caplog.messages
    assert "Slugs found on boards.greenhouse.io: 0" in caplog.messages
    assert "New slugs: 2 (active: 1, rejected: 1, failed: 0)" in caplog.messages
    assert "Failed index pages: 0" in caplog.messages
    assert not [record for record in caplog.records if record.name == "httpx"]


def test_the_report_says_if_the_index_was_not_read_to_the_end(
    fake_index: FakeIndex, caplog: pytest.LogCaptureFixture
) -> None:
    fake_index.fault = lambda *_: httpx.Response(403)
    cli.main(["seed-boards"])
    assert "Failed index pages: 3" in caplog.messages
    assert "not read to the end" in caplog.messages[-1]


def test_exits_with_1_if_the_crawl_list_cannot_be_read(
    router: respx.MockRouter, caplog: pytest.LogCaptureFixture
) -> None:
    router.get(commoncrawl.CRAWL_LIST_URL).respond(403)
    with pytest.raises(SystemExit) as stopped:
        cli.main(["seed-boards", "--crawls", "1"])
    assert stopped.value.code == 1
    assert caplog.records[-1].levelno == logging.ERROR


@pytest.mark.parametrize("value", ["0", "-1", "two"])
def test_crawls_must_be_a_positive_integer(value: str) -> None:
    with pytest.raises(SystemExit) as stopped:
        cli.main(["seed-boards", "--crawls", value])
    assert stopped.value.code == 2
