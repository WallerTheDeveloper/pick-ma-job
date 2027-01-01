"""`SearchService` with `JobsRepo` against a real database."""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import asyncpg
import pytest

from core.models import Candidate, SearchProfile
from repositories.boards import Board
from repositories.jobs import JobsRepo, NewJob
from services.search import SearchService
from tests.search.conftest import FakeEmbedder, vector

AddJob = Callable[..., Awaitable[UUID]]
Search = Callable[..., Awaitable[list[Candidate]]]

POSTED_AT = datetime(2026, 1, 10, 12, tzinfo=UTC)
DAY = timedelta(days=1)


@pytest.fixture
def add_job(conn: asyncpg.Connection, board: Board) -> AddJob:
    """Store an English on-site job in Germany, with the given changes."""

    async def add(**changes: Any) -> UUID:
        values: dict[str, Any] = {
            "board_id": board.id,
            "external_id": uuid4().hex,
            "url": "https://example.com/jobs/42",
            "apply_url": None,
            "title": "Cook",
            "title_norm": "cook",
            "company_name": "Acme GmbH",
            "company_name_norm": "acme",
            "location_text": "Berlin",
            "work_mode": "onsite",
            "country_codes": ("DE",),
            "remote_countries": None,
            "employment_type": "full_time",
            "language": "en",
            "source_posted_at": POSTED_AT,
            "description_short": "Cook things.",
            "content_hash": "hash",
        }
        return await JobsRepo(conn).upsert(NewJob(**values | changes))

    return add


@pytest.fixture
def search(
    conn: asyncpg.Connection, embedder: FakeEmbedder, country_codes: frozenset[str]
) -> Search:
    """Search for a resident of Germany who may work there and speaks English."""
    service = SearchService(JobsRepo(conn), embedder, country_codes, default_limit=30, max_limit=50)

    async def run(**changes: Any) -> list[Candidate]:
        values: dict[str, Any] = {
            "languages": ("en",),
            "work_rights_countries": ("DE",),
            "residence_country": "DE",
        }
        return await service.search(SearchProfile(**values | changes))

    return run


def ids(candidates: list[Candidate]) -> list[UUID]:
    return [candidate.job_id for candidate in candidates]


def remote(*countries: str) -> dict[str, Any]:
    """The values of a remote job; without countries, it doesn't state any."""
    return {"work_mode": "remote", "country_codes": (), "remote_countries": countries or None}


async def test_every_value_of_a_candidate(add_job: AddJob, search: Search) -> None:
    job_id = await add_job(
        country_codes=("AT", "DE"),
        work_mode="hybrid",
        # Already the 11th in Berlin
        source_posted_at=datetime(2026, 1, 10, 23, 30, tzinfo=UTC),
        description_short="ä" * 601,
    )
    assert await search() == [
        Candidate(
            job_id=job_id,
            title="Cook",
            company="Acme GmbH",
            location_text="Berlin",
            work_mode="hybrid",
            country_codes=("AT", "DE"),
            remote_countries=None,
            remote_check_needed=False,
            country_check_needed=False,
            employment_type="full_time",
            posted_date=datetime(2026, 1, 10).date(),
            language="en",
            snippet="ä" * 600,
            url="https://example.com/jobs/42",
            similarity=None,
        )
    ]


async def test_posted_date_is_in_utc_whatever_the_session(
    conn: asyncpg.Connection, add_job: AddJob, search: Search
) -> None:
    await conn.execute("SET LOCAL TIME ZONE 'Asia/Tokyo'")
    await add_job(source_posted_at=datetime(2026, 1, 10, 23, 30, tzinfo=UTC))
    assert (await search())[0].posted_date == datetime(2026, 1, 10).date()


@pytest.mark.parametrize("work_rights", [("DE",), ("DE", "ES")])
async def test_wrong_language_is_never_returned(
    add_job: AddJob, search: Search, work_rights: tuple[str, ...]
) -> None:
    await add_job(language="es", country_codes=("ES",))
    assert await search(work_rights_countries=work_rights) == []


async def test_any_of_the_languages(add_job: AddJob, search: Search) -> None:
    job_id = await add_job(language="de")
    assert ids(await search(languages=("de", "en"))) == [job_id]


async def test_norwegian(add_job: AddJob, search: Search) -> None:
    stored = {await add_job(language="nb"), await add_job(language="nn")}
    assert set(ids(await search(languages=("no",)))) == stored


@pytest.mark.parametrize("work_mode", ["onsite", "hybrid"])
async def test_work_rights(add_job: AddJob, search: Search, work_mode: str) -> None:
    """Where the user lives, and countries for remote work, don't matter here."""
    await add_job(work_mode=work_mode, country_codes=("FR",), remote_countries=("*",))
    both = await add_job(work_mode=work_mode, country_codes=("FR", "AT"))
    assert ids(await search(work_rights_countries=("AT",), residence_country="FR")) == [both]


@pytest.mark.parametrize(
    ("countries", "found", "check_needed"),
    [
        (("US",), False, None),
        (("AT", "DE"), True, False),
        (("*",), True, False),
        ((), True, True),
    ],
)
async def test_remote(
    add_job: AddJob,
    search: Search,
    countries: tuple[str, ...],
    found: bool,
    check_needed: bool | None,
) -> None:
    """The residence counts, not the work rights."""
    await add_job(**remote(*countries))
    result = await search(work_rights_countries=("US",), residence_country="DE")
    assert [job.remote_check_needed for job in result] == ([check_needed] if found else [])
    assert [job.remote_countries for job in result] == ([countries or None] if found else [])
    assert not any(job.country_check_needed for job in result)


