"""The pipeline tests' fake board APIs and database, with a cleanup on them."""

from collections.abc import AsyncIterator, Awaitable, Callable

import asyncpg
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
async def cleanup(pipeline: Pipeline, database_url: str) -> AsyncIterator[Cleanup]:
    """Does one cleanup of the pipeline's database, on a pool like the command's."""
    clock = pipeline.clock
    async with (
        asyncpg.create_pool(database_url, min_size=1, max_size=2) as pool,
        SourceClient(USER_AGENT, 1.0, clock=clock, sleep=clock.sleep) as http,
    ):
        # A client per cleanup, as in production: it keeps what it read in robots.txt.
        yield lambda: CleanupService(pool, RobotsClient(http, USER_AGENT), stale_days=60).run()
