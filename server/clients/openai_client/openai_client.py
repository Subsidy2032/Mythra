"""Shared base for OpenAI platform clients, which call its API (openai_api.py) with the key set on the settings page."""

from server.clients.api_keys import ApiKey, KeyCheck
from server.clients.base_client import BaseClient, InputT, OutputT
from server.clients.openai_client import openai_api


class OpenAIClient(BaseClient[InputT, OutputT], KeyCheck, platform="openai", api_key=ApiKey("OpenAI")):
    """Shared base for clients of OpenAI's models."""

    @classmethod
    def check_key(cls, key: str) -> None:
        """Lists the models, which costs nothing (https://developers.openai.com/api/reference/resources/models)."""
        openai_api.get("/models", key)
