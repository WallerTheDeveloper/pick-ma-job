"""Whole runs against a fake index and fake board APIs."""

from itertools import pairwise

import asyncpg
import httpx
import pytest

from repositories.boards import BoardsRepo
from services.seed_boards import BOARD_HOSTS, SeedReport, seed_boards
from sources.commoncrawl import CommonCrawlIndex
from sources.robots import RobotsClient
from tests.seed_boards.conftest import (
    CRAWL_IDS,
    FakeBoardApis,
    FakeIndex,
    MemoryBoardsRepo,
    sample_urls,
)

HOST = "boards.greenhouse.io"
NEWEST, OLDER, UNREAD = CRAWL_IDS


def board_urls(*slugs: str) -> list[str]:
    return [f"https://{HOST}/{slug}/jobs/1" for slug in slugs]


async def test_a_full_run(
    index: CommonCrawlIndex,
    client: RobotsClient,
    repo: MemoryBoardsRepo,
    fake_index: FakeIndex,
    board_apis: FakeBoardApis,
) -> None:
    for host in BOARD_HOSTS:
        fake_index.pages[NEWEST, host] = [
            [url for url in sample_urls() if httpx.URL(url).host == host]
        ]
    fake_index.pages[OLDER, HOST] = [board_urls("acme"), board_urls("older")]
    fake_index.pages[UNREAD, HOST] = [board_urls("unread")]

    report = await seed_boards(index, client, repo, 2)

    assert report == SeedReport(
        slugs_per_host={
            "boards.greenhouse.io": 2,
            "job-boards.greenhouse.io": 2,
            "boards.eu.greenhouse.io": 1,
            "job-boards.eu.greenhouse.io": 1,
            "jobs.ashbyhq.com": 2,
        },
        new=7,
        active=7,
        rejected=0,
        failed=0,
        failed_index_pages=0,
        index_stopped_early=False,
    )
    assert repo.statuses() == {
        ("ashby", "acme"): "active",
        ("ashby", "umbrella corp"): "active",
        ("greenhouse", "abbyy"): "active",
        ("greenhouse", "acme"): "active",
        ("greenhouse", "hooli"): "active",
        ("greenhouse", "initech"): "active",
        ("greenhouse", "older"): "active",
    }
    assert len(board_apis.fetched) == 7
    for request in fake_index.requests:
        assert request.url.host == "index.commoncrawl.org"
        assert request.url.path == "/collinfo.json" or request.url.path.endswith("-index")
    spans = fake_index.spans
    assert all(start - end >= 2 for (_, end), (start, _) in pairwise(spans))


async def test_each_fetch_outcome(
    index: CommonCrawlIndex,
    client: RobotsClient,
    repo: MemoryBoardsRepo,
    fake_index: FakeIndex,
    board_apis: FakeBoardApis,
) -> None:
    fake_index.pages[NEWEST, HOST] = [
        board_urls("broken", "empty", "garbled", "hiring", "missing", "slow")
    ]
    board_apis.boards = {
        "broken": httpx.Response(500),
        "empty": httpx.Response(200, json={"jobs": []}),
        "garbled": httpx.Response(200, json={"jobs": [{}]}),
        "missing": httpx.Response(404),
        "slow": httpx.ReadTimeout("slow"),
    }
    report = await seed_boards(index, client, repo, 1)
    assert (report.new, report.active, report.rejected, report.failed) == (6, 1, 2, 3)
    assert repo.statuses() == {
        ("greenhouse", "empty"): "rejected",
        ("greenhouse", "hiring"): "active",
        ("greenhouse", "missing"): "rejected",
    }

    board_apis.boards = {}
    board_apis.fetched.clear()
    report = await seed_boards(index, client, repo, 1)
    assert board_apis.fetched == ["broken", "garbled", "slow"]
    assert (report.new, report.active, len(repo.rows)) == (3, 3, 6)


async def test_a_second_run_fetches_nothing(
    index: CommonCrawlIndex,
    client: RobotsClient,
    repo: MemoryBoardsRepo,
    fake_index: FakeIndex,
    board_apis: FakeBoardApis,
) -> None:
    fake_index.pages[NEWEST, HOST] = [board_urls("acme", "empty")]
    board_apis.boards["empty"] = httpx.Response(200, json={"jobs": []})
    await seed_boards(index, client, repo, 1)
    rows = dict(repo.rows)
    board_apis.fetched.clear()

    report = await seed_boards(index, client, repo, 1)
    assert (report.slugs_per_host[HOST], report.new) == (2, 0)
    assert board_apis.fetched == []
    assert repo.rows == rows


