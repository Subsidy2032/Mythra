"""Shared base for ElevenLabs platform clients, which call its API (elevenlabs_api.py) with ELEVENLABS_API_KEY.

Every call uses up the plan's credits, so each client reports the credits a call cost, and tells which plan the account
is on (SubscriptionInfo), for what a credit is worth (server/model_prices.toml).
"""

from server.clients.base_client import BaseClient, InputT, OutputT
from server.clients.elevenlabs_client import elevenlabs_api
from server.clients.usage import Subscription, SubscriptionInfo, Usage


class ElevenLabsClient(
    BaseClient[InputT, OutputT], SubscriptionInfo, platform="elevenlabs", api_key_env="ELEVENLABS_API_KEY"
):
    """Shared base for clients of ElevenLabs' models."""

    METERS = ("credits",)

    def subscription(self) -> Subscription:
        plan = elevenlabs_api.subscription(self.api_key())
        return Subscription(str(plan["tier"]), float(plan["character_limit"]))

    @staticmethod
    def credits(reported: float | None, expected: float) -> Usage:
        """A call's usage: the credits ElevenLabs reported, else what the call was expected to cost."""
        return {"credits": expected if reported is None else reported}
