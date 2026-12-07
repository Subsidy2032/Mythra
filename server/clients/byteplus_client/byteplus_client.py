"""Shared base for BytePlus platform clients, which call ModelArk (modelark_api.py) with BYTEPLUS_API_KEY."""

from server.clients.base_client import BaseClient, InputT, OutputT


class BytePlusClient(BaseClient[InputT, OutputT], platform="byteplus", api_key_env="BYTEPLUS_API_KEY"):
    """Shared base for clients of BytePlus's models."""
