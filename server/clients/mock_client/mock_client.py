"""Shared base for Mock platform clients; each model type's client is in its own file in this package."""

import random
from typing import ClassVar

from server.clients.base_client import BaseClient
from server.constants.ai_platforms import Mock


class MockClient(BaseClient[str, str], platform=Mock):
    """Shared base: ignores the input and returns one of OUTPUTS at random."""

    OUTPUTS: ClassVar[tuple[str, ...]]

    def generate(self, input_data: str) -> str:
        return random.choice(self.OUTPUTS)
