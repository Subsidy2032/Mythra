"""Shared base for OpenRouter platform clients, which call other makers' models through OpenRouter (openrouter_api.py)
with the key set on the settings page. A model's ID is OpenRouter's, with its maker's name ("alibaba/happywan")."""

from server.clients.api_keys import ApiKey, KeyCheck
from server.clients.base_client import BaseClient, InputT, OutputT
from server.clients.openrouter_client import openrouter_api


class OpenRouterClient(
    BaseClient[InputT, OutputT],
    KeyCheck,
    platform="openrouter",
    api_key=ApiKey("OpenRouter", "An API key, not a management key; its account needs credits"),
):
    """Shared base for clients of the models OpenRouter routes to."""

    @classmethod
    def check_key(cls, key: str) -> None:
        openrouter_api.check_key(key)
