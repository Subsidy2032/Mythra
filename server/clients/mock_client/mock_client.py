"""Shared base for Mock platform clients; each model type's client is in its own file in this package."""

import random
from typing import Any, ClassVar

from server.clients.base_client import BaseClient, InputT, OutputT


class MockClient(BaseClient[InputT, OutputT], platform="mock"):
    """Shared base: ignores the input and returns one of OUTPUTS at random."""

    OUTPUTS: ClassVar[tuple[Any, ...]]

    def generate(self, input_data: InputT) -> OutputT:
        return random.choice(self.OUTPUTS)
