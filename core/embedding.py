"""Turns job texts and searches into vectors that can be compared across languages."""

import asyncio
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer, Truncation

DIMENSIONS = 384
PASSAGE_PREFIX = "passage: "
QUERY_PREFIX = "query: "
PASSAGE_MAX_TOKENS = 256
QUERY_MAX_TOKENS = 512
BATCH_SIZE = 16


def passage_text(title: str, company: str, location_text: str, description_short: str) -> str:
    """The text of a job to pass to `Embedder.embed_passages`."""
    return " | ".join((title, company, location_text, description_short))


class Embedder:
    """The int8 multilingual-e5-small model, loaded once and shared.

    Vectors have length 1, so their dot product is their cosine similarity.
    """

    def __init__(self, model_dir: Path) -> None:
        model_path = model_dir / "model.onnx"
        tokenizer_path = model_dir / "tokenizer.json"
        for path in (model_path, tokenizer_path):
            if not path.is_file():
                raise FileNotFoundError(f"{path} is missing; build it with scripts/build_model.py")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        self._session = ort.InferenceSession(
            model_path, options, providers=["CPUExecutionProvider"]
        )
        self._tokenizer = Tokenizer.from_file(str(tokenizer_path)).compile()

    async def embed_passages(self, texts: Sequence[str]) -> np.ndarray:
        """Return one float32 row per text, in order: shape (len(texts), 384)."""
        vectors = np.empty((len(texts), DIMENSIONS), dtype=np.float32)
        for start in range(0, len(texts), BATCH_SIZE):
            batch = [PASSAGE_PREFIX + text for text in texts[start : start + BATCH_SIZE]]
            vectors[start : start + len(batch)] = await asyncio.to_thread(
                self._embed, batch, PASSAGE_MAX_TOKENS
            )
        return vectors

    async def embed_query(self, text: str) -> np.ndarray:
        """Return the float32 vector of a search: shape (384,)."""
        return (await asyncio.to_thread(self._embed, [QUERY_PREFIX + text], QUERY_MAX_TOKENS))[0]

    def _embed(self, texts: list[str], max_tokens: int) -> np.ndarray:
        # One text per inference: the model's quantization ranges cover the whole input,
        # so in a padded batch a text's vector would depend on the other texts.
        return np.stack([self._embed_one(text, max_tokens) for text in texts])

    def _embed_one(self, text: str, max_tokens: int) -> np.ndarray:
        encoding = self._tokenizer.encode(text, truncation=Truncation(max_tokens), padding=None)
        mask = np.array([encoding.attention_mask], dtype=np.int64)
        hidden = self._session.run(
            ["last_hidden_state"],
            {"input_ids": np.array([encoding.ids], dtype=np.int64), "attention_mask": mask},
        )[0][0]
        weights = mask[0, :, None].astype(np.float32)
        mean = (hidden * weights).sum(axis=0) / weights.sum()
        return mean / np.linalg.norm(mean)
