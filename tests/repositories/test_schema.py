"""The migrations and the schema they create."""

import os
import subprocess
import sys
from pathlib import Path

import asyncpg
import pytest

from db import migrate
from repositories.boards import Board

ROOT = Path(__file__).parent.parent.parent
FILES = [
    "000_extensions.sql",
    "001_boards.sql",
    "002_jobs.sql",
    "003_ingest_rejections.sql",
    "004_pipeline_runs.sql",
    "005_rules_version.sql",
]
# A trailing ? marks a nullable column.
COLUMNS = {
    "boards": "id ats slug company_name? status source last_fetch_at? last_success_at? "
    "last_http_status? consecutive_failures created_at",
    "jobs": "id board_id external_id url apply_url? title title_norm company_name "
    "company_name_norm location_text work_mode country_codes remote_countries? employment_type "
    "language source_posted_at? first_seen_at last_seen_at effective_posted_at "
    "description_short content_hash embedding? updated_at rules_version?",
    "ingest_rejections": "board_id external_id url reason source_updated_at? rejected_at "
    "content_hash? rules_version?",
    "pipeline_runs": "id kind status started_at? finished_at? counts error?",
}
VALUE_SETS = [
    ("boards", "ats", ["greenhouse", "ashby"]),
    ("boards", "status", ["active", "unverified", "rejected"]),
    ("boards", "source", ["common_crawl"]),
    ("jobs", "work_mode", ["onsite", "hybrid", "remote"]),
    (
        "jobs",
        "employment_type",
        ["full_time", "part_time", "intern", "contract", "temporary", "unknown"],
    ),
    ("pipeline_runs", "kind", ["manual", "cleanup"]),
    ("pipeline_runs", "status", ["queued", "running", "done", "failed"]),
]


def run_python(database_url: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, *args],
        cwd=ROOT,
        env={**os.environ, "DATABASE_URL": database_url},
        capture_output=True,
        text=True,
        timeout=60,
    )


async def snapshot(database_url: str) -> tuple[list[asyncpg.Record], list[asyncpg.Record]]:
    """The applied migrations and every relation in the public schema."""
    conn = await asyncpg.connect(database_url)
    try:
        return (
            await conn.fetch("SELECT * FROM schema_migrations ORDER BY filename"),
            await conn.fetch(
                "SELECT oid, relname, relkind::text FROM pg_class"
                " WHERE relnamespace = 'public'::regnamespace ORDER BY oid"
            ),
        )
    finally:
        await conn.close()


@pytest.fixture
async def rows(conn: asyncpg.Connection, board: Board) -> None:
    """One row in each table with a value set; `board` makes the one in `boards`."""
    await conn.execute(
        """
        INSERT INTO jobs (board_id, external_id, url, title, title_norm, company_name,
                          company_name_norm, location_text, work_mode, country_codes,
                          employment_type, language, description_short, content_hash)
        VALUES ($1, '1', 'u', 't', 't', 'c', 'c', 'l', 'remote', '{}', 'unknown', 'en', 'd', 'h')
        """,
        board.id,
    )
    await conn.execute("INSERT INTO pipeline_runs (kind, status) VALUES ('manual', 'queued')")


async def test_script_migrates_once(empty_database_url: str) -> None:
    first = run_python(empty_database_url, "db/migrate.py")
    assert first.returncode == 0, first.stderr
    applied, relations = await snapshot(empty_database_url)
    assert [row["filename"] for row in applied] == FILES
    tables = {row["relname"] for row in relations if row["relkind"] == "r"}
    assert tables == {*COLUMNS, "schema_migrations"}

    second = run_python(empty_database_url, "db/migrate.py")
    assert second.returncode == 0, second.stderr
    assert await snapshot(empty_database_url) == (applied, relations)


async def test_old_pgvector_stops_at_the_extension(
    empty_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    conn = await asyncpg.connect(empty_database_url)
    try:
        installed = await conn.fetchval(
            "SELECT default_version FROM pg_available_extensions WHERE name = 'vector'"
        )
        with monkeypatch.context() as patch:
            patch.setattr(migrate, "MIN_PGVECTOR", (999, 0, 0))
            with pytest.raises(migrate.PgvectorTooOldError) as error:
                await migrate.run(empty_database_url)
        assert installed in str(error.value)
        assert "999.0.0" in str(error.value)
        assert await conn.fetch("SELECT 1 FROM pg_extension WHERE extname = 'vector'") == []
        assert await conn.fetch("SELECT filename FROM schema_migrations") == []

        # With a new enough version, the same database migrates.
        await migrate.run(empty_database_url)
        assert await conn.fetchval("SELECT count(*) FROM schema_migrations") == len(FILES)
    finally:
        await conn.close()


async def test_old_pgvector_fails_the_script_without_a_traceback(empty_database_url: str) -> None:
    code = "from db import migrate; migrate.MIN_PGVECTOR = (999, 0, 0); migrate.main()"
    result = run_python(empty_database_url, "-c", code)
    assert result.returncode == 1
    assert "999.0.0 or later is required" in result.stderr
    assert "Traceback" not in result.stderr


async def test_columns(conn: asyncpg.Connection) -> None:
    """Exactly the planned columns: none for a user, none for search arguments."""
    records = await conn.fetch(
        """
        SELECT table_name, column_name, is_nullable FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name <> 'schema_migrations'
        ORDER BY table_name, ordinal_position
        """
    )
    columns: dict[str, list[str]] = {}
    for table, column, nullable in records:
        columns.setdefault(table, []).append(column + ("?" if nullable == "YES" else ""))
    assert columns == {table: names.split() for table, names in COLUMNS.items()}


async def test_no_user_id_column(conn: asyncpg.Connection) -> None:
    query = "SELECT table_name FROM information_schema.columns WHERE column_name = 'user_id'"
    assert await conn.fetch(query) == []


async def test_embedding_type(conn: asyncpg.Connection) -> None:
    query = """
        SELECT format_type(atttypid, atttypmod) FROM pg_attribute
        WHERE attrelid = 'jobs'::regclass AND attname = 'embedding'
    """
    assert await conn.fetchval(query) == "halfvec(384)"


async def test_job_indexes(conn: asyncpg.Connection) -> None:
    """The planned indexes and no vector index."""
    records = await conn.fetch("SELECT indexdef FROM pg_indexes WHERE tablename = 'jobs'")
    assert sorted(row["indexdef"].split(" USING ")[1] for row in records) == [
        "btree (board_id, external_id)",
        "btree (company_name_norm)",
        "btree (effective_posted_at)",
        "btree (id)",
        "btree (language)",
        "btree (work_mode)",
        "gin (country_codes)",
        "gin (remote_countries)",
    ]


@pytest.mark.usefixtures("rows")
@pytest.mark.parametrize(
    ("table", "column", "values"), VALUE_SETS, ids=[f"{t}.{c}" for t, c, _ in VALUE_SETS]
)
async def test_value_sets(
    conn: asyncpg.Connection, table: str, column: str, values: list[str]
) -> None:
    update = f"UPDATE {table} SET {column} = $1"
    for value in values:
        assert await conn.execute(update, value) == "UPDATE 1"
    with pytest.raises(asyncpg.CheckViolationError):
        await conn.execute(update, "other")


@pytest.mark.usefixtures("rows")
async def test_description_limit(conn: asyncpg.Connection) -> None:
    update = "UPDATE jobs SET description_short = $1"
    # Two bytes each: the limit counts characters.
    assert await conn.execute(update, "é" * 4000) == "UPDATE 1"
    with pytest.raises(asyncpg.CheckViolationError):
        await conn.execute(update, "é" * 4001)
