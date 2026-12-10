"""Shared base for Kling platform clients, which call its API (kling_api.py) with the key set on the settings page."""

from server.clients.api_keys import ApiKey, KeyCheck
from server.clients.base_client import BaseClient, InputT, OutputT
from server.clients.kling_client import kling_api


class KlingClient(BaseClient[InputT, OutputT], KeyCheck, platform="kling", api_key=ApiKey("Kling")):
    """Shared base for clients of Kling's models."""

    @classmethod
    def check_key(cls, key: str) -> None:
        """Lists one of the preset voices, which costs nothing."""
        kling_api.get(key, "/v1/general/presets-voices", {"pageNum": 1, "pageSize": 1})
