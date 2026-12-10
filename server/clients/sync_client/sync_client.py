"""Shared base for sync.so platform clients, which call its API (sync_api.py) with the key set on the settings page."""

from server.clients.api_keys import ApiKey, KeyCheck
from server.clients.base_client import BaseClient, InputT, OutputT
from server.clients.sync_client import sync_api


class SyncClient(BaseClient[InputT, OutputT], KeyCheck, platform="sync", api_key=ApiKey("sync.so")):
    """Shared base for clients of sync.so's models."""

    @classmethod
    def check_key(cls, key: str) -> None:
        sync_api.check_key(key)
