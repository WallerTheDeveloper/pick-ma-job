"""A fake Common Crawl index, fake board APIs and an in-memory `BoardsRepo`."""

import json
from collections.abc import AsyncIterator, Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
import respx

from repositories.boards import Ats, Board, BoardSource, BoardsRepo, BoardStatus
from sources.commoncrawl import CRAWL_LIST_URL, INDEX_HOST, CommonCrawlIndex
from tests.repositories.conftest import conn, migrated_database_url
from tests.sources.conftest import USER_AGENT, FakeClock, client, clock, http

__all__ = ["client", "clock", "conn", "http", "migrated_database_url"]

CRAWL_IDS = ("CC-MAIN-2026-51", "CC-MAIN-2026-47", "CC-MAIN-2026-43")
GREENHOUSE_API = "boards-api.greenhouse.io"
ASHBY_API = "api.ashbyhq.com"
GREENHOUSE_JOB = {"id": 1, "absolute_url": "https://example.test/1", "title": "Cook"}
ASHBY_JOB = {"jobUrl": "https://example.test/1", "title": "Cook"}

Answer = httpx.Response | Exception


def sample_urls() -> list[str]:
    """URLs of every host, written by hand in the index's format."""
    lines = (Path(__file__).parent / "cdx_urls.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line)["url"] for line in lines]


def index_url(crawl_id: str) -> str:
    return f"https://{INDEX_HOST}/{crawl_id}-index"


class FakeIndex:
    """Common Crawl's index server; `pages` holds the URLs of every crawl, host and page."""

    def __init__(self, clock: FakeClock) -> None:
        self._clock = clock
        self.pages: dict[tuple[str, str], list[list[str]]] = {}
        self.duration = 5.0
        self.requests: list[httpx.Request] = []
        self.spans: list[tuple[float, float]] = []
        # Called with the crawl, host and page (None for a page count); None = answer normally.
        self.fault: Callable[[str, str, int | None], Answer | None] = lambda *_: None

    def answer(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        start = self._clock.now
        self._clock.now += self.duration
        self.spans.append((start, self._clock.now))
        if str(request.url) == CRAWL_LIST_URL:
            return httpx.Response(
                200, json=[{"id": id_, "cdx-api": index_url(id_)} for id_ in CRAWL_IDS]
            )
        params = request.url.params
        assert (params["matchType"], params["output"]) == ("prefix", "json")
        assert params["url"].endswith("/")
        crawl_id = request.url.path.removeprefix("/").removesuffix("-index")
        host = params["url"].removesuffix("/")
        page = int(params["page"]) if "page" in params else None
        fault = self.fault(crawl_id, host, page)
        if isinstance(fault, Exception):
            raise fault
        if fault is not None:
            return fault
        pages = self.pages.get((crawl_id, host))
        if pages is None:
            return httpx.Response(404, json={"message": f"No Captures found for: {host}/*"})
        if page is None:
            assert params["showNumPages"] == "true"
            return httpx.Response(200, json={"pages": len(pages), "pageSize": 1, "blocks": 5})
        assert params["fields"] == "url"
        return httpx.Response(
            200, text="".join(json.dumps({"url": url}) + "\n" for url in pages[page])
        )


class FakeBoardApis:
    """Both board APIs; a board without an entry in `boards` has one job."""

    def __init__(self) -> None:
        self.boards: dict[str, Answer] = {}
        self.fetched: list[str] = []

    def answer(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        parts = request.url.path.split("/")
        is_greenhouse = request.url.host == GREENHOUSE_API
        slug = parts[3]
        self.fetched.append(slug)
        answer = self.boards.get(slug)
        if isinstance(answer, Exception):
            raise answer
        return answer or httpx.Response(
            200, json={"jobs": [GREENHOUSE_JOB if is_greenhouse else ASHBY_JOB]}
        )


class MemoryBoardsRepo(BoardsRepo):
    """Keeps boards in a dict; `fail_after` rows, adding raises."""

    def __init__(self) -> None:
        self.rows: dict[tuple[Ats, str], Board] = {}
        self.fail_after: int | None = None

    async def add(
        self,
        ats: Ats,
        slug: str,
        company_name: str | None,
        status: BoardStatus,
        source: BoardSource = "common_crawl",
    ) -> Board | None:
        if len(self.rows) == self.fail_after:
            raise RuntimeError("stopped")
        assert (ats, slug) not in self.rows
        board = Board(
            id=len(self.rows) + 1,
            ats=ats,
            slug=slug,
            company_name=company_name,
            status=status,
            source=source,
            last_fetch_at=None,
            last_success_at=None,
            last_http_status=None,
            consecutive_failures=0,
            created_at=datetime.now(UTC),
        )
        self.rows[ats, slug] = board
        return board

    async def get(self, ats: Ats, slug: str) -> Board | None:
        return self.rows.get((ats, slug))

    def statuses(self) -> dict[tuple[Ats, str], BoardStatus]:
        return {key: board.status for key, board in self.rows.items()}


@pytest.fixture
def router() -> Iterator[respx.MockRouter]:
    """Fails the test on a request to any host without a route."""
    with respx.mock(assert_all_called=False) as mock:
        yield mock


@pytest.fixture
def fake_index(router: respx.MockRouter, clock: FakeClock) -> FakeIndex:
    fake = FakeIndex(clock)
    router.route(host=INDEX_HOST).mock(side_effect=fake.answer)
    return fake


@pytest.fixture
def board_apis(router: respx.MockRouter) -> FakeBoardApis:
    fake = FakeBoardApis()
    router.route(host__in=(GREENHOUSE_API, ASHBY_API)).mock(side_effect=fake.answer)
    return fake


@pytest.fixture
async def index(clock: FakeClock) -> AsyncIterator[CommonCrawlIndex]:
    async with CommonCrawlIndex(USER_AGENT, clock=clock, sleep=clock.sleep) as client:
        yield client


@pytest.fixture
def repo() -> MemoryBoardsRepo:
    return MemoryBoardsRepo()
