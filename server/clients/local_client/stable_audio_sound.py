"""Runs Stable Audio 3 Medium with diffusers to make sound effects and ambience.

Stability publishes its checkpoint in its own format, not diffusers', so the first use (or `python -m
server.clients.local_client.stable_audio_sound` beforehand) downloads it and converts it once with diffusers'
conversion script, into HF_HOME where every process finds it. The repo is gated: the Hugging Face account of
HF_TOKEN has to have accepted its license. The small sound effect checkpoint would be lighter, but its autoencoder
doesn't fit diffusers' AutoencoderSAME (0.41.0), so the conversion fails for it.

Ambience is asked for as a loop, which the model can't make itself. What it makes fades in over about its first
1.5 s and ends in up to 1 s of silence, so a loop is made longer by those edges and the crossfade: the edges are cut
off, and the crossfade's worth at the end is faded into the start (local_audio.make_loop).

torch, diffusers and the rest are imported inside the functions: they're the optional "local" extra, and the
rest of the server must import without them.
"""

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request
from functools import cache
from pathlib import Path
from typing import Any

from server.clients.local_client.local_audio import make_loop, to_mp3

REPO = "stabilityai/stable-audio-3-medium"
REVISION = "d4d3579395a8ac0df4ab13b5b1d7138ce7290f81"
# diffusers' conversion script at the v0.41.0 tag, the version the pipeline comes from; it's checked against its
# hash before it runs, so only this exact file can.
CONVERSION_SCRIPT = (
    "https://raw.githubusercontent.com/huggingface/diffusers/086bf9578c0f4acbc66e48cd1e7cc26befd9e10f/"
    "scripts/convert_stable_audio_3_to_diffusers.py"
)
CONVERSION_SCRIPT_SHA256 = "ee782fa2dfacc637251d00add7cee93f6c3aafcbed6abf111ff209947d98267f"
# How much of a loop's end is faded into its start, and how much is cut off its start (the fade-in) and end (the
# silence) before that.
LOOP_CROSSFADE_SECONDS = 1.0
LOOP_HEAD_SECONDS = 2.0
LOOP_TAIL_SECONDS = 1.0

# One generation (or conversion) at a time per process: the API runs suggestions in a thread pool.
_lock = threading.Lock()


def converted_dir() -> Path:
    """Where the converted pipeline is kept: in HF_HOME, which the API and workers share, by checkpoint revision."""
    from huggingface_hub import constants

    return Path(constants.HF_HOME) / "mythra" / f"stable-audio-3-medium-{REVISION[:12]}"


def prepare() -> Path:
    """Download the checkpoint and convert it to diffusers' layout, unless that's done; returns where it is."""
    target = converted_dir()
    if (target / "model_index.json").exists():
        return target
    from huggingface_hub import snapshot_download

    # The checkpoint, its T5Gemma text encoder and tokenizer, and the license files that go with them.
    patterns = ["*.json", "*.safetensors", "*.model", "LICENSE*.md", "NOTICE"]
    checkpoint = Path(snapshot_download(REPO, revision=REVISION, allow_patterns=patterns))
    script = urllib.request.urlopen(CONVERSION_SCRIPT, timeout=60).read()
    if hashlib.sha256(script).hexdigest() != CONVERSION_SCRIPT_SHA256:
        raise RuntimeError(f"{CONVERSION_SCRIPT} isn't the file it was checked as; not running it")
    target.parent.mkdir(parents=True, exist_ok=True)
    # Converted beside the target and moved into place whole, so another process never sees half of it.
    with tempfile.TemporaryDirectory(dir=target.parent) as work:
        script_path = Path(work) / "convert_stable_audio_3_to_diffusers.py"
        script_path.write_bytes(script)
        output = Path(work) / "pipeline"
        subprocess.run(
            [
                sys.executable, "-I", str(script_path),
                "--checkpoint_path", str(checkpoint / "model.safetensors"),
                "--model_config_path", str(checkpoint / "model_config.json"),
                "--text_encoder_repo", str(checkpoint / "t5gemma-b-b-ul2"),
                "--output_dir", str(output),
                "--skip_sanity_check",
            ],
            check=True,
            cwd=work,
        )
        for name in ("LICENSE.md", "LICENSE_GEMMA.md", "NOTICE"):
            if (checkpoint / name).exists():
                shutil.copy(checkpoint / name, output / name)
        try:
            os.rename(output, target)
        except OSError:
            # Another process finished first; its copy is the same.
            if not (target / "model_index.json").exists():
                raise
    return target


@cache
def _pipeline() -> Any:
    """The pipeline, converted on first use if needed and loaded once per process."""
    import torch

    # diffusers exports its pipelines lazily, which Pyright takes for a private import.
    from diffusers import StableAudio3Pipeline  # pyright: ignore[reportPrivateImportUsage]

    # Only safetensors, which hold nothing but tensors: never fall back to pickled weights, which can run code.
    pipeline = StableAudio3Pipeline.from_pretrained(prepare(), dtype=torch.bfloat16, use_safetensors=True)
    pipeline.enable_model_cpu_offload()
    return pipeline


def generate(prompt: str, seconds: float, loop: bool, seed: int | None) -> bytes:
    """An MP3 of the sound the prompt describes, seconds long; with loop, one that repeats without a seam."""
    import torch

    # A CPU generator, as in the other local models: the same seed gives the same noise whichever device runs it.
    generator = None if seed is None else torch.Generator("cpu").manual_seed(seed)
    extra = LOOP_HEAD_SECONDS + LOOP_CROSSFADE_SECONDS + LOOP_TAIL_SECONDS if loop else 0
    with _lock:
        pipeline = _pipeline()
        audio = pipeline(prompt=prompt, duration=seconds + extra, generator=generator).audios[0]
    sample_rate = pipeline.vae.config.sampling_rate
    samples = audio.cpu().float().numpy()
    if loop:
        head, tail = int(LOOP_HEAD_SECONDS * sample_rate), int(LOOP_TAIL_SECONDS * sample_rate)
        samples = make_loop(samples[:, head:-tail], sample_rate, LOOP_CROSSFADE_SECONDS)
    return to_mp3(samples, sample_rate)


if __name__ == "__main__":
    print(f"Stable Audio 3 Medium is ready at {prepare()}")
