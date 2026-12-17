"""Shared base for Mock platform clients; each model type's client is in its own file in this package."""

import random
from collections.abc import Sequence
from typing import Any, ClassVar

from server.clients.base_client import BaseClient, InputT, OutputT
from server.clients.payloads import AudioOutput
from server.constants.ai_platforms import Model, ModelType


class MockClient(BaseClient[InputT, OutputT], platform="mock", default_voice="default"):
    """Shared base: ignores the input and returns one of OUTPUTS at random, the same one for the same seed."""

    OUTPUTS: ClassVar[tuple[Any, ...]]

    def generate(self, input_data: InputT, seed: int | None = None) -> OutputT:
        return pick(self.OUTPUTS, seed)


def mock_model(model_id: str, model_type: ModelType, **capabilities: Any) -> Model:
    """A Mock model: every one takes a seed, which picks its output."""
    return Model(
        "mock", model_id, model_type, supports_seed=True,
        notes="Fake model for development and tests; makes no API calls.", **capabilities,
    )


def pick[T](options: Sequence[T], seed: int | None) -> T:
    """One of options at random, or the one a seed picks."""
    return random.choice(options) if seed is None else random.Random(seed).choice(options)


def pick_for[T](options: Sequence[T], seed: int | None, prompt: str) -> T:
    """One of options at random, or the one a seed and a prompt pick together: a project's images share one seed, and
    as with a real model, what each shows still follows its own prompt."""
    return random.choice(options) if seed is None else random.Random(f"{seed}\n{prompt}").choice(options)


def silent_mp3(seconds: float) -> AudioOutput:
    """A real MP3 of silence, so mock audio can be played and read like a model's."""
    # MPEG-1 Layer III, 32 kbps, 44.1 kHz, mono: each 104-byte frame holds 1152 samples. A frame whose side info and
    # main data are all zero decodes as silence.
    frame = b"\xff\xfb\x10\xc4" + bytes(100)
    frames = max(1, round(seconds * 44100 / 1152))
    return AudioOutput(frame * frames, frames * 1152 / 44100)
