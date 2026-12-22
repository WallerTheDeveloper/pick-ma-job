"""Application settings, read from the environment and `.env`."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Loaded once, in the app's lifespan, onto `app.state.settings`."""

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        frozen=True,
        hide_input_in_errors=True,  # keeps secrets out of startup errors
    )

    database_url: str
    public_base_url: str = "https://pickmajob.cc"
    user_agent: str = "PickMaJob/2.0 (+https://pickmajob.cc)"
    fetch_rate_per_sec: float = 1.0
    model_dir: Path = Path("models/e5-small-int8")
    geonames_dir: Path = Path("data/geonames")
    corpus_cap: int = 200_000
    stale_days: int = 60
    search_default_limit: int = 30
    search_max_limit: int = 50
