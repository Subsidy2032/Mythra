"""Runs Kokoro-82M, a small text-to-speech model, on the CPU so it leaves the GPU to the image model.

Its weights are PyTorch .pth/.pt files, which Kokoro loads with torch.load(weights_only=True): tensors and plain
data only, never code. kokoro and the rest are imported inside the functions, as they're the optional "local"
extra.
"""

import io
import threading
from functools import cache
from typing import Any

REPO = "hexgrad/Kokoro-82M"
SAMPLE_RATE = 24000

# One line at a time per process: the API and the worker's steps share these.
_lock = threading.Lock()


@cache
def _model() -> Any:
    """The model, downloaded on first use and loaded once per process; every language shares it."""
    from kokoro import KModel

    return KModel(repo_id=REPO).to("cpu").eval()


@cache
def _pipeline(lang_code: str) -> Any:
    """The pipeline for a language: "a" for American English, "b" for British English."""
    from kokoro import KPipeline

    return KPipeline(lang_code=lang_code, repo_id=REPO, model=_model(), device="cpu")


def generate(text: str, voice: str) -> tuple[bytes, float]:
    """An MP3 of the text spoken in the voice, and its length in seconds."""
    import numpy as np
    import soundfile

    # Kokoro's voice ids start with their language's code.
    with _lock:
        chunks = [np.asarray(result.audio) for result in _pipeline(voice[0])(text, voice=voice)]
    audio = np.concatenate(chunks)
    output = io.BytesIO()
    soundfile.write(output, audio, SAMPLE_RATE, format="MP3")
    return output.getvalue(), len(audio) / SAMPLE_RATE