async def test_a_stopped_run_is_resumed(
    index: CommonCrawlIndex,
    client: RobotsClient,
    repo: MemoryBoardsRepo,
    fake_index: FakeIndex,
    board_apis: FakeBoardApis,
) -> None:
    fake_index.pages[NEWEST, HOST] = [board_urls("a1", "a2", "a3", "a4")]
    repo.fail_after = 2
    with pytest.raises(RuntimeError, match="stopped"):
        await seed_boards(index, client, repo, 1)
    assert list(repo.rows) == [("greenhouse", "a1"), ("greenhouse", "a2")]
    assert board_apis.fetched == ["a1", "a2", "a3"]  # each stored before the next fetch

    repo.fail_after = None
    board_apis.fetched.clear()
    await seed_boards(index, client, repo, 1)
    assert board_apis.fetched == ["a3", "a4"]
    assert len(repo.rows) == 4


async def test_a_failed_index_page_does_not_stop_the_run(
    index: CommonCrawlIndex,
    client: RobotsClient,
    repo: MemoryBoardsRepo,
    fake_index: FakeIndex,
    board_apis: FakeBoardApis,
    caplog: pytest.LogCaptureFixture,
) -> None:
    fake_index.pages[NEWEST, HOST] = [board_urls("a1"), board_urls("a2"), board_urls("a3")]
    fake_index.pages[OLDER, HOST] = [board_urls("a4")]

    def fault(crawl_id: str, host: str, page: int | None) -> httpx.Response | None:
        page_fails = (crawl_id, page) == (NEWEST, 1)
        count_fails = host == "jobs.ashbyhq.com" and crawl_id == OLDER
        return httpx.Response(503) if page_fails or count_fails else None

    fake_index.fault = fault
    report = await seed_boards(index, client, repo, 2)
    assert (report.failed_index_pages, report.index_stopped_early) == (2, False)
    assert f"index page 1 for {HOST} failed" in caplog.text
    assert "index pages for jobs.ashbyhq.com failed" in caplog.text
    assert [slug for _, slug in repo.rows] == ["a1", "a3", "a4"]


async def test_three_failed_pages_in_a_row_stop_the_index_but_not_the_checks(
    index: CommonCrawlIndex,
    client: RobotsClient,
    repo: MemoryBoardsRepo,
    fake_index: FakeIndex,
    board_apis: FakeBoardApis,
) -> None:
    fake_index.pages[NEWEST, HOST] = [board_urls(f"a{page}") for page in range(8)]
    fake_index.pages[OLDER, HOST] = [board_urls("older")]
    fake_index.pages[NEWEST, "jobs.ashbyhq.com"] = [["https://jobs.ashbyhq.com/unread"]]
    asked: list[tuple[str, str, int | None]] = []

    def fault(crawl_id: str, host: str, page: int | None) -> httpx.Response | None:
        asked.append((crawl_id, host, page))
        return httpx.Response(403) if page in (1, 2, 4, 5, 6) else None

    fake_index.fault = fault
    report = await seed_boards(index, client, repo, 2)
    # Page 3 answers, so the two failures before it don't count towards the three.
    assert asked == [(NEWEST, HOST, page) for page in (None, 0, 1, 2, 3, 4, 5, 6)]
    assert (report.failed_index_pages, report.index_stopped_early) == (5, True)
    assert report.slugs_per_host == {host: 2 if host == HOST else 0 for host in BOARD_HOSTS}
    assert repo.statuses() == {("greenhouse", "a0"): "active", ("greenhouse", "a3"): "active"}


async def test_failed_page_counts_stop_the_index_across_hosts(
    index: CommonCrawlIndex,
    client: RobotsClient,
    repo: MemoryBoardsRepo,
    fake_index: FakeIndex,
) -> None:
    fake_index.fault = lambda *_: httpx.Response(403)
    report = await seed_boards(index, client, repo, 2)
    assert len(fake_index.requests) == 4  # the crawl list and three page counts
    assert (report.failed_index_pages, report.index_stopped_early) == (3, True)
    assert report.new == 0


async def test_resume_and_second_run_on_the_database(
    conn: asyncpg.Connection,
    index: CommonCrawlIndex,
    client: RobotsClient,
    fake_index: FakeIndex,
    board_apis: FakeBoardApis,
) -> None:
    repo = BoardsRepo(conn)
    fake_index.pages[NEWEST, HOST] = [board_urls("a1", "a2", "a3")]
    # Not a fetch failure, so it stops the run.
    board_apis.boards = {"a1": httpx.Response(404), "a2": RuntimeError("stopped")}
    with pytest.raises(RuntimeError, match="stopped"):
        await seed_boards(index, client, repo, 1)

    board_apis.boards = {}
    board_apis.fetched.clear()
    first = await seed_boards(index, client, repo, 1)
    second = await seed_boards(index, client, repo, 1)
    assert (first.new, first.active, second.new) == (2, 2, 0)
    assert board_apis.fetched == ["a2", "a3"]
    rows = await conn.fetch("SELECT ats, slug, company_name, status FROM boards ORDER BY slug")
    assert [tuple(row) for row in rows] == [
        ("greenhouse", "a1", None, "rejected"),
        ("greenhouse", "a2", None, "active"),
        ("greenhouse", "a3", None, "active"),
    ]
