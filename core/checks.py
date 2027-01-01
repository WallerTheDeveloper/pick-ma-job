"""Decides which fetched jobs are worth storing, offline and before any embedding.

The checks run cheapest first, and the first one that fails gives the reason.
"""

import dataclasses
import hashlib
import json
import re
import unicodedata
from collections import Counter
from collections.abc import Container, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from lingua import LanguageDetector, LanguageDetectorBuilder

from core.location import LocationParser
from core.models import RawJob
from repositories.jobs import EmploymentType, NewJob, StoredPosting
from repositories.rejections import Rejection

RejectReason = Literal[
    "unlisted", "freelance", "stale", "duplicate", "language_undetected", "country_unknown"
]

# Raise it by 1 with every change that can give an unchanged job another outcome: other values to
# store, or another answer to whether to store it. That is a change to the checks and values in
# this file, to `core/location.py` or the place names it reads, to the language detector's version
# or to the setting `STALE_DAYS`. The next run then checks every job again, stored or rejected. A
# change to `content_hash` needs no new version: a new hash has the same effect.
RULES_VERSION = 1

# Whole words; a trailing `*` also matches any ending
FREELANCE_KEYWORDS = (
    "freelance",
    "freelancer",
    "freiberuf*",
    "autónomo",
    "autonomo",
    "indépendant",
    "gig",
)

DESCRIPTION_MAX_CHARS = 4000
_DETECTION_CHARS = 3000
_MAX_CUT_BACK = 100  # Chinese and Japanese have no spaces to cut at

_ASHBY_TYPES: dict[str, EmploymentType] = {
    "FullTime": "full_time",
    "PartTime": "part_time",
    "Intern": "intern",
    "Contract": "contract",
    "Temporary": "temporary",
}
_LEGAL_SUFFIXES = frozenset({"gmbh", "inc", "ltd", "llc", "ag", "sa", "sas", "bv"})
_HYPHENS = re.compile("[-\u2010\u2011]")


@dataclass(frozen=True, slots=True)
class Accept:
    """A job to store."""

    job: NewJob


@dataclass(frozen=True, slots=True)
class Reject:
    """A job to drop."""

    reason: RejectReason


@dataclass(frozen=True, slots=True)
class DuplicateKey:
    """What two boards' postings of one job have in common; built by `duplicate_key`."""

    company: str
    title: str
    location: str


@dataclass(frozen=True, slots=True)
class RejectedJob:
    """A dropped job and why."""

    job: RawJob
    reason: RejectReason


@dataclass(frozen=True, slots=True)
class BoardChecks:
    """The outcome of checking one board's jobs."""

    accepted: list[NewJob]
    rejected: list[RejectedJob]
    skipped: int  # rejected earlier and unchanged since

    @property
    def rejections_by_reason(self) -> Counter[RejectReason]:
        return Counter(rejection.reason for rejection in self.rejected)


