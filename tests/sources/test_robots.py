"""The robots.txt gate and its JSON requests."""

import asyncio

import httpx
import pytest
import respx

from sources.http import FetchFailed
from sources.robots import RobotsClient
from tests.sources.conftest import USER_AGENT, FakeClock

HOST = "https://api.example.test"
ROBOTS = f"{HOST}/robots.txt"
URL = f"{HOST}/v1/jobs"


@respx.mock
@pytest.mark.parametrize("status", [401, 403, 404])
async def test_a_4xx_robots_txt_allows_everything(client: RobotsClient, status: int) -> None:
    respx.get(ROBOTS).respond(status)
    respx.get(URL).respond(json={"a": 1})
    assert await client.get_json(URL) == {"a": 1}


@respx.mock
@pytest.mark.parametrize(
    "body",
    [
        b"User-agent: *\nDisallow: /v1/",
        b"\xef\xbb\xbfUser-agent: *\nDisallow: /v1/",
        b"# caf\xe9\nUser-agent: *\nDisallow: /v1/",
        b"User-agent: *\n\nDisallow: /v1/",
        b"User-agent: *\nAllow: /\n\nUser-agent: testbot\nDisallow: /v1/",
    ],
    ids=["plain", "bom", "not-utf-8", "blank-line-in-group", "own-group"],
)
async def test_a_disallowed_url_is_not_requested(client: RobotsClient, body: bytes) -> None:
    respx.get(ROBOTS).respond(content=body)
    with pytest.raises(FetchFailed, match="robots.txt disallows") as error:
        await client.get_json(URL)
    assert error.value.http_status is None
    assert {str(call.request.url) for call in respx.calls} == {ROBOTS}


@respx.mock
async def test_other_paths_and_other_agents_rules_do_not_block(client: RobotsClient) -> None:
    respx.get(ROBOTS).respond(
        text="User-agent: *\nDisallow: /embed/\n\nUser-agent: OtherBot\nDisallow: /"
    )
    respx.get(URL).respond(json=[])
    assert await client.get_json(URL) == []


@respx.mock
@pytest.mark.parametrize(
    ("rules", "path", "allowed"),
    [
        ("User-agent: *\nAllow: /v1/\nDisallow: /v1/private", "/v1/private", False),
        ("User-agent: *\nDisallow: /v1/\nAllow: /v1/jobs", "/v1/jobs", True),
        ("User-agent: *\nDisallow: /v1/jobs\nAllow: /v1/jobs", "/v1/jobs", True),
        ("User-agent: *\nDisallow: /v1/*/jobs", "/v1/x/y/jobs", False),
        ("User-agent: *\nDisallow: /v1/jobs$", "/v1/jobs", False),
        ("User-agent: *\nDisallow: /v1/\nAllow: /v1/jobs$", "/v1/jobs/1", False),
        ("User-agent: testbot\nDisallow: /a\n\nUser-agent: TestBot\nDisallow: /b", "/a", False),
        ("User-agent: testbot\nDisallow: /a\n\nUser-agent: TestBot\nDisallow: /b", "/b", False),
        (
            "User-agent: *\nAllow: /\n\nUser-agent: TestBot\nAllow: /v1/\nDisallow: /v1/jobs",
            "/v1/jobs",
            False,
        ),
        ("User-agent: *\nDisallow: /\n\nUser-agent: TestBot\nDisallow: /b", "/v1/jobs", True),
        ("User-agent: TestBot/1.0\nDisallow: /", "/v1/jobs", False),
        ("User-agent: https\nDisallow: /", "/v1/jobs", True),
    ],
    ids=[
        "longest-disallow",
        "longest-allow",
        "equal-length",
        "asterisk",
        "dollar-at-the-end",
        "dollar-not-at-the-end",
        "first-of-two-own-groups",
        "second-of-two-own-groups",
        "own-group-disallows",
        "own-group-allows",
        "own-group-with-version",
        "group-named-after-the-url-in-our-header",
    ],
)
async def test_rules_match_as_rfc_9309_defines(
    client: RobotsClient, rules: str, path: str, allowed: bool
) -> None:
    respx.get(ROBOTS).respond(text=rules)
    page = respx.get(HOST + path).respond(json=[])
    if allowed:
        assert await client.get_json(HOST + path) == []
    else:
        with pytest.raises(FetchFailed, match="robots.txt disallows"):
            await client.get_json(HOST + path)
    assert page.called is allowed


