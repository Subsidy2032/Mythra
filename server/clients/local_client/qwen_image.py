"""Runs Qwen-Image-2.1 checkpoints with diffusers, quantized so they leave most of a 16 GB GPU free.

The transformer is stored as int8 (torchao) and the text encoder as 4-bit nf4 (bitsandbytes), and model CPU
offload keeps only the component in use on the GPU. Reference images are read at REFERENCE_RESOLUTION. On an
RTX 5080, a 1 MP image peaked at 7.3 GB of VRAM, and 9.8 GB with 3 reference images. The weights stay in RAM,
about 13 GB, for as long as the process runs.

torch, diffusers and the rest are imported inside the functions: they're the optional "local" extra, and the
rest of the server must import without them.
"""

import io
import threading
from functools import cache
from typing import Any

# Side of the square whose area reference images are scaled to. The model reads them at the output's size by
# default, which costs about 2.5 GB of VRAM per 1 MP reference; at 512 it's about 0.6 GB, with no visible loss of
# likeness.
REFERENCE_RESOLUTION = 512

# One generation at a time per process: the API runs suggestions in a thread pool, and the GPU has room for one.
_lock = threading.Lock()


@cache
def _pipeline(repo: str) -> Any:
    """The pipeline for a Hugging Face repo, downloaded on first use and loaded once per process."""
    import torch

    # diffusers exports these lazily, which Pyright takes for private imports.
    from diffusers import PipelineQuantizationConfig, QwenImage21Pipeline, TorchAoConfig  # pyright: ignore[reportPrivateImportUsage]
    from torchao.quantization import Int8WeightOnlyConfig
    from transformers import BitsAndBytesConfig

    quantization = PipelineQuantizationConfig(
        quant_mapping={
            "transformer": TorchAoConfig(Int8WeightOnlyConfig()),
            # diffusers takes transformers' quantization configs for transformers components, though its type
            # annotation lists only its own.
            "text_encoder": BitsAndBytesConfig(  # pyright: ignore[reportArgumentType]
                load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=torch.bfloat16
            ),
        }
    )
    # Only safetensors, which hold nothing but tensors: never fall back to pickled weights, which can run code.
    pipeline = QwenImage21Pipeline.from_pretrained(
        repo, dtype=torch.bfloat16, quantization_config=quantization, use_safetensors=True
    )
    pipeline.enable_model_cpu_offload()
    return pipeline


def generate(
    repo: str, prompt: str, width: int, height: int, reference_images: tuple[bytes, ...], seed: int | None
) -> bytes:
    """A PNG made from the prompt, using the reference images as context, at the checkpoint's own schedule."""
    import torch
    from PIL import Image

    images = [Image.open(io.BytesIO(data)).convert("RGBA") for data in reference_images]
    # A CPU generator, as in the model card: the same seed gives the same noise whichever device runs it.
    generator = None if seed is None else torch.Generator("cpu").manual_seed(seed)
    with _lock:
        result = _pipeline(repo)(
            prompt=prompt,
            image=images or None,
            width=width,
            height=height,
            output_resolution=REFERENCE_RESOLUTION,
            generator=generator,
        ).images[0]
    output = io.BytesIO()
    result.save(output, format="PNG")
    return output.getvalue()
