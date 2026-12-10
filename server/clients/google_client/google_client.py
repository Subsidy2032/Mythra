"""Shared base for Google platform clients, which call the Gemini API (gemini_api.py) with the key set on the settings
page."""

from server.clients.api_keys import ApiKey, KeyCheck
from server.clients.base_client import BaseClient, InputT, OutputT
from server.clients.google_client import gemini_api


class GoogleClient(
    BaseClient[InputT, OutputT],
    KeyCheck,
    platform="google",
    api_key=ApiKey("Google", "A Gemini API key, from Google AI Studio"),
):
    """Shared base for clients of Google's models."""

    @classmethod
    def check_key(cls, key: str) -> None:
        """Lists one model, which costs nothing (https://ai.google.dev/api/models#method:-models.list)."""
        gemini_api.list_models(key)
