"""The app starts, serves /healthz and closes its pool. Needs no database."""

from pathlib import Path
from unittest.mock import AsyncMock

import asyncpg
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from core.settings import Settings
from main import create_app

DATABASE_URL = "postgresql://localhost/unused"


@pytest.fixture
def create_pool(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> AsyncMock:
    """Replace pool creation, and keep the developer's `.env` out of the test."""
    monkeypatch.chdir(tmp_path)
    mock = AsyncMock(return_value=AsyncMock())
    monkeypatch.setattr(asyncpg, "create_pool", mock)
    return mock


def test_healthz_reports_ok_and_version(
    monkeypatch: pytest.MonkeyPatch, create_pool: AsyncMock
) -> None:
    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)
    with TestClient(create_app()) as client:
        response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "2.0.0"}


def test_lifespan_sets_state_and_closes_the_pool(
    monkeypatch: pytest.MonkeyPatch, create_pool: AsyncMock
) -> None:
    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)
    app = create_app()
    pool = create_pool.return_value
    with TestClient(app):
        assert isinstance(app.state.settings, Settings)
        assert app.state.pool is pool
        pool.close.assert_not_awaited()
    create_pool.assert_awaited_once_with(DATABASE_URL, min_size=1, max_size=5)
    pool.close.assert_awaited_once()


def test_startup_fails_without_database_url(
    monkeypatch: pytest.MonkeyPatch, create_pool: AsyncMock
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ValidationError, match="database_url"):
        with TestClient(create_app()):
            pass
    create_pool.assert_not_awaited()
