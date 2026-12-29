"""The robots.txt gate that every API request goes through, and the board fetch on it."""

import asyncio
import logging
from collections import defaultdict
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import Any
from urllib.robotparser import RobotFileParser

import httpx

from core.models import FetchResult, RawJob
from sources.http import FetchFailed, SourceClient

logger = logging.getLogger(__name__)

MAX_ROBOTS_REDIRECTS = 5


class RobotsClient:
    """Fetches JSON from URLs that robots.txt allows. Create one per run."""

    def __init__(self, http: SourceClient, user_agent: str) -> None:
        self._http = http
        self._user_agent = user_agent
        self._rules: dict[str, RobotFileParser] = {}
        self._locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def get_json(self, url: str) -> Any:
        """Return the decoded body of a 200 response; raise `FetchFailed` otherwise."""
        try:
            rules = await self._rules_for(httpx.URL(url))
            if not rules.can_fetch(self._user_agent, url):
                raise FetchFailed(f"robots.txt disallows {url}")
            response = await self._http.get(url)
        except (httpx.HTTPError, httpx.InvalidURL) as error:
            raise FetchFailed(f"{type(error).__name__}: {error}") from error
        if response.status_code != 200:
            raise FetchFailed(f"HTTP {response.status_code} from {url}", response.status_code)
        try:
            return response.json()
        except (ValueError, RecursionError) as error:
            raise FetchFailed(f"invalid JSON from {url}: {error}", 200) from error

    async def _rules_for(self, url: httpx.URL) -> RobotFileParser:
        robots_url = str(url.copy_with(raw_path=b"/robots.txt", fragment=None))
        async with self._locks[robots_url]:
            if robots_url not in self._rules:
                self._rules[robots_url] = await self._load(robots_url)
            return self._rules[robots_url]

    async def _load(self, robots_url: str) -> RobotFileParser:
        rules = RobotFileParser(robots_url)
        try:
            response = await self._get_following_redirects(robots_url)
            if response.is_success:
                text = response.content.decode("utf-8-sig", errors="replace")
                # The parser ends a group at a blank line; RFC 9309 doesn't.
                rules.parse([line for line in text.splitlines() if line])
            elif response.is_client_error:
                rules.allow_all = True
            else:
                raise FetchFailed(f"HTTP {response.status_code}", response.status_code)
        except (httpx.HTTPError, httpx.InvalidURL, FetchFailed, ValueError) as error:
            logger.warning(
                "Skipping the host for this run, can't read %s: %s: %s",
                robots_url,
                type(error).__name__,
                error,
            )
            rules.disallow_all = True
        return rules

    async def _get_following_redirects(self, url: str) -> httpx.Response:
        response = await self._http.get(url)
        for _ in range(MAX_ROBOTS_REDIRECTS):
            if response.next_request is None:
                break
            response = await self._http.get(str(response.next_request.url))
        return response


async def fetch_board(
    client: RobotsClient,
    board_id: int,
    url: str,
    parse_job: Callable[[dict[str, Any]], RawJob],
) -> FetchResult:
    """Fetch a board and parse its `jobs`; any failure at all gives `ok=False`."""
    try:
        body = await client.get_json(url)
        try:
            if not isinstance(body["jobs"], list):
                raise ValueError("`jobs` is not a list")
            jobs = [parse_job(job) for job in body["jobs"]]
        # Broad on purpose: skipping a job that can't be parsed would make it look dead.
        except Exception as error:
            raise FetchFailed(
                f"unexpected data from {url}: {type(error).__name__}: {error}", 200
            ) from error
    except FetchFailed as error:
        logger.warning("Fetching board %d failed: %s", board_id, error)
        return FetchResult(board_id, False, error.http_status, [], str(error))
    return FetchResult(board_id, True, 200, jobs, None)


def required_text(job: dict[str, Any], key: str) -> str:
    """Return a field that must hold text."""
    value = optional_text(job, key)
    if value is None:
        raise ValueError(f"`{key}` is missing")
    return value


def optional_text(job: dict[str, Any], key: str) -> str | None:
    """Return a text field, or None if it is missing, null or blank."""
    value = job.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"`{key}` is not text")
    return value if value.strip() else None


def optional_datetime(job: dict[str, Any], key: str) -> datetime | None:
    """Return an ISO 8601 field, read as UTC if it has no offset."""
    value = optional_text(job, key)
    if value is None:
        return None
    moment = datetime.fromisoformat(value)
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def distinct(values: Iterable[str | None]) -> tuple[str, ...]:
    """Drop blanks and repeats, keeping the order."""
    return tuple(dict.fromkeys(value.strip() for value in values if value and value.strip()))
