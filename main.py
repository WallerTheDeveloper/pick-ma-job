"""Pick Ma Job v2: FastAPI application entry point.

Run with `uvicorn main:app`.
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import asyncpg
from fastapi import FastAPI

from api.routes import admin, health
from core.embedding import Embedder
from core.settings import Settings
from mcp_server.server import create_mcp_app, create_mcp_server
from repositories.jobs import JobsRepo
from services.admin import AdminService
from services.search import SearchService, load_country_codes

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Set up the shared objects, and hold the database pool and the MCP server open."""
    settings = Settings()
    app.state.settings = settings
    app.state.pool = await asyncpg.create_pool(settings.database_url, min_size=1, max_size=5)
    app.state.admin_service = AdminService(app.state.pool, corpus_cap=settings.corpus_cap)
    try:
        app.state.jobs_repo = JobsRepo(app.state.pool)
        app.state.search_service = await _load_search_service(settings, app.state.jobs_repo)
        async with app.state.mcp_server.session_manager.run():
            yield
    finally:
        await app.state.admin_service.close()
        await app.state.pool.close()


async def _load_search_service(settings: Settings, repo: JobsRepo) -> SearchService | None:
    """Load the model and the country codes; without their files, the app runs without search."""
    try:
        embedder = await asyncio.to_thread(Embedder, settings.model_dir)
        country_codes = await asyncio.to_thread(load_country_codes, settings.geonames_dir)
    except FileNotFoundError as error:
        logger.error("Search is unavailable: %s", error)
        return None
    return SearchService(
        repo,
        embedder,
        country_codes,
        default_limit=settings.search_default_limit,
        max_limit=settings.search_max_limit,
    )


def create_app() -> FastAPI:
    """Build the application with its version, routers and MCP server."""
    version = (Path(__file__).parent / "VERSION").read_text(encoding="utf-8").strip()
    app = FastAPI(title="Pick Ma Job", version=version, lifespan=lifespan)
    app.include_router(health.router)
    app.include_router(admin.router)
    app.state.mcp_server = create_mcp_server(app.state)
    # As routes, not a mount: a mount at /mcp redirects POST /mcp to /mcp/, and one at the root
    # hides the app's own 404 and 405 responses
    app.router.routes.extend(create_mcp_app(app.state.mcp_server).routes)
    return app


app = create_app()