@respx.mock
@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(500),
        httpx.Response(304),
        httpx.ConnectError("refused"),
        httpx.ReadTimeout("slow"),
        httpx.Response(302, headers={"Location": "https://jobs.ashbyhq.com/robots.txt"}),
        httpx.Response(302, headers={"Location": "https://host:bad/robots.txt"}),
    ],
    ids=["500", "304", "refused", "timeout", "to-forbidden-host", "to-bad-url"],
)
async def test_an_unreadable_robots_txt_blocks_the_host_for_the_run(
    client: RobotsClient, answer: httpx.Response | Exception
) -> None:
    route = respx.get(ROBOTS)
    if isinstance(answer, Exception):
        route.mock(side_effect=answer)
    else:
        route.mock(return_value=answer)
    with pytest.raises(FetchFailed, match="robots.txt disallows"):
        await client.get_json(URL)
    calls_so_far = route.call_count
    with pytest.raises(FetchFailed, match="robots.txt disallows"):
        await client.get_json(f"{HOST}/v1/other")
    assert route.call_count == calls_so_far
    assert {str(call.request.url) for call in respx.calls} == {ROBOTS}


@respx.mock
async def test_concurrent_first_calls_read_robots_txt_once_per_host(client: RobotsClient) -> None:
    async def answer_slowly(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0)  # let the other calls run meanwhile
        return httpx.Response(404)

    robots = respx.get(ROBOTS).mock(side_effect=answer_slowly)
    other_robots = respx.get("https://other.test/robots.txt").respond(404)
    respx.get(URL).respond(json={})
    respx.get("https://other.test/x").respond(json={})
    await asyncio.gather(*(client.get_json(URL) for _ in range(3)))
    await client.get_json("https://other.test/x")
    assert (robots.call_count, other_robots.call_count) == (1, 1)


@respx.mock
async def test_robots_txt_is_rate_limited_and_carries_the_user_agent(
    client: RobotsClient, clock: FakeClock
) -> None:
    starts: list[float] = []

    def answer(request: httpx.Request) -> httpx.Response:
        starts.append(clock.now)
        assert request.headers["User-Agent"] == USER_AGENT
        if request.url.path == "/robots.txt":
            return httpx.Response(301, headers={"Location": "/moved.txt"})
        if request.url.path == "/moved.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /private")
        return httpx.Response(200, json={})

    respx.route(host="api.example.test").mock(side_effect=answer)
    await client.get_json(URL)
    assert starts == [100, 101, 102]


@respx.mock
@pytest.mark.parametrize(("redirects", "allowed"), [(5, True), (6, False)])
async def test_robots_txt_redirects_are_limited(
    client: RobotsClient, redirects: int, allowed: bool
) -> None:
    hops = [httpx.Response(302, headers={"Location": f"/{n}"}) for n in range(redirects)]
    respx.route(path__regex=r"^/(robots\.txt|\d)$").mock(side_effect=[*hops, httpx.Response(404)])
    respx.get(URL).respond(json={})
    if allowed:
        assert await client.get_json(URL) == {}
    else:
        with pytest.raises(FetchFailed, match="robots.txt disallows"):
            await client.get_json(URL)


async def test_an_invalid_url_is_a_failed_fetch(client: RobotsClient) -> None:
    with pytest.raises(FetchFailed, match="InvalidURL"):
        await client.get_json("https://api.example.test/" + "a" * 70_000)
