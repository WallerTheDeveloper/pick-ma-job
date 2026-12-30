"""The pipeline tests' fake board APIs and database, with a cleanup on them."""

from collections.abc import AsyncIterator, Awaitable, Callable

import pytest

from services.cleanup import CleanupCounts, CleanupService
from sources.http import SourceClient
from sources.robots import RobotsClient
from tests.pipeline.conftest import (
    Pipeline,
    apis,
    checker,
    clock,
    database_url,
    empty_database_url,
    pipeline,
)
from tests.sources.conftest import USER_AGENT

__all__ = ["apis", "checker", "clock", "database_url", "empty_database_url", "pipeline"]

Cleanup = Callable[[], Awaitable[CleanupCounts]]


@pytest.fixture
async def cleanup(pipeline: Pipeline) -> AsyncIterator[Cleanup]:
    """Does one cleanup of the pipeline's database."""
    clock = pipeline.clock
    async with SourceClient(USER_AGENT, 1.0, clock=clock, sleep=clock.sleep) as http:
        client = RobotsClient(http, USER_AGENT)
        yield lambda: CleanupService(pipeline.pool, client, stale_days=60).run()
