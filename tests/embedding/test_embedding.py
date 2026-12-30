"""The embedding service, on the model that scripts/build_model.py builds."""

import re
import socket
from pathlib import Path
from typing import NoReturn

import numpy as np
import pytest

from core.embedding import Embedder, passage_text

MODEL_DIR = Path(__file__).resolve().parents[2] / "models" / "e5-small-int8"
MODEL_FILES = ("model.onnx", "tokenizer.json")

PASTRY_CHEF = passage_text(
    "Pastry Chef",
    "Sweet Corner Bakery",
    "London, United Kingdom",
    "You bake cakes, tarts and croissants every morning and train our apprentices. "
    "You have worked in a professional kitchen and know food hygiene rules.",
)
PYTHON_BACKEND = passage_text(
    "Backend-Entwickler Python (m/w/d)",
    "Beispiel GmbH",
    "Berlin, Deutschland",
    "Du entwickelst Schnittstellen und Datenbanken für unsere Plattform mit Python und "
    "PostgreSQL. Du hast mehrere Jahre Erfahrung in der Backend-Entwicklung.",
)
SERVER_PROGRAMMER = passage_text(
    "Programmierer für serverseitige Anwendungen",
    "Beispiel GmbH",
    "München, Deutschland",
    "Du programmierst Schnittstellen und Datenbanken für unsere Plattform. "
    "Du hast mehrere Jahre Berufserfahrung und schreibst gut getesteten Code.",
)


@pytest.fixture(scope="module")
def embedder() -> Embedder:
    if not all((MODEL_DIR / name).is_file() for name in MODEL_FILES):
        pytest.skip(f"no model in {MODEL_DIR}; build it with `uv run scripts/build_model.py`")
    return Embedder(MODEL_DIR)


def test_passage_text() -> None:
    assert passage_text("Cook", "Acme", "Berlin", "Cook things.") == (
        "Cook | Acme | Berlin | Cook things."
    )


@pytest.mark.parametrize("missing", MODEL_FILES)
def test_a_missing_model_file(tmp_path: Path, missing: str) -> None:
    for name in MODEL_FILES:
        if name != missing:
            (tmp_path / name).touch()
    with pytest.raises(FileNotFoundError) as error:
        Embedder(tmp_path)
    assert str(tmp_path / missing) in str(error.value)
    assert "scripts/build_model.py" in str(error.value)


async def test_a_vector_does_not_depend_on_the_other_texts(embedder: Embedder) -> None:
    # More than one batch, of very different lengths.
    texts = [f"Cook number {i}. " + PASTRY_CHEF * (i % 4) for i in range(20)]
    together = await embedder.embed_passages(texts)
    assert together.shape == (20, 384)
    assert together.dtype == np.float32
    for text, vector in zip(texts, together, strict=True):
        alone = (await embedder.embed_passages([text]))[0]
        assert float(alone @ vector) == pytest.approx(1.0, abs=1e-3)


@pytest.mark.parametrize(
    ("query", "german_job"),
    [
        pytest.param("backend engineer Python", PYTHON_BACKEND, id="shared-words"),
        pytest.param(
            "software developer for server applications", SERVER_PROGRAMMER, id="no-shared-words"
        ),
    ],
)
async def test_a_german_job_outranks_an_unrelated_english_one(
    embedder: Embedder, query: str, german_job: str
) -> None:
    german, english = await embedder.embed_passages([german_job, PASTRY_CHEF])
    vector = await embedder.embed_query(query)
    assert vector.shape == (384,)
    assert float(german @ vector) > float(english @ vector)


def test_the_second_german_job_shares_no_word_with_its_query() -> None:
    query_words = {"software", "developer", "for", "server", "applications"}
    job_words = set(re.findall(r"\w+", SERVER_PROGRAMMER.lower()))
    assert not job_words & (query_words | {"python", "backend"})


async def test_embedding_works_offline(
    embedder: Embedder, monkeypatch: pytest.MonkeyPatch
) -> None:
    def blocked(*args: object, **kwargs: object) -> NoReturn:
        raise AssertionError("network call")

    for name in ("connect", "connect_ex", "sendto"):
        monkeypatch.setattr(socket.socket, name, blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
    assert (await embedder.embed_passages([PASTRY_CHEF])).shape == (1, 384)
    assert (await embedder.embed_query("pastry chef")).shape == (384,)


# "cook" is one token. The prefix and the special tokens take 4 in a passage, 5 in a query,
# so the first case leaves room for one more token and the second for none.
@pytest.mark.parametrize(("words", "changes"), [(251, True), (252, False)])
async def test_a_passage_is_cut_at_256_tokens(
    embedder: Embedder, words: int, changes: bool
) -> None:
    text = " ".join(["cook"] * words)
    short, long = await embedder.embed_passages([text, f"{text} {PYTHON_BACKEND}"])
    assert np.array_equal(short, long) is not changes


@pytest.mark.parametrize(("words", "changes"), [(506, True), (507, False)])
async def test_a_query_is_cut_at_512_tokens(
    embedder: Embedder, words: int, changes: bool
) -> None:
    text = " ".join(["cook"] * words)
    short = await embedder.embed_query(text)
    long = await embedder.embed_query(f"{text} {PYTHON_BACKEND}")
    assert np.array_equal(short, long) is not changes


async def test_no_passages(embedder: Embedder) -> None:
    assert (await embedder.embed_passages([])).shape == (0, 384)
