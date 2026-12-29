"""Rate limit, retries and headers of the shared HTTP client."""

import asyncio
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest
import respx

from sources.http import FetchFailed, SourceClient
from tests.sources.conftest import USER_AGENT, FakeClock

URL = "https://api.example.test/jobs"


def record_starts(clock: FakeClock, responses: list[httpx.Response]) -> list[float]:
    """Answer requests to URL with `responses`; return the list their start times go to."""
    starts: list[float] = []
    remaining = iter(responses)

    def answer(request: httpx.Request) -> httpx.Response:
        starts.append(clock.now)
        return next(remaining)

    respx.get(URL).mock(side_effect=answer)
    return starts


@respx.mock
async def test_sends_the_user_agent_and_a_30_second_timeout(http: SourceClient) -> None:
    route = respx.get(URL).respond(200)
    await http.get(URL)
    request = route.calls.last.request
    assert request.headers["User-Agent"] == USER_AGENT
    assert set(request.extensions["timeout"].values()) == {30.0}


@respx.mock
async def test_concurrent_requests_are_spaced(clock: FakeClock) -> None:
    starts = record_starts(clock, [httpx.Response(200)] * 5)
    async with SourceClient(USER_AGENT, 0.5, clock=clock, sleep=clock.sleep) as http:
        await asyncio.gather(*(http.get(URL) for _ in range(5)))
    assert starts == [100, 102, 104, 106, 108]


@respx.mock
async def test_a_late_wake_up_does_not_shorten_the_next_gap(
    http: SourceClient, clock: FakeClock
) -> None:
    starts = record_starts(clock, [httpx.Response(200)] * 3)
    await http.get(URL)
    clock.oversleep = 0.75
    await http.get(URL)
    clock.oversleep = 0.0
    await http.get(URL)
    assert starts == [100, 101.75, 102.75]


@respx.mock
async def test_retries_are_rate_limited_too(clock: FakeClock) -> None:
    starts = record_starts(clock, [httpx.Response(503), httpx.Response(200)])
    async with SourceClient(USER_AGENT, 0.1, clock=clock, sleep=clock.sleep) as http:
        await http.get(URL)
    assert starts == [100, 110]


@respx.mock
@pytest.mark.parametrize("status", [429, 500, 503])
async def test_gives_up_after_three_backoffs(
    http: SourceClient, clock: FakeClock, status: int
) -> None:
    starts = record_starts(clock, [httpx.Response(status)] * 4)
    assert (await http.get(URL)).status_code == status
    assert starts == [100, 101, 103, 107]


@respx.mock
@pytest.mark.parametrize("status", [302, 400, 404])
async def test_other_statuses_are_not_retried(
    http: SourceClient, clock: FakeClock, status: int
) -> None:
    starts = record_starts(clock, [httpx.Response(status, headers={"Location": "/other"})])
    assert (await http.get(URL)).status_code == status
    assert starts == [100]


@respx.mock
async def test_timeouts_are_not_retried(http: SourceClient) -> None:
    route = respx.get(URL).mock(side_effect=httpx.ReadTimeout("slow"))
    with pytest.raises(httpx.ReadTimeout):
        await http.get(URL)
    assert route.call_count == 1


@respx.mock
@pytest.mark.parametrize(
    ("retry_after", "wait"),
    [
        ("7", 7),
        ("120", 120),
        ("0", 1),
        ("soon", 1),
        ("-5", 1),
        ("Mon, 01 Jan 99999999999 00:00:00 GMT", 1),
    ],
)
async def test_waits_for_the_larger_of_backoff_and_retry_after(
    http: SourceClient, clock: FakeClock, retry_after: str, wait: float
) -> None:
    starts = record_starts(
        clock, [httpx.Response(429, headers={"Retry-After": retry_after}), httpx.Response(200)]
    )
    assert (await http.get(URL)).status_code == 200
    assert starts == [100, 100 + wait]


@respx.mock
async def test_retry_after_can_be_an_http_date(http: SourceClient, clock: FakeClock) -> None:
    moment = format_datetime(datetime.now(UTC) + timedelta(seconds=60), usegmt=True)
    starts = record_starts(
        clock, [httpx.Response(503, headers={"Retry-After": moment}), httpx.Response(200)]
    )
    await http.get(URL)
    assert 50 < starts[1] - starts[0] <= 60


@respx.mock
@pytest.mark.parametrize(
    "retry_after",
    ["121", "9" * 400, format_datetime(datetime.now(UTC) + timedelta(days=1), usegmt=True)],
)
async def test_a_retry_after_beyond_the_limit_is_not_waited_for(
    http: SourceClient, clock: FakeClock, retry_after: str
) -> None:
    starts = record_starts(clock, [httpx.Response(429, headers={"Retry-After": retry_after})])
    assert (await http.get(URL)).status_code == 429
    assert starts == [100]


@respx.mock
async def test_the_ashby_job_site_is_never_requested(http: SourceClient) -> None:
    with pytest.raises(FetchFailed, match="forbidden"):
        await http.get("https://jobs.ashbyhq.com/acme")
    assert not respx.calls


@pytest.mark.parametrize("rate", [0, -1])
def test_the_rate_must_be_positive(rate: float) -> None:
    with pytest.raises(ValueError, match="positive"):
        SourceClient(USER_AGENT, rate)
