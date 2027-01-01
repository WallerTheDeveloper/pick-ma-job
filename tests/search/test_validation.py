"""Validation and normalization of a profile, without a database."""

from collections.abc import Sequence
from dataclasses import replace
from typing import Any
from uuid import uuid4

import pytest
from lingua import Language

from core.models import Candidate, SearchProfile
from services.search import LANGUAGE_CODES, InvalidFields, MissingFields, SearchService
from tests.search.conftest import FakeEmbedder

PROFILE = SearchProfile(
    languages=("en",),
    work_rights_countries=("DE",),
    residence_country="DE",
    target_titles=("Cook",),
)


class FakeRepo:
    """Finds nothing and records the searches."""

    def __init__(self) -> None:
        self.searches: list[tuple[SearchProfile, Sequence[float] | None]] = []

    async def search(
        self, profile: SearchProfile, query_vector: Sequence[float] | None
    ) -> list[Candidate]:
        self.searches.append((profile, query_vector))
        return []


@pytest.fixture
def repo() -> FakeRepo:
    return FakeRepo()


@pytest.fixture
def service(repo: FakeRepo, embedder: FakeEmbedder, country_codes: frozenset[str]) -> SearchService:
    return SearchService(repo, embedder, country_codes, default_limit=30, max_limit=50)


async def searched(service: SearchService, repo: FakeRepo, **changes: Any) -> SearchProfile:
    """Search and return the profile that reached the repository."""
    await service.search(replace(PROFILE, **changes))
    return repo.searches[-1][0]


@pytest.mark.parametrize(
    ("changes", "fields"),
    [
        ({"languages": ()}, ["languages"]),
        ({"work_rights_countries": ("", " ")}, ["work_rights_countries"]),
        ({"residence_country": None}, ["residence_country"]),
        ({"residence_country": " "}, ["residence_country"]),
        ({"residence_country": None, "limit": 0}, ["residence_country"]),
        (
            {"languages": (), "work_rights_countries": (), "residence_country": ""},
            ["languages", "work_rights_countries", "residence_country"],
        ),
    ],
)
async def test_missing_fields(
    service: SearchService,
    repo: FakeRepo,
    embedder: FakeEmbedder,
    changes: dict[str, Any],
    fields: list[str],
) -> None:
    with pytest.raises(MissingFields) as error:
        await service.search(replace(PROFILE, **changes))
    assert error.value.fields == fields
    assert repo.searches == embedder.texts == []


@pytest.mark.parametrize(
    ("changes", "fields"),
    [
        ({"languages": ("en", "xx")}, ["languages"]),
        ({"languages": ("en",) * 51}, ["languages"]),
        ({"work_rights_countries": ("UK",)}, ["work_rights_countries"]),
        ({"work_rights_countries": ("DE",) * 51}, ["work_rights_countries"]),
        ({"residence_country": "AN"}, ["residence_country"]),
        ({"target_titles": ("Cook",) * 51}, ["target_titles"]),
        ({"target_titles": ("Cook", "a" * 201)}, ["target_titles"]),
        ({"seniority": "a" * 101}, ["seniority"]),
        ({"cv_summary": "a" * 2001}, ["cv_summary"]),
        ({"work_modes": ("office",)}, ["work_modes"]),
        ({"work_modes": ("remote",) * 51}, ["work_modes"]),
        ({"preferred_countries": ("XX",)}, ["preferred_countries"]),
        ({"preferred_countries": ("DE",) * 51}, ["preferred_countries"]),
        ({"employment_types": ("freelance",)}, ["employment_types"]),
        ({"employment_types": ("intern",) * 51}, ["employment_types"]),
        ({"blacklist": ("Acme",) * 51}, ["blacklist"]),
        ({"blacklist": ("Acme", "a" * 201)}, ["blacklist"]),
        ({"seen_job_ids": (uuid4(),) * 2001}, ["seen_job_ids"]),
        ({"limit": 0}, ["limit"]),
        ({"limit": -1, "languages": ("xx",)}, ["languages", "limit"]),
    ],
)
async def test_invalid_fields(
    service: SearchService,
    repo: FakeRepo,
    embedder: FakeEmbedder,
    changes: dict[str, Any],
    fields: list[str],
) -> None:
    with pytest.raises(InvalidFields) as error:
        await service.search(replace(PROFILE, **changes))
    assert error.value.fields == fields
    assert repo.searches == embedder.texts == []


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("languages", ("en\0",)),
        ("work_rights_countries", ("DE\0",)),
        ("residence_country", "DE\0"),
        ("target_titles", ("Cook", "Ch\0ef")),
        ("seniority", "Senior\0"),
        ("cv_summary", "\0Ten years."),
        ("work_modes", ("remote\0",)),
        ("preferred_countries", ("DE\0",)),
        ("employment_types", ("intern\0",)),
        ("blacklist", ("Acme", "\0")),
    ],
)
async def test_nul_characters_are_invalid(
    service: SearchService,
    repo: FakeRepo,
    embedder: FakeEmbedder,
    field: str,
    value: str | tuple[str, ...],
) -> None:
    with pytest.raises(InvalidFields) as error:
        await service.search(replace(PROFILE, **{field: value}))
    assert error.value.fields == [field]
    assert repo.searches == embedder.texts == []


