"""Runs LTX-2.5 (its distilled checkpoint) with diffusers to animate a shot from its keyframe.

The 19B transformer and the Gemma 4 text encoder are stored as 4-bit nf4 (bitsandbytes), and model CPU offload
keeps only the component in use on the GPU, so the model fits a 16 GB GPU for clips of up to 4 s at 960x544: 13.7 GB
of VRAM at its peak, and 5 s ran out of memory in the transformer, even with its feed-forward run in slices.

Only what image-to-video needs is downloaded (FILES, about 66 GB of the repo's 174 GB): not the prompt enhancer and
duration head (Mythra's prompts are already detailed, and clip lengths come from the script), the full transformer,
or the copies of the weights split differently. The first use downloads them, or `python -m
server.clients.local_client.ltx_video` beforehand.

The model makes a soundtrack with every clip; Mythra makes its own, so only the frames are kept, encoded to MP4
here (video_files.mp4_from_frames). The repo is gated: the Hugging Face account of HF_TOKEN has to have accepted
its license (the LTX-2.x Community License).

torch, diffusers and the rest are imported inside the functions: they're the optional "local" extra, and the
rest of the server must import without them.
"""

import io
import math
from typing import Any

from server.clients.local_client.local_models import LOCAL_MODELS
from server.clients.video_files import mp4_from_frames

# The files image-to-video loads; the transformer's and connectors' weights are each stored twice, split in two
# ways, and only the split their index names is used.
FILES = [
    "model_index.json",
    "scheduler/*",
    "vae/*",
    "audio_vae/*",
    "vocoder/*",
    "tokenizer/*",
    "text_encoder/*",
    "connectors/config.json",
    "connectors/diffusion_pytorch_model.safetensors.index.json",
    "connectors/diffusion_pytorch_model-*-of-00002.safetensors",
    "transformer/config.json",
    "transformer/diffusion_pytorch_model.safetensors.index.json",
    "transformer/diffusion_pytorch_model-*-of-00004.safetensors",
]
FRAME_RATE = 24
# The distilled checkpoint's schedule: 8 steps, without guidance.
STEPS = 8


def download(repo: str, revision: str) -> str:
    """Download what image-to-video needs from the repo at the revision, unless it's there; where it is."""
    from huggingface_hub import snapshot_download

    return snapshot_download(repo, revision=revision, allow_patterns=FILES)


def _load(repo: str, revision: str) -> Any:
    """The image-to-video pipeline for a Hugging Face repo at a revision, downloaded on first use."""
    import json
    from pathlib import Path

    import torch
    import transformers

    # diffusers exports these lazily, which Pyright takes for private imports.
    from diffusers import LTX2ImageToVideoPipeline, LTX2VideoTransformer3DModel  # pyright: ignore[reportPrivateImportUsage]
    from diffusers.quantizers.quantization_config import BitsAndBytesConfig as DiffusersBitsAndBytesConfig

    # Loaded from the downloaded folder: by the repo's name, diffusers would want every file in it.
    folder = Path(download(repo, revision))
    nf4 = {"load_in_4bit": True, "bnb_4bit_quant_type": "nf4", "bnb_4bit_compute_dtype": torch.bfloat16}
    # The two big components are quantized on the GPU as they load, so each is moved off it before the next loads:
    # together they don't fit (the text encoder took 7.7 GB, and the transformer asked for 8.8 GB more).
    # Only safetensors, which hold nothing but tensors: never fall back to pickled weights, which can run code.
    encoder_class = getattr(transformers, json.loads((folder / "model_index.json").read_text())["text_encoder"][1])
    text_encoder = encoder_class.from_pretrained(
        folder / "text_encoder", dtype=torch.bfloat16, use_safetensors=True,
        quantization_config=transformers.BitsAndBytesConfig(**nf4),
    ).to("cpu")
    torch.cuda.empty_cache()
    transformer = LTX2VideoTransformer3DModel.from_pretrained(
        folder, subfolder="transformer", torch_dtype=torch.bfloat16, use_safetensors=True,
        quantization_config=DiffusersBitsAndBytesConfig(**nf4),
    )
    # Pyright takes diffusers' to() for its own decorated method.
    transformer.to("cpu")  # pyright: ignore[reportArgumentType]
    torch.cuda.empty_cache()
    pipeline = LTX2ImageToVideoPipeline.from_pretrained(
        folder,
        text_encoder=text_encoder,
        transformer=transformer,
        dtype=torch.bfloat16,
        use_safetensors=True,
        prompt_enhancer=None,
        processor=None,
        duration_head=None,
    )
    pipeline.enable_model_cpu_offload()
    # Decodes the video in tiles, which keeps its memory from growing with the frame size.
    pipeline.vae.enable_tiling()
    return pipeline


def frame_count(seconds: float) -> int:
    """The frames to generate for a clip: the model makes 8k + 1 of them, so the fewest of those that last seconds."""
    return 8 * math.ceil((seconds * FRAME_RATE - 1) / 8) + 1


def generate(repo: str, revision: str, prompt: str, first_frame: bytes, width: int, height: int, seconds: float,
             seed: int | None) -> bytes:
    """An MP4 without sound, seconds long at FRAME_RATE, that starts from first_frame and follows the prompt."""
    import numpy as np
    import torch
    from diffusers.pipelines.ltx2.utils import DISTILLED_SIGMA_VALUES
    from PIL import Image

    image = Image.open(io.BytesIO(first_frame)).convert("RGB")
    # A CPU generator, as in the other local models: the same seed gives the same noise whichever device runs it.
    generator = None if seed is None else torch.Generator("cpu").manual_seed(seed)
    with LOCAL_MODELS.use(("ltx-2.5", repo, revision), lambda: _load(repo, revision)) as pipeline:
        video, _audio = pipeline(
            image=image,
            prompt=prompt,
            width=width,
            height=height,
            num_frames=frame_count(seconds),
            frame_rate=FRAME_RATE,
            num_inference_steps=STEPS,
            sigmas=DISTILLED_SIGMA_VALUES,
            # The distilled checkpoint has guidance built in.
            guidance_scale=1.0,
            audio_guidance_scale=1.0,
            generator=generator,
            output_type="np",
            return_dict=False,
        )
    # Frames come as floats from 0 to 1; the extra ones the 8k + 1 grid added are cut off the end.
    frames = (np.clip(video[0][: round(seconds * FRAME_RATE)], 0, 1) * 255).round().astype(np.uint8)
    return mp4_from_frames(frames, FRAME_RATE)


if __name__ == "__main__":
    from server.clients.local_client.local_video_client import REPOS

    for repo, revision in REPOS.values():
        print(f"{repo} is ready at {download(repo, revision)}")
