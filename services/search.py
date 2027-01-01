"""Finds the jobs that fit a user: hard filters first, then similarity."""

import dataclasses
from collections.abc import Collection, Iterable
from pathlib import Path
from typing import get_args

from core.checks import duplicate_key
from core.embedding import Embedder
from core.models import Candidate, EmploymentType, SearchProfile, WorkMode
from repositories.jobs import JobsRepo

MAX_LIST_ITEMS = 50
MAX_SEEN_JOB_IDS = 2000
MAX_SENIORITY_CHARS = 100
MAX_TITLE_CHARS = 200
MAX_COMPANY_CHARS = 200
MAX_SUMMARY_CHARS = 2000

# All of ISO 639-1, not only what the language detection knows: a language without jobs is
# not a mistake of the user's.
LANGUAGE_CODES = frozenset(
    "aa ab ae af ak am an ar as av ay az ba be bg bi bm bn bo br bs ca ce ch co cr cs cu cv cy "
    "da de dv dz ee el en eo es et eu fa ff fi fj fo fr fy ga gd gl gn gu gv ha he hi ho hr ht "
    "hu hy hz ia id ie ig ii ik io is it iu ja jv ka kg ki kj kk kl km kn ko kr ks ku kv kw ky "
    "la lb lg li ln lo lt lu lv mg mh mi mk ml mn mr ms mt my na nb nd ne ng nl nn no nr nv ny "
    "oc oj om or os pa pi pl ps pt qu rm rn ro ru rw sa sc sd se sg si sk sl sm sn so sq sr ss "
    "st su sv sw ta te tg th ti tk tl tn to tr ts tt tw ty ug uk ur uz ve vi vo wa wo xh yi yo "
    "za zh zu".split()
)
_NORWEGIAN = ("nb", "nn")  # jobs are stored under these, never under `no`
_DEFUNCT_COUNTRIES = frozenset({"AN", "CS"})  # still listed by GeoNames


class MissingFields(Exception):
    """Required fields of the profile are missing or blank."""

    def __init__(self, fields: list[str]) -> None:
        super().__init__(f"Missing fields: {', '.join(fields)}")
        self.fields = fields


class InvalidFields(Exception):
    """Fields of the profile have an unknown or unusable value or are over their maximum."""

    def __init__(self, fields: list[str]) -> None:
        super().__init__(f"Invalid fields: {', '.join(fields)}")
        self.fields = fields


class SearchService:
    """Checks a profile and searches the stored jobs with it."""

    def __init__(
        self,
        repo: JobsRepo,
        embedder: Embedder,
        country_codes: Collection[str],
        *,
        default_limit: int,
        max_limit: int,
    ) -> None:
        self._repo = repo
        self._embedder = embedder
        self._country_codes = country_codes
        self._default_limit = default_limit
        self._max_limit = max_limit

    async def search(self, profile: SearchProfile) -> list[Candidate]:
        """Return the jobs that pass every hard filter, most similar to the profile first.

        A profile without titles, seniority and summary gets the newest jobs first. Raises
        `MissingFields` or `InvalidFields`, in this order, before anything is searched.
        """
        profile = _clean(profile)
        self._check(profile)
        text = _query_text(profile)
        vector = await self._embedder.embed_query(text) if text else None
        return await self._repo.search(self._prepare(profile), vector)

    def _check(self, profile: SearchProfile) -> None:
        required = ("languages", "work_rights_countries", "residence_country")
        missing = [name for name in required if not getattr(profile, name)]
        if missing:
            raise MissingFields(missing)

        def known(values: Collection[str], allowed: Collection[str]) -> bool:
            return len(values) <= MAX_LIST_ITEMS and all(value in allowed for value in values)

        def texts(values: Collection[str], max_chars: int) -> bool:
            return len(values) <= MAX_LIST_ITEMS and all(text(value, max_chars) for value in values)

        def text(value: str | None, max_chars: int) -> bool:
            # PostgreSQL can't store a NUL character
            return value is None or (len(value) <= max_chars and "\0" not in value)

        valid = {
            "languages": known(profile.languages, LANGUAGE_CODES),
            "work_rights_countries": known(profile.work_rights_countries, self._country_codes),
            "residence_country": profile.residence_country in self._country_codes,
            "target_titles": texts(profile.target_titles, MAX_TITLE_CHARS),
            "seniority": text(profile.seniority, MAX_SENIORITY_CHARS),
            "cv_summary": text(profile.cv_summary, MAX_SUMMARY_CHARS),
            "work_modes": known(profile.work_modes, get_args(WorkMode)),
            "preferred_countries": known(profile.preferred_countries, self._country_codes),
            "employment_types": known(profile.employment_types, get_args(EmploymentType)),
            "blacklist": texts(profile.blacklist, MAX_COMPANY_CHARS),
            "seen_job_ids": len(profile.seen_job_ids) <= MAX_SEEN_JOB_IDS,
            "limit": profile.limit is None or profile.limit >= 1,
        }
        invalid = [name for name, is_valid in valid.items() if not is_valid]
        if invalid:
            raise InvalidFields(invalid)

    def _prepare(self, profile: SearchProfile) -> SearchProfile:
        """Turn a checked profile into the values that the stored jobs are compared with."""
        languages = profile.languages
        limit = self._default_limit if profile.limit is None else profile.limit
        return dataclasses.replace(
            profile,
            languages=(*languages, *_NORWEGIAN) if "no" in languages else languages,
            blacklist=tuple(duplicate_key(name, "", "").company for name in profile.blacklist),
            limit=min(limit, self._max_limit),
        )


def load_country_codes(geonames_dir: Path) -> frozenset[str]:
    """Read the ISO 3166-1 alpha-2 codes of today's countries from `countryInfo.txt`."""
    lines = (geonames_dir / "countryInfo.txt").read_text(encoding="utf-8").splitlines()
    codes = {line.split("\t", 1)[0] for line in lines if line.strip() and not line.startswith("#")}
    return frozenset(codes - _DEFUNCT_COUNTRIES)


def _clean(profile: SearchProfile) -> SearchProfile:
    """Drop blank values and surrounding spaces, and give all codes their stored case."""
    return dataclasses.replace(
        profile,
        languages=_lower(profile.languages),
        work_rights_countries=_upper(profile.work_rights_countries),
        residence_country=(profile.residence_country or "").strip().upper(),
        target_titles=_strip(profile.target_titles),
        seniority=(profile.seniority or "").strip(),
        cv_summary=(profile.cv_summary or "").strip(),
        work_modes=_lower(profile.work_modes),
        preferred_countries=_upper(profile.preferred_countries),
        employment_types=_lower(profile.employment_types),
        blacklist=_strip(profile.blacklist),
    )


def _strip(values: Iterable[str]) -> tuple[str, ...]:
    return tuple(stripped for value in values if (stripped := value.strip()))


def _lower(values: Iterable[str]) -> tuple[str, ...]:
    return tuple(value.lower() for value in _strip(values))


def _upper(values: Iterable[str]) -> tuple[str, ...]:
    return tuple(value.upper() for value in _strip(values))


def _query_text(profile: SearchProfile) -> str:
    """The text to compare jobs with; the summary is last, as a long text is cut at its end."""
    parts = (", ".join(profile.target_titles), profile.seniority, profile.cv_summary)
    return " | ".join(part for part in parts if part)
