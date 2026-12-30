"""Runs ACE-Step 1.5 checkpoints with diffusers to compose instrumental music, optionally in the style of a track.

The transformer is stored as int8 (torchao), and model CPU offload keeps only the component in use on the GPU,
so the model doesn't need the whole of a 16 GB GPU that the image model shares. A reference track is used for its
timbre and style (the pipeline's reference audio), which is how a variation on a theme is made.

torch, diffusers and the rest are imported inside the functions: they're the optional "local" extra, and the
rest of the server must import without them.
"""

import io
from typing import Any

from server.clients.local_client.local_audio import to_mp3
from server.clients.local_client.local_models import LOCAL_MODELS

SAMPLE_RATE = 48000
# Scores sit under dialogue, so the model is asked for music without vocals (ACE-Step's tag for it).
INSTRUMENTAL = "[Instrumental]"


def _load(repo: str, revision: str) -> Any:
    """The pipeline for a Hugging Face repo at a revision, downloaded on first use."""
    import torch

    # diffusers exports these lazily, which Pyright takes for private imports.
    from diffusers import AceStepPipeline, PipelineQuantizationConfig, TorchAoConfig  # pyright: ignore[reportPrivateImportUsage]
    from torchao.quantization import Int8WeightOnlyConfig

    quantization = PipelineQuantizationConfig(quant_mapping={"transformer": TorchAoConfig(Int8WeightOnlyConfig())})
    # Only safetensors, which hold nothing but tensors: never fall back to pickled weights, which can run code.
    pipeline = AceStepPipeline.from_pretrained(
        repo, revision=revision, dtype=torch.bfloat16, quantization_config=quantization, use_safetensors=True
    )
    pipeline.enable_model_cpu_offload()
    # Decodes long scores in pieces, so memory doesn't grow with their length.
    pipeline.vae.enable_tiling()
    return pipeline


def read_samples(data: bytes, sample_rate: int) -> Any:
    """An audio file (WAV, FLAC, Ogg, Opus or MP3) as a float32 array of shape (channels, samples) at sample_rate,
    in stereo. M4A can't be read without ffmpeg, so it's refused."""
    import numpy as np
    import soundfile
    import soxr

    try:
        samples, rate = soundfile.read(io.BytesIO(data), dtype="float32", always_2d=True)
    except soundfile.LibsndfileError as error:
        raise ValueError(f"The audio can't be read (WAV, FLAC, Ogg, Opus and MP3 can): {error}") from error
    if rate != sample_rate:
        samples = soxr.resample(samples, rate, sample_rate)
    if samples.shape[1] == 1:
        samples = np.repeat(samples, 2, axis=1)
    return np.ascontiguousarray(samples[:, :2].T)


def generate(
    repo: str, revision: str, prompt: str, seconds: float, reference: bytes | None, seed: int | None
) -> bytes:
    """An MP3 of instrumental music from the prompt, seconds long, in the style of the reference track if given."""
    import torch

    reference_audio = None if reference is None else torch.from_numpy(read_samples(reference, SAMPLE_RATE))
    # A CPU generator, as in the other local models: the same seed gives the same noise whichever device runs it.
    generator = None if seed is None else torch.Generator("cpu").manual_seed(seed)
    with LOCAL_MODELS.use(("ace-step", repo, revision), lambda: _load(repo, revision)) as pipeline:
        audio = pipeline(
            prompt=prompt,
            lyrics=INSTRUMENTAL,
            audio_duration=seconds,
            reference_audio=reference_audio,
            # The turbo checkpoints have guidance distilled into them; the pipeline warns about any other value.
            guidance_scale=1.0,
            generator=generator,
        ).audios[0]
    return to_mp3(audio.cpu().float().numpy(), SAMPLE_RATE)
