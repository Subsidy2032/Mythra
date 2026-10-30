"""Shared base for Kling platform clients, which call its API (kling_api.py) with KLING_API_KEY."""

from server.clients.base_client import BaseClient, InputT, OutputT


class KlingClient(BaseClient[InputT, OutputT], platform="kling", api_key_env="KLING_API_KEY"):
    """Shared base for clients of Kling's models."""
