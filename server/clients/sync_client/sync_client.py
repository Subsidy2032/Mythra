"""Shared base for sync.so platform clients, which call its API (sync_api.py) with SYNC_API_KEY."""

from server.clients.base_client import BaseClient, InputT, OutputT


class SyncClient(BaseClient[InputT, OutputT], platform="sync", api_key_env="SYNC_API_KEY"):
    """Shared base for clients of sync.so's models."""