async def test_error_does_not_echo_the_values(service: SearchService) -> None:
    secret = "Secret" * 50
    with pytest.raises(InvalidFields) as error:
        await service.search(
            replace(PROFILE, target_titles=(secret,), seniority=secret, blacklist=(secret,))
        )
    assert str(error.value) == "Invalid fields: target_titles, seniority, blacklist"


async def test_maximums_are_accepted(service: SearchService, repo: FakeRepo) -> None:
    """Blank items and surrounding spaces don't count."""
    profile = await searched(
        service,
        repo,
        target_titles=(f" {'a' * 200} ",) * 50 + ("", " "),
        seniority=f" {'a' * 100} ",
        blacklist=(f" {'a' * 200} ",) * 50,
        seen_job_ids=(uuid4(),) * 2000,
        cv_summary="a" * 2000,
        limit=1,
    )
    assert len(profile.target_titles) == 50
    assert profile.limit == 1


async def test_values_are_normalized(service: SearchService, repo: FakeRepo) -> None:
    profile = await searched(
        service,
        repo,
        languages=(" EN ", ""),
        work_rights_countries=("de", " at"),
        residence_country=" de ",
        work_modes=("Remote",),
        preferred_countries=("at",),
        employment_types=("FULL_TIME",),
        blacklist=("ACME  GmbH", " "),
    )
    assert profile.languages == ("en",)
    assert profile.work_rights_countries == ("DE", "AT")
    assert profile.residence_country == "DE"
    assert profile.work_modes == ("remote",)
    assert profile.preferred_countries == ("AT",)
    assert profile.employment_types == ("full_time",)
    assert profile.blacklist == ("acme",)


async def test_norwegian_covers_both_written_forms(service: SearchService, repo: FakeRepo) -> None:
    assert set((await searched(service, repo, languages=("no",))).languages) == {"no", "nb", "nn"}
    assert (await searched(service, repo, languages=("nb",))).languages == ("nb",)


@pytest.mark.parametrize(("limit", "expected"), [(None, 30), (7, 7), (50, 50), (80, 50)])
async def test_limit(
    service: SearchService, repo: FakeRepo, limit: int | None, expected: int
) -> None:
    assert (await searched(service, repo, limit=limit)).limit == expected


async def test_query_text(service: SearchService, repo: FakeRepo, embedder: FakeEmbedder) -> None:
    await searched(
        service, repo, target_titles=("Cook", "Chef"), seniority="Senior", cv_summary=" Ten years. "
    )
    await searched(service, repo, target_titles=(), seniority="Senior")
    assert embedder.texts == ["Cook, Chef | Senior | Ten years.", "Senior"]
    assert all(vector is not None for _, vector in repo.searches)


async def test_no_text_is_not_embedded(
    service: SearchService, repo: FakeRepo, embedder: FakeEmbedder
) -> None:
    await searched(service, repo, target_titles=(" ",), seniority=" ", cv_summary="")
    assert embedder.texts == []
    assert repo.searches[0][1] is None


def test_country_codes(country_codes: frozenset[str]) -> None:
    assert {"DE", "GB", "NA", "US"} <= country_codes
    assert not {"AN", "CS", "UK"} & country_codes
    assert all(len(code) == 2 and code.isalpha() for code in country_codes)


def test_language_codes() -> None:
    assert len(LANGUAGE_CODES) == 183
    detected = {language.iso_code_639_1.name.lower() for language in Language.all()}
    assert detected <= LANGUAGE_CODES
