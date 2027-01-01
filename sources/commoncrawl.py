"""Reads board URLs from the Common Crawl URL indexes; page content is never downloaded."""

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from types import TracebackType
from typing import Any, Self
from urllib.parse import unquote, urlsplit

import httpx

logger = logging.getLogger(__name__)

INDEX_HOST = "index.commoncrawl.org"
CRAWL_LIST_URL = f"https://{INDEX_HOST}/collinfo.json"
TIMEOUT_SECONDS = 120.0  # a healthy index page can take over 24 s
PAUSE_SECONDS = 2.0
RETRY_WAIT_SECONDS = (10.0, 30.0, 60.0)  # one entry per retry
# "." and ".." aren't names: URL handling resolves them away.
NON_BOARD_SEGMENTS = frozenset({"", ".", "..", "embed", "api", "b", "meeting"})


class CommonCrawlError(Exception):
    """The index gave no usable answer, retries included."""


@dataclass(frozen=True, slots=True)
class Crawl:
    """One crawl and the endpoint of its URL index."""

    id: str
    endpoint: str


class CommonCrawlIndex:
    """Queries the URL indexes one request at a time, with a pause after each.

    It doesn't go through `RobotsClient`: robots.txt there disallows the index paths to keep
    crawlers out, but says this "doesn't mean that you should not talk to the CDX API".
    """

    def __init__(
        self,
        user_agent: str,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._clock = clock
        self._sleep = sleep
        self._request_lock = asyncio.Lock()
        self._ready_at = clock()
        self._client = httpx.AsyncClient(
            headers={"User-Agent": user_agent},
            timeout=TIMEOUT_SECONDS,
            follow_redirects=False,
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self._client.aclose()

    async def newest_crawls(self, count: int) -> list[Crawl]:
        """Return the newest `count` crawls, newest first."""
        response = await self._get(CRAWL_LIST_URL, {})
        try:
            if response.status_code != 200:
                raise ValueError(f"HTTP {response.status_code}")
            crawls = [_parse_crawl(item) for item in response.json()[:count]]
            if not crawls:
                raise ValueError("it is empty")
        except (ValueError, KeyError, TypeError, httpx.InvalidURL) as error:
            raise CommonCrawlError(
                f"can't read the crawl list: {type(error).__name__}: {error}"
            ) from error
        return crawls

    async def count_pages(self, crawl: Crawl, host: str) -> int:
        """Return how many index pages hold the host's URLs."""
        body = await self._query(crawl, host, {"showNumPages": "true"})
        if body is None:
            return 0
        try:
            return int(json.loads(body)["pages"])
        except (ValueError, KeyError, TypeError) as error:
            raise _unexpected_body(crawl, host, error) from error

    async def read_page(self, crawl: Crawl, host: str, page: int) -> list[str]:
        """Return the URLs on one index page, counted from 0."""
        body = await self._query(crawl, host, {"fields": "url", "page": str(page)}, lines=True)
        if body is None:
            return []
        try:
            return [str(json.loads(line)["url"]) for line in body.split(b"\n") if line.strip()]
        except (ValueError, KeyError, TypeError) as error:
            raise _unexpected_body(crawl, host, error) from error

    async def _query(
        self, crawl: Crawl, host: str, params: dict[str, str], *, lines: bool = False
    ) -> bytes | None:
        """Return the body of an index answer, or None if the crawl has no such URLs."""
        base = {"url": f"{host}/", "matchType": "prefix", "output": "json"}
        response = await self._get(crawl.endpoint, base | params, lines=lines)
        if response.status_code == 404 and b"no captures" in response.content.lower():
            return None
        if response.status_code != 200:
            raise CommonCrawlError(f"HTTP {response.status_code} for {host} in {crawl.id}")
        return response.content

    async def _get(
        self, url: str, params: dict[str, str], *, lines: bool = False
    ) -> httpx.Response:
        """GET `url`, retrying transport errors, temporary statuses and cut-off `lines` bodies."""
        for wait in (*RETRY_WAIT_SECONDS, None):
            try:
                response = await self._get_once(url, params)
            except httpx.HTTPError as error:
                problem = f"{type(error).__name__}: {error}"
            else:
                if _is_temporary(response):
                    problem = f"HTTP {response.status_code}"
                elif lines and _is_cut_off(response):
                    problem = f"a body cut off after {len(response.content)} bytes"
                else:
                    return response
            if wait is not None:
                logger.info("%s from %s, retrying in %.0f s", problem, url, wait)
                await self._sleep(wait)
        raise CommonCrawlError(f"giving up on {url}: {problem}")

    async def _get_once(self, url: str, params: dict[str, str]) -> httpx.Response:
        async with self._request_lock:
            while (remaining := self._ready_at - self._clock()) > 0:
                await self._sleep(remaining)
            try:
                return await self._client.get(url, params=params)
            finally:
                self._ready_at = self._clock() + PAUSE_SECONDS


def board_slug(url: str) -> str | None:
    """Return the board a URL belongs to, or None if it isn't a board's."""
    try:
        segment = urlsplit(url).path.removeprefix("/").split("/")[0]
        slug = unquote(segment, errors="strict").lower()
    except ValueError:  # an invalid URL, or bytes that aren't UTF-8
        return None
    if slug.strip() in NON_BOARD_SEGMENTS or not slug.isprintable():
        return None
    return slug


def _is_temporary(response: httpx.Response) -> bool:
    # The index at times answers 400 to a valid query, and 200 to the same one later.
    return response.status_code in (400, 429) or response.is_server_error


def _is_cut_off(response: httpx.Response) -> bool:
    """Tell if an answer made of lines stops inside one, which the index sends as a normal 200."""
    body = response.content
    return response.status_code == 200 and body != b"" and not body.endswith(b"\n")


def _parse_crawl(item: dict[str, Any]) -> Crawl:
    endpoint = httpx.URL(item["cdx-api"])
    if endpoint.scheme != "https" or endpoint.host != INDEX_HOST:
        raise ValueError(f"unexpected index endpoint {endpoint}")
    return Crawl(id=str(item["id"]), endpoint=str(endpoint))


def _unexpected_body(crawl: Crawl, host: str, error: Exception) -> CommonCrawlError:
    return CommonCrawlError(
        f"unexpected data for {host} in {crawl.id}: {type(error).__name__}: {error}"
    )
