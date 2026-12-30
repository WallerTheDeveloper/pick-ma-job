"""Turns job texts and searches into vectors that can be compared across languages."""

import asyncio
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import onnxruntime as ort
from sentencepiece import SentencePieceProcessor

DIMENSIONS = 384
PASSAGE_PREFIX = "passage: "
QUERY_PREFIX = "query: "
PASSAGE_MAX_TOKENS = 256
QUERY_MAX_TOKENS = 512
BATCH_SIZE = 16

# The model's token IDs, which are not the ones in sentencepiece.bpe.model.
BOS_ID = 0
EOS_ID = 2
UNKNOWN_ID = 3
SPACE_ID = 6


def passage_text(title: str, company: str, location_text: str, description_short: str) -> str:
    """The text of a job to pass to `Embedder.embed_passages`."""
    return " | ".join((title, company, location_text, description_short))


class Embedder:
    """The int8 multilingual-e5-small model, loaded once and shared.

    Vectors have length 1, so their dot product is their cosine similarity.
    """

    def __init__(self, model_dir: Path) -> None:
        model_path = model_dir / "model.onnx"
        tokenizer_path = model_dir / "sentencepiece.bpe.model"
        for path in (model_path, tokenizer_path):
            if not path.is_file():
                raise FileNotFoundError(f"{path} is missing; build it with scripts/build_model.py")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        self._session = ort.InferenceSession(
            model_path, options, providers=["CPUExecutionProvider"]
        )
        self._tokenizer = SentencePieceProcessor(model_file=str(tokenizer_path))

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
        input_ids = np.array([self._token_ids(text, max_tokens)], dtype=np.int64)
        hidden = self._session.run(
            ["last_hidden_state"],
            {"input_ids": input_ids, "attention_mask": np.ones_like(input_ids)},
        )[0][0]
        mean = hidden.mean(axis=0)
        return mean / np.linalg.norm(mean)

    def _token_ids(self, text: str, max_tokens: int) -> list[int]:
        """The model's input for a text, cut to `max_tokens` including both special tokens."""
        unknown = self._tokenizer.unk_id()
        ids = [
            UNKNOWN_ID if piece == unknown else piece + 1 for piece in self._tokenizer.encode(text)
        ]
        # sentencepiece drops whitespace at the end; the model's own tokenizer keeps one space.
        if self._tokenizer.normalize(text + "x").endswith("\u2581x"):
            ids.append(SPACE_ID)
        return [BOS_ID, *ids[: max_tokens - 2], EOS_ID]
