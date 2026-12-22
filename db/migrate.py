"""Database migration runner.

Applies the unapplied `.sql` files of `db/migrations/` in filename order, each
in its own transaction, and records them in `schema_migrations`.

Usage: python db/migrate.py
"""

import asyncio
import logging
import sys
from pathlib import Path

import asyncpg
from pydantic_settings import BaseSettings, SettingsConfigDict

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
MIN_PGVECTOR = (0, 7, 0)  # the first version with halfvec

logger = logging.getLogger(__name__)


class PgvectorTooOldError(Exception):
    """The database's pgvector extension is older than `MIN_PGVECTOR`."""


class MigrateSettings(BaseSettings):
    """The one setting this script needs.

    `python db/migrate.py` puts `db/` on `sys.path`, not the repository root,
    so `core.settings` can't be imported here.
    """

    model_config = SettingsConfigDict(
        env_file=".env", extra="ignore", frozen=True, hide_input_in_errors=True
    )

    database_url: str


async def check_pgvector(conn: asyncpg.Connection) -> None:
    """Raise `PgvectorTooOldError` if `vector` is installed but too old."""
    installed = await conn.fetchval("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
    if installed is None or tuple(int(part) for part in installed.split(".")) >= MIN_PGVECTOR:
        return
    required = ".".join(str(part) for part in MIN_PGVECTOR)
    raise PgvectorTooOldError(
        f"pgvector {installed} is installed, but {required} or later is required. "
        "Install a newer pgvector on the database server and, if the extension already "
        "existed in this database, run ALTER EXTENSION vector UPDATE. Then run this script again."
    )


async def run(database_url: str, migrations_dir: Path = MIGRATIONS_DIR) -> None:
    """Apply every unapplied migration in `migrations_dir`, stopping at a failure."""
    conn = await asyncpg.connect(database_url)
    try:
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                filename   TEXT        PRIMARY KEY,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
            """
        )
        rows = await conn.fetch("SELECT filename FROM schema_migrations")
        applied = {row["filename"] for row in rows}
        pending = [p for p in sorted(migrations_dir.glob("*.sql")) if p.name not in applied]
        for path in pending:
            logger.info("Applying %s", path.name)
            async with conn.transaction():
                await conn.execute(path.read_text(encoding="utf-8"))
                await check_pgvector(conn)
                await conn.execute(
                    "INSERT INTO schema_migrations (filename) VALUES ($1)", path.name
                )
        logger.info("Migrations complete: %d applied now, %d before", len(pending), len(applied))
    finally:
        await conn.close()


def main() -> None:
    """Migrate the database in `DATABASE_URL`."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        asyncio.run(run(MigrateSettings().database_url))
    except PgvectorTooOldError as exc:
        logger.error("%s", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
