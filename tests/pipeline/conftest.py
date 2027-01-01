"""Fake board APIs, a fake embedder and a migrated database for each test."""

import asyncio
import json
from collections.abc import AsyncIterator, Iterator, Sequence
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any

import asyncpg
import httpx
import numpy as np
import pytest
import respx

from core.checks import JobChecker, build_detector
from core.location import LocationParser
from db.migrate import run
from repositories.boards import Ats, Board, BoardsRepo
from repositories.runs import PipelineRun, RunsRepo
from services.pipeline import Ingestion, PipelineService, RunCounts
from sources.http import SourceClient
from sources.robots import RobotsClient
from tests.repositories.conftest import empty_database_url
from tests.sources.conftest import USER_AGENT, FakeClock, clock

__all__ = ["clock", "empty_database_url"]

GEONAMES_DIR = Path(__file__).parents[1] / "location" / "geonames"
GREENHOUSE_API = "boards-api.greenhouse.io"
ASHBY_API = "api.ashbyhq.com"
ENGLISH = "We are looking for an experienced colleague who enjoys working with our customers."


def ashby_job(number: int, **fields: Any) -> dict[str, Any]:
    """A job that passes every check; it has no date unless one is given."""
    return {
        "jobUrl": ashby_url(number),
        "title": f"Engineer {number}",
        "location": "Berlin, Germany",
        "descriptionPlain": ENGLISH,
    } | fields


def ashby_url(number: int) -> str:
    return f"https://example.test/{number}"


def greenhouse_job(number: int, **fields: Any) -> dict[str, Any]:
    """As `ashby_job`, for the other API."""
    return {
        "id": number,
        "absolute_url": f"https://example.test/{number}",
        "title": f"Engineer {number}",
        "location": {"name": "Berlin, Germany"},
        "content": ENGLISH,
    } | fields


