"""Pick Ma Job v2: FastAPI application entry point.

Run with `uvicorn main:app`.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import asyncpg
from fastapi import FastAPI

from api.routes import health
from core.settings import Settings


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Load the settings and hold the database pool open while the app runs."""
    settings = Settings()
    app.state.settings = settings
    app.state.pool = await asyncpg.create_pool(settings.database_url, min_size=1, max_size=5)
    try:
        yield
    finally:
        await app.state.pool.close()


def create_app() -> FastAPI:
    """Build the application with its version and routers."""
    version = (Path(__file__).parent / "VERSION").read_text(encoding="utf-8").strip()
    app = FastAPI(title="Pick Ma Job", version=version, lifespan=lifespan)
    app.include_router(health.router)
    return app


app = create_app()
