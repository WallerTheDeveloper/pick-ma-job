"""The migration runner, against the database in TEST_DATABASE_URL."""

import os
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from uuid import uuid4

import asyncpg
import pytest

from db.migrate import run

SCRIPT = Path(__file__).parent.parent / "db" / "migrate.py"


@pytest.fixture
async def database_url() -> AsyncIterator[str]:
    """A URL whose connections work in a schema that is dropped afterwards."""
    base_url = os.environ.get("TEST_DATABASE_URL")
    if not base_url:
        pytest.skip("TEST_DATABASE_URL is not set")
    schema = f"test_{uuid4().hex}"
    conn = await asyncpg.connect(base_url)
    try:
        await conn.execute(f"CREATE SCHEMA {schema}")
        # asyncpg passes unknown query parameters to the server as settings.
        yield f"{base_url}{'&' if '?' in base_url else '?'}search_path={schema}"
        await conn.execute(f"DROP SCHEMA {schema} CASCADE")
    finally:
        await conn.close()


async def fetch_column(database_url: str, query: str) -> list[object]:
    conn = await asyncpg.connect(database_url)
    try:
        return [row[0] for row in await conn.fetch(query)]
    finally:
        await conn.close()


async def recorded(database_url: str) -> list[object]:
    return await fetch_column(
        database_url, "SELECT filename FROM schema_migrations ORDER BY filename"
    )


def run_script(cwd: Path, database_url: str | None) -> subprocess.CompletedProcess[str]:
    """Run the script as documented, in a folder without a `.env`."""
    env = {k: v for k, v in os.environ.items() if k.upper() != "DATABASE_URL"}
    if database_url is not None:
        env["DATABASE_URL"] = database_url
    return subprocess.run(
        [sys.executable, str(SCRIPT)], cwd=cwd, env=env, capture_output=True, text=True, timeout=60
    )


async def test_no_migrations_creates_an_empty_table(database_url: str, tmp_path: Path) -> None:
    await run(database_url, tmp_path)
    assert await recorded(database_url) == []


async def test_applies_in_filename_order_and_records(database_url: str, tmp_path: Path) -> None:
    # Written out of order; 001 fails unless 000 ran first.
    (tmp_path / "001_insert.sql").write_text("INSERT INTO items VALUES (1);")
    (tmp_path / "000_create.sql").write_text("CREATE TABLE items (id INT);")
    await run(database_url, tmp_path)
    assert await recorded(database_url) == ["000_create.sql", "001_insert.sql"]
    assert await fetch_column(database_url, "SELECT id FROM items") == [1]


async def test_failing_file_rolls_back_alone(database_url: str, tmp_path: Path) -> None:
    (tmp_path / "000_create.sql").write_text("CREATE TABLE items (id INT);")
    (tmp_path / "001_bad.sql").write_text("INSERT INTO items VALUES (1); SELECT * FROM missing;")
    (tmp_path / "002_later.sql").write_text("INSERT INTO items VALUES (2);")
    with pytest.raises(asyncpg.UndefinedTableError):
        await run(database_url, tmp_path)
    assert await recorded(database_url) == ["000_create.sql"]
    assert await fetch_column(database_url, "SELECT id FROM items") == []


async def test_rerun_applies_only_new_files(database_url: str, tmp_path: Path) -> None:
    (tmp_path / "000_create.sql").write_text("CREATE TABLE items (id INT);")
    await run(database_url, tmp_path)
    await run(database_url, tmp_path)
    (tmp_path / "001_insert.sql").write_text("INSERT INTO items VALUES (1);")
    await run(database_url, tmp_path)
    await run(database_url, tmp_path)
    assert await fetch_column(database_url, "SELECT id FROM items") == [1]


async def test_script_exits_zero(database_url: str, tmp_path: Path) -> None:
    result = run_script(tmp_path, database_url)
    assert result.returncode == 0, result.stderr
    assert await fetch_column(database_url, "SELECT to_regclass('schema_migrations')::text") == [
        "schema_migrations"
    ]


def test_script_fails_without_database_url(tmp_path: Path) -> None:
    result = run_script(tmp_path, None)
    assert result.returncode != 0
    assert "database_url" in result.stderr
