"""Data passed between the fetchers, the ingestion checks, the repositories and the services."""

from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal
from uuid import UUID

WorkMode = Literal["onsite", "hybrid", "remote"]
EmploymentType = Literal["full_time", "part_time", "intern", "contract", "temporary", "unknown"]


@dataclass(frozen=True, slots=True)
class Place:
    """One of a job's places, with the country its source gives for it."""

    text: str
    country: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class RawJob:
    """A job as its source writes it; nothing is mapped to the stored enums."""

    external_id: str
    url: str
    apply_url: str | None
    title: str
    location_text: str
    work_mode: str | None
    countries: tuple[Place, ...]  # every place of the job; empty if none has a country
    employment_type: str | None
    source_posted_at: datetime | None
    description: str | None  # None = not fetched (light mode)
    is_listed: bool
    source_updated_at: datetime | None = None  # last change at the source, if it says
    office_names: tuple[str, ...] = ()  # read only when the location gives no country


@dataclass(frozen=True, slots=True)
class FetchResult:
    """The outcome of fetching one board.

    Check `ok`, never the length of `jobs`: a failed fetch has no jobs either,
    and must not be read as "this board is empty". If `outage` is True, the failure
    says nothing about the board either.
    """

    board_id: int
    ok: bool
    http_status: int | None
    jobs: list[RawJob]
    error: str | None
    outage: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class SearchProfile:
    """What a user searches for, as the caller gives it; `SearchService` checks the values.

    The first three fields are required. They have defaults so that a profile without them can
    be refused with the names of all that are missing.
    """

    languages: tuple[str, ...] = ()  # ISO 639-1
    work_rights_countries: tuple[str, ...] = ()  # ISO 3166-1 alpha-2, as all countries
    residence_country: str | None = None
    target_titles: tuple[str, ...] = ()
    seniority: str | None = None
    cv_summary: str | None = None
    work_modes: tuple[str, ...] = ()  # empty = any, as for the next two
    preferred_countries: tuple[str, ...] = ()
    employment_types: tuple[str, ...] = ()
    blacklist: tuple[str, ...] = ()  # company names
    seen_job_ids: tuple[UUID, ...] = ()
    limit: int | None = None  # None = the default


@dataclass(frozen=True, slots=True, kw_only=True)
class Candidate:
    """A job that passed the hard filters of a search."""

    job_id: UUID
    title: str
    company: str
    location_text: str
    work_mode: WorkMode
    country_codes: tuple[str, ...]
    remote_countries: tuple[str, ...] | None  # None = not stated; ("*",) = open to all
    remote_check_needed: bool  # remote, but the job doesn't say from where
    country_check_needed: bool  # on-site or hybrid, but no country is confirmed
    employment_type: EmploymentType
    posted_date: date  # in UTC
    language: str
    snippet: str
    url: str
    similarity: float | None  # None = no text to compare, or the job isn't embedded yet
