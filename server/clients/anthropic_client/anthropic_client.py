"""Shared base for Anthropic platform clients, which call the Claude API with the official SDK and the key set on the
settings page."""

import anthropic

from server.clients.api_keys import ApiKey, KeyCheck
from server.clients.base_client import BaseClient, InputT, OutputT
from server.clients.errors import ProviderError, http_kind, http_out_of_credit


class ClaudeApiError(ProviderError):
    """The Claude API couldn't be reached, or refused the request."""

    PROVIDER = "Claude"


class AnthropicClient(
    BaseClient[InputT, OutputT],
    KeyCheck,
    platform="anthropic",
    api_key=ApiKey("Anthropic", "A Claude API key, from the Claude Console"),
):
    """Shared base for clients of Anthropic's models."""

    @classmethod
    def check_key(cls, key: str) -> None:
        """Lists one model, which costs nothing (https://platform.claude.com/docs/en/api/models/list)."""
        try:
            anthropic.Anthropic(api_key=key).models.list(limit=1)
        except anthropic.APIStatusError as error:
            raise refusal(error, "the list of models") from error
        except anthropic.APIConnectionError as error:
            raise ClaudeApiError("busy", f"The Claude API isn't reachable: {error}") from error


def refusal(error: anthropic.APIStatusError, asked: str) -> ClaudeApiError:
    """The error for a request the Claude API refused, asking for asked (a model's ID)."""
    # Running out of credits is a 400 like a request that isn't valid, recognized by its wording.
    out_of_credit = "credit balance" in error.message.lower() or http_out_of_credit(error.status_code)
    kind = "setup" if out_of_credit else http_kind(error.status_code)
    detail = f"The Claude API refused {asked} (HTTP {error.status_code}): {error.message}"
    return ClaudeApiError(kind, detail, out_of_credit=out_of_credit)
