"""Shared base for Anthropic platform clients, which call the Claude API with the official SDK and ANTHROPIC_API_KEY."""

from server.clients.base_client import BaseClient, InputT, OutputT


class AnthropicClient(BaseClient[InputT, OutputT], platform="anthropic", api_key_env="ANTHROPIC_API_KEY"):
    """Shared base for clients of Anthropic's models."""