class FakeBoardApis:
    """Both board APIs. A board is a list of jobs, an HTTP status or an exception."""

    def __init__(self) -> None:
        self.boards: dict[str, list[dict[str, Any]] | int | Exception] = {}
        self.robots = httpx.Response(404)  # of both hosts
        self.names: dict[str, str | int] = {}  # Greenhouse's; an int is an HTTP status
        self.fetched: list[str] = []
        self.names_asked: list[str] = []

    def answer(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return self.robots
        parts = request.url.path.strip("/").split("/")  # v1/boards/x[/jobs], posting-api/.../x
        slug = parts[2]
        if request.url.host == GREENHOUSE_API and len(parts) == 3:
            self.names_asked.append(slug)
            name = self.names[slug]
            if isinstance(name, int):
                return httpx.Response(name)
            return httpx.Response(200, json={"name": name})
        self.fetched.append(slug)
        board = self.boards[slug]
        if isinstance(board, Exception):
            raise board
        if isinstance(board, int):
            return httpx.Response(board)
        # As ASCII, because httpx itself can't send the lone surrogates that a source can escape
        return httpx.Response(200, text=json.dumps({"jobs": board}))


class FakeEmbedder:
    """Gives every text the same vector; from text number `fail_at` on, it raises."""

    def __init__(self) -> None:
        self.texts: list[str] = []
        self.fail_at: int | None = None

    async def embed_passages(self, texts: Sequence[str]) -> np.ndarray:
        if self.fail_at is not None and len(self.texts) + len(texts) >= self.fail_at:
            raise RuntimeError("no memory left")
        self.texts += texts
        return np.full((len(texts), 384), 0.05, dtype=np.float32)


class Pipeline:
    """A database, the services around it and short ways to look at the result."""

    def __init__(
        self,
        pool: asyncpg.Pool,
        checker: JobChecker,
        clock: FakeClock,
        apis: FakeBoardApis,
    ) -> None:
        self.pool = pool
        self.apis = apis
        self.boards = BoardsRepo(pool)
        self.runs = RunsRepo(pool)
        self.embedder = FakeEmbedder()
        self.events: list[str] = []
        self.checker = checker
        self.clock = clock

    @asynccontextmanager
    async def _open_ingestion(self) -> AsyncIterator[Ingestion]:
        self.events.append("ingestion opened")
        async with SourceClient(USER_AGENT, 1.0, clock=self.clock, sleep=self.clock.sleep) as http:
            yield Ingestion(RobotsClient(http, USER_AGENT), self.checker)
        self.events.append("ingestion closed")

    def _build_embedder(self) -> Any:
        self.events.append("embedder built")
        return self.embedder

    def service(self, corpus_cap: int = 1000) -> PipelineService:
        return PipelineService(
            self.pool,
            self._open_ingestion,
            self._build_embedder,
            corpus_cap=corpus_cap,
            stale_days=60,
        )

    async def run(self, **settings: int) -> RunCounts:
        """Do a new run; check that it is stored as done and that its counts add up."""
        run = await self.runs.create("manual")
        counts = await self.service(**settings).run(run.id)
        stored = await self.stored_run(run.id)
        assert (stored.status, stored.error) == ("done", None)
        assert stored.counts == counts.to_dict()
        assert_counts_add_up(stored)
        await asyncio.sleep(0.002)  # so that the next run starts at a later time
        return counts

    async def stored_run(self, run_id: int) -> PipelineRun:
        run = await self.runs.get(run_id)
        assert run is not None
        return run

    async def add_board(
        self, slug: str, jobs: list[dict[str, Any]] | int | Exception, ats: Ats = "ashby"
    ) -> Board:
        self.apis.boards[slug] = jobs
        self.apis.names[slug] = slug.title()
        board = await self.boards.add(ats, slug, None, "active")
        assert board is not None
        return board

    async def board(self, slug: str, ats: Ats = "ashby") -> Board:
        board = await self.boards.get(ats, slug)
        assert board is not None
        return board

    async def unverify(self, slug: str, fetched_ago: timedelta) -> None:
        """Make a board unverified after three failures, the last one `fetched_ago`."""
        await self.pool.execute(
            """
            UPDATE boards
            SET status = 'unverified', consecutive_failures = 3, last_http_status = 404,
                last_fetch_at = now() - $2::interval
            WHERE slug = $1
            """,
            slug,
            fetched_ago,
        )

    async def titles(self) -> list[str]:
        rows = await self.pool.fetch("SELECT title FROM jobs ORDER BY title")
        return [row["title"] for row in rows]

    async def jobs(self) -> list[dict[str, Any]]:
        """Every job with all its columns, `last_seen_at` included."""
        rows = await self.pool.fetch(
            "SELECT *, embedding::text AS embedding_text FROM jobs ORDER BY external_id"
        )
        return [dict(row) for row in rows]

    async def rejections(self) -> dict[str, str]:
        """The reason of each rejection by external ID."""
        rows = await self.pool.fetch("SELECT external_id, reason FROM ingest_rejections")
        return {row["external_id"]: row["reason"] for row in rows}


# Ways a fetch can fail that say nothing about the board: the answer to the request for
# robots.txt, the board's own one, and the HTTP status that is stored for it.
OUTAGES = [
    pytest.param(httpx.Response(500), [], None, id="robots-unreadable"),
    pytest.param(httpx.Response(200, text="User-agent: *\nDisallow: /"), [], None,
                 id="robots-disallows"),
    pytest.param(httpx.Response(404), httpx.ConnectError("no route"), None, id="no-route"),
    pytest.param(httpx.Response(404), httpx.ReadTimeout("slow"), None, id="timeout"),
    pytest.param(httpx.Response(404), 429, 429, id="429"),
    pytest.param(httpx.Response(404), 500, 500, id="500"),
    pytest.param(httpx.Response(404), 503, 503, id="503"),
]  # fmt: skip


def assert_counts_add_up(run: PipelineRun) -> None:
    counts = run.counts
    assert counts["fetched"] == (
        counts["added"]
        + counts["updated"]
        + counts["unchanged"]
        + counts["skipped"]
        + sum(counts["rejected"].values())
    )


@pytest.fixture(scope="session")
def checker() -> JobChecker:
    return JobChecker(LocationParser(GEONAMES_DIR), build_detector(), stale_days=60)


@pytest.fixture
def apis() -> Iterator[FakeBoardApis]:
    """Fails the test on a request to any other host."""
    fake = FakeBoardApis()
    with respx.mock(assert_all_called=False) as router:
        router.route(host__in=(GREENHOUSE_API, ASHBY_API)).mock(side_effect=fake.answer)
        yield fake


@pytest.fixture
async def database_url(empty_database_url: str) -> str:
    await run(empty_database_url)
    return empty_database_url


@pytest.fixture
async def pipeline(
    database_url: str, checker: JobChecker, clock: FakeClock, apis: FakeBoardApis
) -> AsyncIterator[Pipeline]:
    # As in production, where a third connection is not to be had either.
    async with asyncpg.create_pool(database_url, min_size=1, max_size=2) as pool:
        yield Pipeline(pool, checker, clock, apis)
