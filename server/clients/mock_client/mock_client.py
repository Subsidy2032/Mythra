"""Shared base for Mock platform clients; each model type's client is in its own file in this package."""

import random
from collections.abc import Sequence
from typing import Any, ClassVar

from server.clients.base_client import BaseClient, InputT, OutputT


class MockClient(BaseClient[InputT, OutputT], platform="mock"):
    """Shared base: ignores the input and returns one of OUTPUTS at random, the same one for the same seed."""

    OUTPUTS: ClassVar[tuple[Any, ...]]

    def generate(self, input_data: InputT, seed: int | None = None) -> OutputT:
        return pick(self.OUTPUTS, seed)


def pick[T](options: Sequence[T], seed: int | None) -> T:
    """One of options at random, or the one a seed picks."""
    return random.choice(options) if seed is None else random.Random(seed).choice(options)
