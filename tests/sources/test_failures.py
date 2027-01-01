"""A failed fetch is never an empty board, whichever API it came from."""

from collections.abc import Awaitable, Callable
from typing import Any

import httpx
import pytest
import respx

from core.models import FetchResult
from sources import ashby, greenhouse
from sources.robots import RobotsClient
from tests.sources.conftest import FakeClock

Fetch = Callable[[RobotsClient, int, str], Awaitable[FetchResult]]

GREENHOUSE_JOB = {"id": 1, "absolute_url": "https://example.test/1", "title": "Cook"}
ASHBY_JOB = {"jobUrl": "https://example.test/1", "title": "Cook"}


@pytest.fixture(params=["greenhouse", "ashby"])
def source(request: pytest.FixtureRequest) -> tuple[Fetch, str]:
    """A fetcher and the host it calls."""
    if request.param == "greenhouse":
        return greenhouse.fetch_jobs, "boards-api.greenhouse.io"
    return ashby.fetch_jobs, "api.ashbyhq.com"


def mock_api(host: str) -> respx.Route:
    """Allow everything in robots.txt; return the route of all API requests."""
    respx.get(f"https://{host}/robots.txt").respond(404)
    return respx.route(host=host)


def assert_failed(result: FetchResult, http_status: int | None, *, outage: bool = False) -> None:
    assert (result.board_id, result.ok, result.http_status) == (7, False, http_status)
    assert result.outage is outage
    assert result.jobs == []
    assert result.error


@respx.mock
async def test_an_empty_board_is_a_success(
    client: RobotsClient, source: tuple[Fetch, str]
) -> None:
    fetch, host = source
    mock_api(host).respond(json={"jobs": []})
    assert await fetch(client, 7, "acme") == FetchResult(7, True, 200, [], None)


@respx.mock
async def test_a_server_error_on_every_attempt(
    client: RobotsClient, source: tuple[Fetch, str]
) -> None:
    fetch, host = source
    route = mock_api(host).respond(500)
    assert_failed(await fetch(client, 7, "acme"), 500, outage=True)
    assert route.call_count == 4


@respx.mock
@pytest.mark.parametrize("error", [httpx.ReadTimeout(""), httpx.ConnectError("refused")])
async def test_no_response(
    client: RobotsClient, source: tuple[Fetch, str], error: httpx.TransportError
) -> None:
    fetch, host = source
    mock_api(host).mock(side_effect=error)
    result = await fetch(client, 7, "acme")
    assert_failed(result, None, outage=True)
    assert type(error).__name__ in (result.error or "")


@respx.mock
async def test_an_answer_that_cannot_be_decoded(
    client: RobotsClient, source: tuple[Fetch, str]
) -> None:
    fetch, host = source
    mock_api(host).respond(
        200, stream=httpx.ByteStream(b"not gzip"), headers={"Content-Encoding": "gzip"}
    )
    result = await fetch(client, 7, "acme")
    assert_failed(result, None)
    assert "DecodingError" in (result.error or "")


@respx.mock
@pytest.mark.parametrize("status", [204, 302, 404])
async def test_any_other_status(
    client: RobotsClient, source: tuple[Fetch, str], status: int
) -> None:
    fetch, host = source
    route = mock_api(host).respond(status, headers={"Location": "https://elsewhere.test/"})
    assert_failed(await fetch(client, 7, "acme"), status)
    assert route.call_count == 1


@respx.mock
@pytest.mark.parametrize(
    "body",
    [b"<html>", b"", b"\xff\xff", b"null", b"[]", b"{}", b'{"jobs": null}', b'{"jobs": {}}',
     b'{"jobs": [null]}', b'{"jobs": [{}]}'],
)  # fmt: skip
async def test_a_bad_body(client: RobotsClient, source: tuple[Fetch, str], body: bytes) -> None:
    fetch, host = source
    mock_api(host).respond(200, content=body)
    assert_failed(await fetch(client, 7, "acme"), 200)


@respx.mock
@pytest.mark.parametrize("value", [None, "", " ", ["x"]])
@pytest.mark.parametrize(
    ("fetch", "host", "job", "key"),
    [
        *((greenhouse.fetch_jobs, "boards-api.greenhouse.io", GREENHOUSE_JOB, key)
          for key in GREENHOUSE_JOB),
        *((ashby.fetch_jobs, "api.ashbyhq.com", ASHBY_JOB, key) for key in ASHBY_JOB),
    ],
)  # fmt: skip
async def test_one_job_without_a_required_field_fails_the_board(
    client: RobotsClient, fetch: Fetch, host: str, job: dict[str, Any], key: str, value: Any
) -> None:
    route = mock_api(host).respond(json={"jobs": [job, job | {key: value}]})
    result = await fetch(client, 7, "acme")
    assert_failed(result, 200)
    assert key in (result.error or "")
    route.respond(json={"jobs": [job]})
    assert (await fetch(client, 7, "acme")).ok  # the job is fine without the change


@respx.mock
async def test_a_disallowing_robots_txt(client: RobotsClient, source: tuple[Fetch, str]) -> None:
    fetch, host = source
    robots = respx.get(f"https://{host}/robots.txt").respond(text="User-agent: *\nDisallow: /")
    for slug in ("acme", "other"):
        assert_failed(await fetch(client, 7, slug), None, outage=True)
    assert robots.call_count == len(respx.calls) == 1


@respx.mock
async def test_several_boards_read_robots_txt_once(
    client: RobotsClient, source: tuple[Fetch, str]
) -> None:
    fetch, host = source
    robots = respx.get(f"https://{host}/robots.txt").respond(404)
    respx.route(host=host).respond(json={"jobs": []})
    for slug in ("acme", "other", "third"):
        assert (await fetch(client, 7, slug)).ok
    assert robots.call_count == 1


@respx.mock
async def test_retry_after_is_waited_for(
    client: RobotsClient, clock: FakeClock, source: tuple[Fetch, str]
) -> None:
    fetch, host = source
    mock_api(host).mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "7"}),
            httpx.Response(200, json={"jobs": []}),
        ]
    )
    assert (await fetch(client, 7, "acme")).ok
    assert clock.now == 100 + 1 + 7  # the slot after robots.txt, then the wait


@respx.mock
async def test_a_retry_after_beyond_the_limit(
    client: RobotsClient, source: tuple[Fetch, str]
) -> None:
    fetch, host = source
    route = mock_api(host).respond(429, headers={"Retry-After": "3600"})
    assert_failed(await fetch(client, 7, "acme"), 429, outage=True)
    assert route.call_count == 1


@respx.mock
async def test_the_slug_is_percent_encoded(
    client: RobotsClient, source: tuple[Fetch, str]
) -> None:
    fetch, host = source
    route = mock_api(host).respond(json={"jobs": []})
    await fetch(client, 7, "a b/c?d")
    assert b"/a%20b%2Fc%3Fd" in route.calls.last.request.url.raw_path
