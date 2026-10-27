"""Shared base for ElevenLabs platform clients, which call its API (elevenlabs_api.py) with ELEVENLABS_API_KEY."""

from server.clients.base_client import BaseClient, InputT, OutputT


class ElevenLabsClient(BaseClient[InputT, OutputT], platform="elevenlabs", api_key_env="ELEVENLABS_API_KEY"):
    """Shared base for clients of ElevenLabs' models."""
