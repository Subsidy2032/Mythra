"""Shared base for BytePlus platform clients, which call ModelArk (modelark_api.py) with the key set on the settings
page."""

from server.clients.api_keys import ApiKey, KeyCheck
from server.clients.base_client import BaseClient, InputT, OutputT
from server.clients.byteplus_client import modelark_api


class BytePlusClient(
    BaseClient[InputT, OutputT],
    KeyCheck,
    platform="byteplus",
    api_key=ApiKey("BytePlus", "A ModelArk API key made in Singapore (ap-southeast-1), where the model is activated"),
):
    """Shared base for clients of BytePlus's models."""

    @classmethod
    def check_key(cls, key: str) -> None:
        modelark_api.check_key(key)