@pytest.mark.parametrize("work_mode", ["onsite", "hybrid"])
@pytest.mark.parametrize("work_rights", [("DE",), ("US", "FR")])
@pytest.mark.parametrize("preferred", [(), ("AT",)])
async def test_no_country(
    add_job: AddJob,
    search: Search,
    work_mode: str,
    work_rights: tuple[str, ...],
    preferred: tuple[str, ...],
) -> None:
    """The job passes both country filters, and is marked."""
    job_id = await add_job(work_mode=work_mode, country_codes=())
    result = await search(work_rights_countries=work_rights, preferred_countries=preferred)
    assert [(job.job_id, job.country_check_needed) for job in result] == [(job_id, True)]


@pytest.mark.parametrize("work_mode", ["onsite", "hybrid"])
@pytest.mark.parametrize(
    "changes",
    [
        {"languages": ("de",)},
        {"work_modes": ("remote",)},
        {"employment_types": ("intern",)},
        {"blacklist": ("Acme",)},
    ],
)
async def test_no_country_passes_no_other_filter(
    add_job: AddJob, search: Search, work_mode: str, changes: dict[str, Any]
) -> None:
    job_id = await add_job(work_mode=work_mode, country_codes=())
    assert await search(**changes) == []
    assert await search(seen_job_ids=(job_id,)) == []
    assert ids(await search()) == [job_id]


async def test_remote_without_country_is_not_marked(add_job: AddJob, search: Search) -> None:
    """Preferred countries don't hide it, and its residence filter still applies."""
    await add_job(**remote("US"))
    stored = {await add_job(**remote()), await add_job(**remote("DE"))}
    result = await search(preferred_countries=("AT",))
    assert set(ids(result)) == stored
    assert [job.country_check_needed for job in result] == [False, False]


async def test_blacklist_and_seen(add_job: AddJob, search: Search) -> None:
    await add_job()
    seen = await add_job(company_name="Seen", company_name_norm="seen")
    other = await add_job(company_name="Acme Labs", company_name_norm="acme labs")
    for name in ("acme", "ACME GmbH", "Acme, Inc."):
        assert ids(await search(blacklist=(name,), seen_job_ids=(seen,))) == [other]


async def test_work_modes(add_job: AddJob, search: Search) -> None:
    await add_job()
    hybrid = await add_job(work_mode="hybrid")
    anywhere = await add_job(**remote("*"))
    assert set(ids(await search(work_modes=("hybrid", "remote")))) == {hybrid, anywhere}
    assert len(await search()) == 3


async def test_employment_types(add_job: AddJob, search: Search) -> None:
    await add_job()
    intern = await add_job(employment_type="intern")
    unknown = await add_job(employment_type="unknown")
    assert set(ids(await search(employment_types=("intern",)))) == {intern, unknown}
    assert len(await search()) == 3


async def test_preferred_countries(add_job: AddJob, search: Search) -> None:
    """They don't apply to remote jobs, and give no work rights."""
    await add_job()
    austria = await add_job(country_codes=("AT",), work_mode="hybrid")
    await add_job(country_codes=("CH",))
    anywhere = await add_job(**remote("DE"))
    rights = {"work_rights_countries": ("DE", "AT")}
    assert set(ids(await search(preferred_countries=("AT", "CH"), **rights))) == {austria, anywhere}
    assert len(await search(**rights)) == 3


async def test_limit(add_job: AddJob, search: Search) -> None:
    for _ in range(60):
        await add_job()
    assert len(await search(limit=80)) == 50
    assert len(await search()) == 30
    assert len(await search(limit=2)) == 2


async def test_newest_first_without_text(
    conn: asyncpg.Connection, add_job: AddJob, search: Search, embedder: FakeEmbedder
) -> None:
    old = await add_job(source_posted_at=POSTED_AT - DAY)
    new = await add_job()
    await JobsRepo(conn).set_embeddings({old: vector(1), new: vector(0, 1)})
    result = await search()
    assert ids(result) == [new, old]
    assert [job.similarity for job in result] == [None, None]
    assert embedder.texts == []


async def test_most_similar_first(
    conn: asyncpg.Connection, add_job: AddJob, search: Search
) -> None:
    """Jobs that aren't embedded yet come last, also when they are the newest."""
    waiting = await add_job(source_posted_at=POSTED_AT + 2 * DAY)
    unrelated = await add_job(source_posted_at=POSTED_AT + DAY)
    close = await add_job()
    same_old = await add_job(source_posted_at=POSTED_AT - 2 * DAY)
    same_new = await add_job(source_posted_at=POSTED_AT - DAY)
    violating = await add_job(language="es")
    await JobsRepo(conn).set_embeddings(
        {
            unrelated: vector(0, 1),
            close: vector(0.8, 0.6),
            same_old: vector(1),
            same_new: vector(1),
            violating: vector(1),
        }
    )
    result = await search(target_titles=("Cook",))
    assert ids(result) == [same_new, same_old, close, unrelated, waiting]
    assert [job.similarity for job in result[:4]] == pytest.approx([1, 1, 0.8, 0], abs=1e-3)
    assert result[4].similarity is None
    assert ids(await search(target_titles=("Cook",), limit=1)) == [same_new]
