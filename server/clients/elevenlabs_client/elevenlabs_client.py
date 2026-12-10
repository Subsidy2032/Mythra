"""Shared base for ElevenLabs platform clients, which call its API (elevenlabs_api.py) with the key set on the settings
page.

Every call uses up the plan's credits, so each client reports the credits a call cost, and tells which plan the account
is on (SubscriptionInfo), for what a credit is worth (server/model_prices.toml).
"""

from datetime import UTC, datetime

from server.clients.api_keys import ApiKey, KeyCheck
from server.clients.base_client import BaseClient, InputT, OutputT
from server.clients.elevenlabs_client import elevenlabs_api
from server.clients.usage import Subscription, SubscriptionInfo, Usage


class ElevenLabsClient(
    BaseClient[InputT, OutputT],
    SubscriptionInfo,
    KeyCheck,
    platform="elevenlabs",
    api_key=ApiKey("ElevenLabs", "With the User: Read permission, which reading its plan needs"),
):
    """Shared base for clients of ElevenLabs' models."""

    METERS = ("credits",)

    @classmethod
    def check_key(cls, key: str) -> str | None:
        """Reads the account's plan, which costs nothing. A key without the permission to read it is still one
        ElevenLabs took (it says what's missing only once it knows whose key it is), but its calls can't be priced from
        the plan."""
        try:
            elevenlabs_api.subscription(key)
        except elevenlabs_api.ElevenLabsApiError as error:
            if error.status != "missing_permissions":
                raise
            return (
                "It doesn't have the User: Read permission, so Mythra can't read the plan to work out what calls "
                "cost; give it that permission to have them priced."
            )
        return None

    def subscription(self) -> Subscription:
        plan = elevenlabs_api.subscription(self.api_key())
        used, renews = plan.get("character_count"), plan.get("next_character_count_reset_unix")
        return Subscription(
            str(plan["tier"]),
            float(plan["character_limit"]),
            used=float(used) if isinstance(used, (int, float)) else None,
            renews_at=datetime.fromtimestamp(renews, UTC) if isinstance(renews, (int, float)) and renews else None,
        )

    @staticmethod
    def credits(reported: float | None, expected: float) -> Usage:
        """A call's usage: the credits ElevenLabs reported, else what the call was expected to cost."""
        return {"credits": expected if reported is None else reported}