class JobChecker:
    """Holds what the checks need; build one and reuse it."""

    def __init__(
        self,
        parser: LocationParser,
        detector: LanguageDetector,
        *,
        stale_days: int,
        freelance_keywords: Iterable[str] = FREELANCE_KEYWORDS,
    ) -> None:
        self.rules_version = RULES_VERSION
        self._parser = parser
        self._detector = detector
        self._max_age = timedelta(days=stale_days)
        self._freelance = _keyword_pattern(freelance_keywords)
        # In order of preference, for a title that names several
        self._title_types: tuple[tuple[EmploymentType, re.Pattern[str]], ...] = (
            ("intern", _keyword_pattern(("intern", "internship", "praktikum", "werkstudent*"))),
            ("part_time", _keyword_pattern(("part time", "teilzeit"))),
            ("contract", _keyword_pattern(("contract",))),
            ("temporary", _keyword_pattern(("temporary",))),
        )

    def check(
        self,
        raw: RawJob,
        *,
        board_id: int,
        company_name: str,
        now: datetime,
        first_seen_at: datetime | None,
        other_board_keys: Container[DuplicateKey],
    ) -> Accept | Reject:
        """Check one job. `other_board_keys` are those of the jobs stored from other boards.

        Raises ValueError if the job was fetched without its description.
        """
        if raw.description is None:
            raise ValueError(f"Job {raw.external_id} was fetched without its description")
        if not raw.is_listed:
            return Reject("unlisted")
        if self._freelance.search(_words(raw.title)):
            return Reject("freelance")
        if now - _effective_date(raw, first_seen_at or now) > self._max_age:
            return Reject("stale")
        key = duplicate_key(company_name, raw.title, raw.location_text)
        if key in other_board_keys:
            return Reject("duplicate")
        language = self._detect_language(raw.title, raw.description)
        if language is None:
            return Reject("language_undetected")
        location = self._parser.parse(raw)
        if (
            location.work_mode != "remote"
            and not location.country_codes
            and not self._parser.names_city(raw.location_text)
        ):
            return Reject("country_unknown")
        return Accept(
            NewJob(
                board_id=board_id,
                external_id=raw.external_id,
                url=raw.url,
                apply_url=raw.apply_url,
                title=raw.title,
                title_norm=key.title,
                company_name=company_name,
                company_name_norm=key.company,
                location_text=raw.location_text,
                work_mode=location.work_mode,
                country_codes=location.country_codes,
                remote_countries=location.remote_countries,
                employment_type=self._employment_type(raw),
                language=language,
                source_posted_at=raw.source_posted_at,
                description_short=_shorten(raw.description),
                content_hash=content_hash(raw, company_name),
                rules_version=self.rules_version,
            )
        )

    def check_board(
        self,
        raws: Iterable[RawJob],
        *,
        board_id: int,
        company_name: str,
        now: datetime,
        first_seen: Mapping[str, datetime],
        other_board_keys: Container[DuplicateKey],
        earlier_rejections: Mapping[str, Rejection],
    ) -> BoardChecks:
        """Check a board's jobs, except those rejected earlier and unchanged since.

        A duplicate is always checked again, and so is every job after the rules changed.
        `first_seen` and `earlier_rejections` are by external ID. Record each rejection
        with the job's `source_date` and `content_hash` and the checker's `rules_version`,
        or the job is checked again next time.
        """
        accepted: list[NewJob] = []
        rejected: list[RejectedJob] = []
        skipped = 0
        for raw in raws:
            if self._still_rejected(raw, company_name, earlier_rejections.get(raw.external_id)):
                skipped += 1
                continue
            result = self.check(
                raw,
                board_id=board_id,
                company_name=company_name,
                now=now,
                first_seen_at=first_seen.get(raw.external_id),
                other_board_keys=other_board_keys,
            )
            if isinstance(result, Accept):
                accepted.append(result.job)
            else:
                rejected.append(RejectedJob(raw, result.reason))
        return BoardChecks(accepted, rejected, skipped)

    def is_current(self, raw: RawJob, company_name: str, stored: StoredPosting) -> bool:
        """Whether checking the stored job again would change nothing but its dates."""
        return stored.rules_version == self.rules_version and stored.content_hash == content_hash(
            raw, company_name
        )

    def _still_rejected(self, raw: RawJob, company_name: str, earlier: Rejection | None) -> bool:
        """Whether the earlier rejection is known to still hold, so that the job can be skipped."""
        if earlier is None or earlier.reason == "duplicate":  # the other copy may be gone
            return False
        date = source_date(raw)
        return (
            earlier.rules_version == self.rules_version
            and date is not None
            and earlier.source_updated_at == date
            # Ashby keeps the date when a job is edited or listed
            and earlier.content_hash == content_hash(raw, company_name)
        )

    def _employment_type(self, raw: RawJob) -> EmploymentType:
        if raw.employment_type is not None:
            return _ASHBY_TYPES.get(raw.employment_type, "unknown")
        title = _words(raw.title)
        for employment_type, pattern in self._title_types:
            if pattern.search(title):
                return employment_type
        return "unknown"

    def _detect_language(self, title: str, description: str) -> str | None:
        """Return the ISO 639-1 code in lower case, or None if no language is recognized."""
        text = f"{title}\n{description[:_DETECTION_CHARS]}"
        language = self._detector.detect_language_of(text)
        return language.iso_code_639_1.name.lower() if language else None


def build_detector() -> LanguageDetector:
    """Build a detector of all languages; share one per process."""
    return LanguageDetectorBuilder.from_all_languages().with_preloaded_language_models().build()


def duplicate_key(company_name: str, title: str, location_text: str) -> DuplicateKey:
    """The key of a fetched or a stored job."""
    return DuplicateKey(
        _normalize_company(company_name), _normalize(title), _normalize(location_text)
    )


def content_hash(raw: RawJob, company_name: str) -> str:
    """Hash everything that affects the stored job or its checks, except the dates.

    A job that was only republished must not be embedded again.
    """
    values = dataclasses.asdict(raw) | {"company_name": company_name}
    del values["source_posted_at"], values["source_updated_at"]
    if not raw.office_names:
        del values["office_names"]  # so that jobs without them keep the hash they had before
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()


def source_date(raw: RawJob) -> datetime | None:
    """The date to record with a rejection, to tell later whether the job has changed."""
    return raw.source_updated_at or raw.source_posted_at


def _effective_date(raw: RawJob, first_seen_at: datetime) -> datetime:
    """The same date as the column `jobs.effective_posted_at`."""
    return min(raw.source_posted_at or first_seen_at, first_seen_at)


def _normalize(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text.casefold()).split())


def _normalize_company(name: str) -> str:
    """Normalize a company name and strip its legal suffixes, but never the whole name."""
    name = _normalize(name.replace(",", ", "))  # `Acme,Inc.` is `Acme, Inc.`
    while True:
        rest, _, last = name.rpartition(" ")
        rest = rest.rstrip(" ,")
        if not rest or last.replace(".", "").strip(",") not in _LEGAL_SUFFIXES:
            return name
        name = rest


def _words(text: str) -> str:
    """Normalize a text for keyword matching: `part-time` and `part time` are the same."""
    return _normalize(_HYPHENS.sub(" ", text))


def _keyword_pattern(keywords: Iterable[str]) -> re.Pattern[str]:
    parts = []
    for keyword in keywords:
        word = _words(keyword.removesuffix("*"))
        if word:
            parts.append(re.escape(word) + ("" if keyword.endswith("*") else r"(?!\w)"))
    # Without keywords, a pattern that never matches: an empty one matches everything
    return re.compile(rf"(?<!\w)(?:{'|'.join(parts)})" if parts else r"(?!)")


def _shorten(description: str) -> str:
    """Cut a description to the stored length, between two words if there is a gap near it."""
    text = description.strip()
    if len(text) <= DESCRIPTION_MAX_CHARS:
        return text
    # One character more shows whether the last word is complete
    head = re.sub(rf"\s\S{{0,{_MAX_CUT_BACK}}}\Z", "", text[: DESCRIPTION_MAX_CHARS + 1])
    return head[:DESCRIPTION_MAX_CHARS].rstrip()
