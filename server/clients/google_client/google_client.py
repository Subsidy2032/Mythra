"""Shared base for Google platform clients, which call the Gemini API (gemini_api.py) with GEMINI_API_KEY."""

from server.clients.base_client import BaseClient, InputT, OutputT


class GoogleClient(BaseClient[InputT, OutputT], platform="google"):
    """Shared base for clients of Google's models."""
