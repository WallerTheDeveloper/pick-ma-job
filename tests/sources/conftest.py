"""A fake clock, and the clients built on it."""

import asyncio
from collections.abc import AsyncIterator

import pytest

from sources.http import SourceClient
from sources.robots import RobotsClient

USER_AGENT = "TestBot/1.0 (+https://example.test)"


class FakeClock:
    """Time that passes only when someone sleeps."""

    def __init__(self) -> None:
        self.now = 100.0
        self.oversleep = 0.0

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        wake_at = self.now + seconds + self.oversleep
        await asyncio.sleep(0)  # let other tasks run, as a real sleep does
        self.now = max(self.now, wake_at)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
async def http(clock: FakeClock) -> AsyncIterator[SourceClient]:
    async with SourceClient(USER_AGENT, 1.0, clock=clock, sleep=clock.sleep) as client:
        yield client


@pytest.fixture
def client(http: SourceClient) -> RobotsClient:
    return RobotsClient(http, USER_AGENT)
