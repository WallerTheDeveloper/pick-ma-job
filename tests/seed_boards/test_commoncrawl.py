"""Slugs, pauses, retries and errors of the Common Crawl index client."""

from pathlib import Path

import httpx
import pytest
import respx

from services.seed_boards import BOARD_HOSTS
from sources.commoncrawl import (
    CRAWL_LIST_URL,
    CommonCrawlError,
    CommonCrawlIndex,
    Crawl,
    board_slug,
)
from tests.seed_boards.conftest import CRAWL_IDS, FakeIndex, index_url, sample_urls
from tests.sources.conftest import USER_AGENT

HOST = "boards.greenhouse.io"
CRAWL = Crawl(CRAWL_IDS[0], index_url(CRAWL_IDS[0]))
PAGE = ["https://boards.greenhouse.io/acme"]
CUT_OFF_PAGE = '{"url": "https://boards.greenhouse.io/acme"}\n{"url": "https://boards.gree'


def test_slugs_of_every_host() -> None:
    slugs: dict[str, set[str]] = {host: set() for host in BOARD_HOSTS}
    for url in sample_urls():
        if slug := board_slug(url):
            slugs[httpx.URL(url).host].add(slug)
    assert slugs == {
        "boards.greenhouse.io": {"acme"},
        "job-boards.greenhouse.io": {"initech", "acme"},
        "boards.eu.greenhouse.io": {"hooli"},
        "job-boards.eu.greenhouse.io": {"abbyy"},
        "jobs.ashbyhq.com": {"umbrella corp", "acme"},
    }


@pytest.mark.parametrize(
    "url",
    [
        "https://boards.greenhouse.io",
        "https://boards.greenhouse.io//acme",
        "https://boards.greenhouse.io/../acme",
        "https://boards.greenhouse.io/%2E/acme",
        "https://[bad/acme",
    ],
)
def test_urls_without_a_slug(url: str) -> None:
    assert board_slug(url) is None


@respx.mock
async def test_a_recorded_page(index: CommonCrawlIndex) -> None:
    host = "job-boards.eu.greenhouse.io"
    page = (Path(__file__).parent / "cdx_recorded_page.jsonl").read_bytes()
    respx.get(index_url("CC-MAIN-2026-51")).respond(200, content=page)
    urls = await index.read_page(Crawl("CC-MAIN-2026-51", index_url("CC-MAIN-2026-51")), host, 0)
    assert len(urls) == 61
    assert {board_slug(url) for url in urls} == {
        "abbyy", "ably30", "accessibe", "acrolinx", "aequitasecokgaa", "agency"
    }  # fmt: skip


async def test_newest_crawls_come_first(index: CommonCrawlIndex, fake_index: FakeIndex) -> None:
    crawls = await index.newest_crawls(2)
    assert crawls == [Crawl(id_, index_url(id_)) for id_ in CRAWL_IDS[:2]]
    request = fake_index.requests[0]
    assert request.headers["User-Agent"] == USER_AGENT
    assert set(request.extensions["timeout"].values()) == {120.0}


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(403),
        httpx.Response(200, text="<html>"),
        httpx.Response(200, json=[]),
        httpx.Response(200, json={"message": "no"}),
        httpx.Response(200, json=[{"id": "x"}]),
        httpx.Response(200, json=[{"id": "x", "cdx-api": "https://example.test/x-index"}]),
    ],
)
async def test_an_unusable_crawl_list_is_an_error(
    index: CommonCrawlIndex, router: respx.MockRouter, response: httpx.Response
) -> None:
    router.get(CRAWL_LIST_URL).mock(return_value=response)
    with pytest.raises(CommonCrawlError):
        await index.newest_crawls(2)


async def test_requests_are_2_seconds_apart(index: CommonCrawlIndex, fake_index: FakeIndex) -> None:
    fake_index.pages[CRAWL.id, HOST] = [PAGE, PAGE]
    await index.newest_crawls(1)
    assert await index.count_pages(CRAWL, HOST) == 2
    assert await index.read_page(CRAWL, HOST, 0) == PAGE
    assert await index.read_page(CRAWL, HOST, 1) == PAGE
    assert fake_index.spans == [(100, 105), (107, 112), (114, 119), (121, 126)]


@pytest.mark.parametrize(
    "fault",
    [
        httpx.Response(504),
        httpx.Response(400),
        httpx.ReadTimeout("slow"),
        httpx.Response(200, text=CUT_OFF_PAGE),
    ],
)
async def test_a_failed_request_is_retried_after_a_wait(
    index: CommonCrawlIndex, fake_index: FakeIndex, fault: httpx.Response | Exception
) -> None:
    fake_index.pages[CRAWL.id, HOST] = [PAGE]
    faults = iter([fault])
    fake_index.fault = lambda *_: next(faults, None)
    assert await index.read_page(CRAWL, HOST, 0) == PAGE
    assert fake_index.spans == [(100, 105), (115, 120)]


@pytest.mark.parametrize(
    "fault",
    [
        httpx.Response(400),
        httpx.Response(429),
        httpx.Response(503),
        httpx.RemoteProtocolError("closed"),
        httpx.Response(200, text=CUT_OFF_PAGE),
    ],
)
async def test_gives_up_after_three_retries(
    index: CommonCrawlIndex, fake_index: FakeIndex, fault: httpx.Response | Exception
) -> None:
    fake_index.fault = lambda *_: fault
    with pytest.raises(CommonCrawlError):
        await index.read_page(CRAWL, HOST, 0)
    assert fake_index.spans == [(100, 105), (115, 120), (150, 155), (215, 220)]


async def test_no_captures_is_not_a_failure(index: CommonCrawlIndex, fake_index: FakeIndex) -> None:
    assert await index.count_pages(CRAWL, HOST) == 0
    assert await index.read_page(CRAWL, HOST, 0) == []
    assert len(fake_index.requests) == 2


@pytest.mark.parametrize(
    "fault",
    [
        httpx.Response(404, text="Not Found"),
        httpx.Response(302, headers={"Location": "https://example.test/"}),
        httpx.Response(200, text="<html>\n"),
        httpx.Response(200, text='{"other": 1}\n'),
    ],
)
async def test_an_unexpected_answer_is_an_error(
    index: CommonCrawlIndex, fake_index: FakeIndex, fault: httpx.Response
) -> None:
    fake_index.fault = lambda *_: fault
    with pytest.raises(CommonCrawlError):
        await index.count_pages(CRAWL, HOST)
    with pytest.raises(CommonCrawlError):
        await index.read_page(CRAWL, HOST, 0)
    assert len(fake_index.requests) == 2
