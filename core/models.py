"""Data passed between the fetchers and the ingestion checks."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True, kw_only=True)
class RawJob:
    """A job as its source writes it; nothing is mapped to the stored enums."""

    external_id: str
    url: str
    apply_url: str | None
    title: str
    location_text: str
    work_mode: str | None
    countries: tuple[str, ...]
    employment_type: str | None
    source_posted_at: datetime | None
    description: str | None  # None = not fetched (light mode)
    is_listed: bool
    source_updated_at: datetime | None = None  # last change at the source, if it says


@dataclass(frozen=True, slots=True)
class FetchResult:
    """The outcome of fetching one board.

    Check `ok`, never the length of `jobs`: a failed fetch has no jobs either,
    and must not be read as "this board is empty".
    """

    board_id: int
    ok: bool
    http_status: int | None
    jobs: list[RawJob]
    error: str | None
