"""Database migration runner.

Applies the unapplied `.sql` files of `db/migrations/` in filename order, each
in its own transaction, and records them in `schema_migrations`.

Usage: python db/migrate.py
"""

import asyncio
import logging
from pathlib import Path

import asyncpg
from pydantic_settings import BaseSettings, SettingsConfigDict

MIGRATIONS_DIR = Path(__file__).parent / "migrations"

logger = logging.getLogger(__name__)


class MigrateSettings(BaseSettings):
    """The one setting this script needs.

    `python db/migrate.py` puts `db/` on `sys.path`, not the repository root,
    so `core.settings` can't be imported here.
    """

    model_config = SettingsConfigDict(
        env_file=".env", extra="ignore", frozen=True, hide_input_in_errors=True
    )

    database_url: str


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
                await conn.execute(
                    "INSERT INTO schema_migrations (filename) VALUES ($1)", path.name
                )
        logger.info("Migrations complete: %d applied now, %d before", len(pending), len(applied))
    finally:
        await conn.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    asyncio.run(run(MigrateSettings().database_url))
