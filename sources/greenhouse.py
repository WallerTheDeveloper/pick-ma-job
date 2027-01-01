"""Fetches jobs and company names from the Greenhouse job-board API."""

import html
import logging
import re
from html.parser import HTMLParser
from typing import Any
from urllib.parse import quote

from core.models import FetchResult, RawJob
from sources.http import FetchFailed
from sources.robots import (
    RobotsClient,
    distinct,
    fetch_board,
    optional_datetime,
    optional_text,
    required_text,
)

logger = logging.getLogger(__name__)

BOARDS_URL = "https://boards-api.greenhouse.io/v1/boards"

_BLOCK_TAGS = frozenset(
    "address article aside blockquote br caption dd details div dl dt fieldset figcaption figure "
    "footer form h1 h2 h3 h4 h5 h6 header hgroup hr legend li main nav ol p pre section summary "
    "table td th tr ul".split()
)
_DROPPED_TAGS = frozenset({"script", "style"})


async def fetch_jobs(
    client: RobotsClient, board_id: int, slug: str, *, light: bool = False
) -> FetchResult:
    """Fetch a board's jobs; light mode leaves out the descriptions."""
    url = f"{_board_url(slug)}/jobs"
    if not light:
        url += "?content=true"
    return await fetch_board(client, board_id, url, lambda job: _parse_job(job, light))


async def fetch_company_name(client: RobotsClient, slug: str) -> str | None:
    """Return the company's name, the slug if it has none, or None if the request failed."""
    try:
        board = await client.get_json(_board_url(slug))
    except FetchFailed as error:
        logger.warning("Fetching the company name of %s failed: %s", slug, error)
        return None
    if not isinstance(board, dict):
        return None
    name = board.get("name")
    return name.strip() if isinstance(name, str) and name.strip() else slug


def _board_url(slug: str) -> str:
    return f"{BOARDS_URL}/{quote(slug, safe='')}"


def _parse_job(job: dict[str, Any], light: bool) -> RawJob:
    url = required_text(job, "absolute_url")
    return RawJob(
        external_id=_parse_id(job.get("id")),
        url=url,
        apply_url=url,
        title=required_text(job, "title"),
        location_text=_parse_location(job),
        work_mode=None,
        countries=(),
        employment_type=None,
        # updated_at moves on every edit, which would make an old job look new
        source_posted_at=optional_datetime(job, "first_published")
        or optional_datetime(job, "updated_at"),
        source_updated_at=optional_datetime(job, "updated_at"),
        description=None if light else _to_plain_text(optional_text(job, "content") or ""),
        is_listed=True,
        office_names=_parse_office_names(job),
    )


def _parse_id(value: Any) -> str:
    if type(value) is not int:  # a bool is an int too
        raise ValueError("`id` is missing or not an integer")
    return str(value)


def _parse_location(job: dict[str, Any]) -> str:
    names = [optional_text(job.get("location") or {}, "name")]
    names += [optional_text(office, "location") for office in job.get("offices") or []]
    return "; ".join(distinct(names))


def _parse_office_names(job: dict[str, Any]) -> tuple[str, ...]:
    return distinct(optional_text(office, "name") for office in job.get("offices") or [])


def _to_plain_text(content: str) -> str:
    """Turn entity-escaped HTML into text with one line per block."""
    extractor = _TextExtractor()
    extractor.feed(html.unescape(content))
    extractor.close()
    lines = (" ".join(line.split()) for line in "".join(extractor.parts).split("\n"))
    return "\n".join(line for line in lines if line)


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._dropping = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _DROPPED_TAGS:
            self._dropping = True
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _DROPPED_TAGS:
            self._dropping = False
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._dropping:
            self.parts.append(re.sub(r"\s+", " ", data))  # source line breaks mean nothing
