"""Shared base for OpenAI platform clients, which call its API (openai_api.py) with OPENAI_API_KEY."""

from server.clients.base_client import BaseClient, InputT, OutputT


class OpenAIClient(BaseClient[InputT, OutputT], platform="openai", api_key_env="OPENAI_API_KEY"):
    """Shared base for clients of OpenAI's models."""
