# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "huggingface-hub==2.8.0",
#     "onnx==1.24.0",
#     "onnxruntime==1.32.0",
#     "onnxscript==0.7.2",
#     "torch==2.16.0",
#     "transformers==5.27.1",
# ]
#
# [[tool.uv.index]]
# name = "pytorch-cpu"
# url = "https://download.pytorch.org/whl/cpu"
# explicit = true
#
# [tool.uv.sources]
# torch = { index = "pytorch-cpu" }
# ///
"""Build the int8 ONNX embedding model from the official multilingual-e5-small.

Run once on a development machine, not on the server: `uv run scripts/build_model.py`.
Then copy `models/e5-small-int8/` to the server.
"""

import hashlib
import logging
import tempfile
from pathlib import Path

import numpy as np
import onnxruntime as ort
import torch
from huggingface_hub import hf_hub_download
from onnxruntime.quantization import QuantType, quantize_dynamic
from transformers import AutoModel

logger = logging.getLogger("build_model")

REPO_ID = "intfloat/multilingual-e5-small"
REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
SOURCE_FILES = ("config.json", "model.safetensors", "sentencepiece.bpe.model")
OUTPUT_DIR = Path(__file__).resolve().parent.parent / "models" / "e5-small-int8"
MAX_TOKENS = 512
MAX_DIFFERENCE = 1e-3


class LastHiddenState(torch.nn.Module):
    """The encoder, reduced to the one output that the embedder needs."""

    def __init__(self, encoder: torch.nn.Module) -> None:
        super().__init__()
        self.encoder = encoder

    def forward(self, input_ids: torch.Tensor, attention_mask: torch.Tensor) -> torch.Tensor:
        return self.encoder(input_ids=input_ids, attention_mask=attention_mask).last_hidden_state


def padded_batch(lengths: tuple[int, ...], vocab_size: int) -> tuple[torch.Tensor, torch.Tensor]:
    """Random token IDs and their attention mask, one row per length."""
    generator = torch.Generator().manual_seed(0)
    shape = (len(lengths), max(lengths))
    # The IDs below 4 are special tokens.
    input_ids = torch.randint(4, vocab_size, shape, generator=generator)
    attention_mask = (torch.arange(shape[1]) < torch.tensor(lengths)[:, None]).long()
    pad_id = 1
    return input_ids.where(attention_mask.bool(), pad_id), attention_mask


def export(model: LastHiddenState, vocab_size: int, path: Path) -> None:
    """Write the full-precision ONNX model."""
    batch = torch.export.Dim("batch")
    sequence = torch.export.Dim("sequence", max=MAX_TOKENS)
    dynamic_axes = {0: batch, 1: sequence}
    # The IDs and the mask must be different tensors, or the export merges the two inputs.
    torch.onnx.export(
        model,
        padded_batch((16, 9), vocab_size),
        path,
        input_names=["input_ids", "attention_mask"],
        output_names=["last_hidden_state"],
        dynamic_shapes={"input_ids": dynamic_axes, "attention_mask": dynamic_axes},
        dynamo=True,
        external_data=False,
    )


def check(model: LastHiddenState, vocab_size: int, path: Path) -> None:
    """Raise unless the ONNX model gives PyTorch's output on a padded batch."""
    input_ids, attention_mask = padded_batch((37, 11, 24), vocab_size)
    with torch.inference_mode():
        expected = model(input_ids, attention_mask).numpy()
    session = ort.InferenceSession(path, providers=["CPUExecutionProvider"])
    actual = session.run(
        ["last_hidden_state"],
        {"input_ids": input_ids.numpy(), "attention_mask": attention_mask.numpy()},
    )[0]
    if actual.shape != expected.shape:
        raise RuntimeError(f"ONNX output has shape {actual.shape}, PyTorch's {expected.shape}")
    difference = float(np.abs(actual - expected)[attention_mask.numpy().astype(bool)].max())
    if not difference <= MAX_DIFFERENCE:  # also catches NaN
        raise RuntimeError(f"ONNX output differs from PyTorch's by up to {difference:.2g}")
    logger.info("ONNX output matches PyTorch's (largest difference %.2g)", difference)


def build(output_dir: Path) -> None:
    """Build in a temporary directory; touch `output_dir` only after every step passed."""
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    # On the same file system as the output, so that the final moves are renames.
    with tempfile.TemporaryDirectory(dir=output_dir.parent, prefix=".build-") as temporary:
        source_dir = Path(temporary, "source")
        built_dir = Path(temporary, "built")
        built_dir.mkdir()

        logger.info("Downloading %s at %s", REPO_ID, REVISION)
        for name in SOURCE_FILES:
            hf_hub_download(REPO_ID, name, revision=REVISION, local_dir=source_dir)
        encoder = AutoModel.from_pretrained(source_dir, dtype=torch.float32).eval()
        model = LastHiddenState(encoder).eval()
        vocab_size = encoder.config.vocab_size

        logger.info("Exporting to ONNX")
        full_precision = Path(temporary, "full-precision.onnx")
        export(model, vocab_size, full_precision)
        check(model, vocab_size, full_precision)

        logger.info("Quantizing to int8")
        quantize_dynamic(
            full_precision,
            built_dir / "model.onnx",
            weight_type=QuantType.QInt8,
            per_channel=True,
            reduce_range=True,  # avoids int16 saturation on x86 CPUs without VNNI
        )
        tokenizer = "sentencepiece.bpe.model"
        (source_dir / tokenizer).rename(built_dir / tokenizer)
        names = ("model.onnx", tokenizer)
        sums = "".join(
            f"{hashlib.sha256((built_dir / name).read_bytes()).hexdigest()}  {name}\n"
            for name in names
        )
        (built_dir / "SHA256SUMS").write_text(sums)

        output_dir.mkdir(exist_ok=True)
        for name in (*names, "SHA256SUMS"):
            (built_dir / name).replace(output_dir / name)
        # Earlier versions of this script shipped this file.
        (output_dir / "tokenizer.json").unlink(missing_ok=True)
    logger.info("Wrote %s", output_dir)


if __name__ == "__main__":
    logging.basicConfig(format="%(levelname)s %(name)s: %(message)s")
    logger.setLevel(logging.INFO)  # the quantizer logs every tensor at INFO on the root logger
    build(OUTPUT_DIR)
