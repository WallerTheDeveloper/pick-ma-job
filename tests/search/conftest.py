"""The database fixtures, a fake embedder and the country codes of the location tests."""

from pathlib import Path

import numpy as np
import pytest

from services.search import load_country_codes
from tests.repositories.conftest import board, conn, migrated_database_url

__all__ = ["board", "conn", "migrated_database_url"]

GEONAMES_DIR = Path(__file__).parents[1] / "location" / "geonames"


def vector(x: float, y: float = 0.0) -> np.ndarray:
    """A vector of length 1 whose direction is given by its first two values."""
    values = np.zeros(384, dtype=np.float32)
    values[:2] = x, y
    return values / np.linalg.norm(values)


class FakeEmbedder:
    """Gives every query the same vector and records the texts."""

    def __init__(self) -> None:
        self.texts: list[str] = []

    async def embed_query(self, text: str) -> np.ndarray:
        self.texts.append(text)
        return vector(1)


@pytest.fixture
def embedder() -> FakeEmbedder:
    return FakeEmbedder()


@pytest.fixture(scope="session")
def country_codes() -> frozenset[str]:
    return load_country_codes(GEONAMES_DIR)
