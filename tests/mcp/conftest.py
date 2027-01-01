"""An MCP server on a fake repository, and the database fixtures of the search tests."""

from collections.abc import Sequence
from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from starlette.datastructures import State

from core.models import Candidate, SearchProfile
from repositories.jobs import Job
from services.search import SearchService
from tests.search.conftest import (
    FakeEmbedder,
    board,
    conn,
    country_codes,
    embedder,
    migrated_database_url,
)
from tests.search.test_search import add_job

__all__ = ["add_job", "board", "conn", "country_codes", "embedder", "migrated_database_url"]

JOB_ID = UUID("0b6f3f5e-0000-4000-8000-000000000001")
PROFILE = {"languages": ["en"], "work_rights_countries": ["DE"], "residence_country": "DE"}

CANDIDATE = Candidate(
    job_id=JOB_ID,
    title="Köchin",
    company="Acme GmbH",
    location_text="Berlin",
    work_mode="remote",
    country_codes=("DE",),
    remote_countries=None,
    remote_check_needed=True,
    country_check_needed=False,
    employment_type="full_time",
    posted_date=date(2026, 1, 10),
    language="en",
    snippet="Cook",
    url="https://example.com/jobs/42",
    similarity=0.5,
)

POSTED_AT = datetime(2026, 1, 10, 23, 30, tzinfo=UTC)
JOB = Job(
    id=JOB_ID,
    board_id=1,
    external_id="42",
    url="https://example.com/jobs/42",
    apply_url="https://example.com/jobs/42/apply",
    title="Köchin",
    title_norm="kochin",
    company_name="Acme GmbH",
    company_name_norm="acme",
    location_text="Berlin",
    work_mode="remote",
    country_codes=("DE",),
    remote_countries=None,
    employment_type="full_time",
    language="en",
    source_posted_at=POSTED_AT,
    description_short="Cook things.",
    content_hash="hash",
    first_seen_at=POSTED_AT,
    last_seen_at=POSTED_AT,
    effective_posted_at=POSTED_AT,
    updated_at=POSTED_AT,
)
RECORD = {
    "job_id": str(JOB_ID),
    "title": "Köchin",
    "company": "Acme GmbH",
    "location_text": "Berlin",
    "work_mode": "remote",
    "country_codes": ["DE"],
    "remote_countries": None,
    "remote_check_needed": True,
    "country_check_needed": False,
    "employment_type": "full_time",
    "posted_date": "2026-01-10",
    "language": "en",
    "url": "https://example.com/jobs/42",
    "apply_url": "https://example.com/jobs/42/apply",
    "description_short": "Cook things.",
}


class FakeRepo:
    """Has one job, finds it as often as asked, and can be told to crash."""

    def __init__(self) -> None:
        self.profiles: list[SearchProfile] = []
        self.crash_text: str | None = None
        self.job = JOB

    async def search(
        self, profile: SearchProfile, query_vector: Sequence[float] | None
    ) -> list[Candidate]:
        if self.crash_text is not None:
            raise RuntimeError(self.crash_text)
        self.profiles.append(profile)
        return [CANDIDATE] * (profile.limit or 0)

    async def get(self, job_id: UUID) -> Job | None:
        return self.job if job_id == JOB_ID else None


@pytest.fixture
def repo() -> FakeRepo:
    return FakeRepo()


@pytest.fixture
def state(repo: Any, embedder: FakeEmbedder, country_codes: frozenset[str]) -> State:
    """What the lifespan puts on `app.state` for the tools."""
    service = SearchService(repo, embedder, country_codes, default_limit=30, max_limit=50)
    return State({"jobs_repo": repo, "search_service": service})


def text_of(result: Any) -> str:
    """The only content block of a tool result, as text."""
    [block] = result.content
    return block.text


def as_result(body: dict[str, Any]) -> SimpleNamespace:
    """The tool result in a JSON-RPC response, in the shape that the SDK's client returns."""
    result = body["result"]
    return SimpleNamespace(
        content=[SimpleNamespace(**block) for block in result["content"]],
        is_error=result.get("isError", False),
    )
