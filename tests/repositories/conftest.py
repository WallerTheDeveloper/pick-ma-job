"""A migrated throwaway database for the repository tests."""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import urlsplit
from uuid import uuid4

import asyncpg
import pytest
import pytest_asyncio

from db.migrate import run
from repositories.boards import Board, BoardsRepo


@asynccontextmanager
async def throwaway_database() -> AsyncIterator[str]:
    """Create an empty database, yield its URL and drop it afterwards."""
    base_url = os.environ.get("TEST_DATABASE_URL")
    if not base_url:
        pytest.skip("TEST_DATABASE_URL is not set")
    name = f"test_{uuid4().hex}"
    conn = await asyncpg.connect(base_url)
    try:
        await conn.execute(f"CREATE DATABASE {name}")
        try:
            yield urlsplit(base_url)._replace(path=f"/{name}").geturl()
        finally:
            await conn.execute(f"DROP DATABASE {name} WITH (FORCE)")
    finally:
        await conn.close()


@pytest.fixture
async def empty_database_url() -> AsyncIterator[str]:
    """A database of the test's own, without migrations."""
    async with throwaway_database() as url:
        yield url


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def migrated_database_url() -> AsyncIterator[str]:
    """One migrated database for the whole session."""
    async with throwaway_database() as url:
        await run(url)
        yield url


@pytest.fixture
async def conn(migrated_database_url: str) -> AsyncIterator[asyncpg.Connection]:
    """A connection whose changes are rolled back after the test."""
    connection = await asyncpg.connect(migrated_database_url)
    try:
        transaction = connection.transaction()
        await transaction.start()
        yield connection
        await transaction.rollback()
    finally:
        await connection.close()


@pytest.fixture
async def board(conn: asyncpg.Connection) -> Board:
    """A stored board for rows that need one."""
    added = await BoardsRepo(conn).add("greenhouse", "acme", "Acme", "active")
    assert added is not None
    return added
