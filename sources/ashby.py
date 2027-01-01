"""Fetches jobs from the Ashby job-posting API."""

from typing import Any
from urllib.parse import quote

from core.models import FetchResult, Place, RawJob
from sources.robots import (
    RobotsClient,
    distinct,
    fetch_board,
    optional_datetime,
    optional_text,
    required_text,
)

BOARDS_URL = "https://api.ashbyhq.com/posting-api/job-board"


async def fetch_jobs(client: RobotsClient, board_id: int, slug: str) -> FetchResult:
    """Fetch a board's jobs, unlisted ones included."""
    return await fetch_board(client, board_id, f"{BOARDS_URL}/{quote(slug, safe='')}", _parse_job)


def _parse_job(job: dict[str, Any]) -> RawJob:
    url = required_text(job, "jobUrl")
    places = [job, *(job.get("secondaryLocations") or [])]
    return RawJob(
        external_id=url,
        url=url,
        apply_url=optional_text(job, "applyUrl"),
        title=required_text(job, "title"),
        location_text="; ".join(distinct(optional_text(place, "location") for place in places)),
        work_mode=optional_text(job, "workplaceType"),
        countries=_parse_countries(places),
        employment_type=optional_text(job, "employmentType"),
        source_posted_at=optional_datetime(job, "publishedAt"),
        description=optional_text(job, "descriptionPlain") or "",
        is_listed=_parse_is_listed(job.get("isListed")),
    )


def _parse_countries(places: list[dict[str, Any]]) -> tuple[Place, ...]:
    """Pair each place with its country; empty if no place has one."""
    pairs = dict.fromkeys(
        Place(optional_text(place, "location") or "", _parse_country(place)) for place in places
    )
    return tuple(pairs) if any(pair.country for pair in pairs) else ()


def _parse_country(place: dict[str, Any]) -> str | None:
    """Read the country from `address.postalAddress`, or from `address` as documented."""
    address = place.get("address") or {}
    postal_address = address.get("postalAddress") or {}
    return optional_text(postal_address, "addressCountry") or optional_text(
        address, "addressCountry"
    )


def _parse_is_listed(value: Any) -> bool:
    if value is None:
        return True
    if not isinstance(value, bool):
        raise ValueError("`isListed` is not a boolean")
    return value
