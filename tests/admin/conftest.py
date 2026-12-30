"""The admin API on a migrated database of each test's own, with a fake pipeline process."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable

import asyncpg
import httpx
import pytest

from core.settings import Settings
from db.migrate import run
from main import create_app
from repositories.boards import Board, BoardsRepo
from repositories.runs import RunsRepo
from services.admin import AdminService
from tests.repositories.conftest import empty_database_url
from tests.search.test_search import add_job

__all__ = ["add_job", "empty_database_url"]

BASE_URL = "https://pickmajob.cc"
CAP = 1000


class FakeProcess:
    def __init__(self) -> None:
        self.exit_code: int | None = None

    def poll(self) -> int | None:
        return self.exit_code


class FakeSpawn:
    """Notes the runs whose process is started; with an `error`, raises it instead."""

    def __init__(self) -> None:
        self.run_ids: list[int] = []
        self.processes: list[FakeProcess] = []
        self.error: OSError | None = None

    def __call__(self, run_id: int) -> FakeProcess:
        if self.error:
            raise self.error
        self.run_ids.append(run_id)
        self.processes.append(FakeProcess())
        return self.processes[-1]


@pytest.fixture
async def database_url(empty_database_url: str) -> str:
    await run(empty_database_url)
    return empty_database_url


@pytest.fixture
async def pool(database_url: str) -> AsyncIterator[asyncpg.Pool]:
    async with asyncpg.create_pool(database_url, min_size=1, max_size=5) as pool:
        yield pool


@pytest.fixture
def conn(pool: asyncpg.Pool) -> asyncpg.Pool:
    """What `add_job` stores its jobs with."""
    return pool


@pytest.fixture
async def board(pool: asyncpg.Pool) -> Board:
    added = await BoardsRepo(pool).add("greenhouse", "acme", "Acme", "active")
    assert added is not None
    return added


@pytest.fixture
def runs(pool: asyncpg.Pool) -> RunsRepo:
    return RunsRepo(pool)


@pytest.fixture
def spawn() -> FakeSpawn:
    return FakeSpawn()


@pytest.fixture
async def admin(pool: asyncpg.Pool, spawn: FakeSpawn) -> AsyncIterator[AdminService]:
    service = AdminService(pool, corpus_cap=CAP, spawn=spawn, watch_interval=0.01, exit_timeout=0.5)
    yield service
    await service.close()


@pytest.fixture
async def client(database_url: str, admin: AdminService) -> AsyncIterator[httpx.AsyncClient]:
    """Sends no Origin by itself. The lifespan doesn't run: its objects are put in place here."""
    app = create_app()
    app.state.settings = Settings(
        _env_file=None, database_url=database_url, public_base_url=BASE_URL
    )
    app.state.admin_service = admin
    transport = httpx.ASGITransport(app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        yield client


async def eventually(condition: Callable[[], Awaitable[bool]], seconds: float = 30) -> None:
    async with asyncio.timeout(seconds):
        while not await condition():
            await asyncio.sleep(0.02)
