"""Settings defaults, sources and immutability."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from core.settings import Settings


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Drop every settings variable and any `.env` of the developer's."""
    monkeypatch.chdir(tmp_path)
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)


def test_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/pmj")
    assert Settings().model_dump() == {
        "database_url": "postgresql://localhost/pmj",
        "public_base_url": "https://pickmajob.cc",
        "user_agent": "PickMaJob/2.0 (+https://pickmajob.cc)",
        "fetch_rate_per_sec": 1.0,
        "model_dir": Path("models/e5-small-int8"),
        "geonames_dir": Path("data/geonames"),
        "corpus_cap": 200000,
        "stale_days": 60,
        "search_default_limit": 30,
        "search_max_limit": 50,
    }


def test_environment_overrides_a_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/pmj")
    monkeypatch.setenv("STALE_DAYS", "7")
    assert Settings().stale_days == 7


def test_env_file_is_read_and_unknown_keys_are_ignored(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text(
        "DATABASE_URL=postgresql://localhost/from_file\nMAGIC_LINK_SECRET=old\n",
        encoding="utf-8",
    )
    assert Settings().database_url == "postgresql://localhost/from_file"


def test_database_url_is_required_and_the_error_shows_no_values(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("MAGIC_LINK_SECRET=hunter2\n", encoding="utf-8")
    with pytest.raises(ValidationError, match="database_url") as error:
        Settings()
    assert "hunter2" not in str(error.value)


def test_settings_are_frozen(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/pmj")
    with pytest.raises(ValidationError, match="frozen"):
        Settings().stale_days = 1
