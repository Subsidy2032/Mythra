"""Shared base for Anthropic platform clients, which call the Claude API with the official SDK and the key set on the
settings page."""

from collections.abc import Callable
from typing import Any

import anthropic
import httpx2

from server.clients.api_keys import ApiKey, KeyCheck
from server.clients.base_client import BaseClient, InputT, OutputT
from server.clients.errors import (
    UNREADABLE,
    ProblemKind,
    ProviderError,
    http_kind,
    http_out_of_credit,
    http_refused_key,
    not_reached,
)
from server.clients.rate_limits import rate_limit_of

# The code of a 429 that isn't a rate limit: the account spent what its tier may in a month, so it goes on until the
# next one or a higher tier (https://platform.claude.com/docs/en/api/errors, read 2026-12-25, not met in a call).
SPEND_CAP_CODE = "enforced_spend_limit_reached"

# What a call raises when it gets no answer, or not a whole one: the SDK's own error when none began, and httpx2's and
# json's as they are for one that stops partway or can't be read, since the SDK leaves those from a streamed reply, and
# from a refusal to stream one, unwrapped.
NO_REPLY = (anthropic.APIConnectionError, httpx2.RequestError, *UNREADABLE)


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
            claude(key).models.list(limit=1)
        except anthropic.APIStatusError as error:
            raise refusal(error, "the list of models", submits=False) from error
        except NO_REPLY as error:
            raise no_reply(error) from error


def claude(key: str) -> anthropic.Anthropic:
    """The SDK's client, which tries again by itself after a dropped connection or an error of the API's servers, but
    not after a rate limit: it would sleep for as long as the API says, however long, with nothing to show for it and
    no way to cancel. The worker waits instead (see server/production/backoff.py)."""
    return anthropic.Anthropic(api_key=key, middleware=[_rate_limits_left_alone])


def _rate_limits_left_alone(request: Any, call_next: Callable[[Any], Any]) -> Any:
    """SDK middleware that marks a 429 as not to be tried again, as the API itself can: the SDK follows the answer's
    x-should-retry (https://platform.claude.com/docs/en/api/errors#retries)."""
    response = call_next(request)
    if response.status_code == 429:
        response.headers["x-should-retry"] = "false"
    return response


def refusal(error: anthropic.APIStatusError, asked: str, *, submits: bool) -> ClaudeApiError:
    """The error for a request the Claude API refused, or stopped answering, asking for asked (a model's ID). submits:
    whether it asked for something to be made."""
    status = error.status_code
    # Running out of credits is a 400 like a request that isn't valid, recognized by its wording.
    out_of_credit = (
        "credit balance" in error.message.lower() or http_out_of_credit(status) or _error_code(error) == SPEND_CAP_CODE
    )
    # An error can still come once the reply has begun, whose status was 200: the API overloaded or failing partway.
    # Part of the reply was made, so it's no rate limit to start over after.
    begun = status < 400
    kind: ProblemKind = "setup" if out_of_credit else "busy" if begun else http_kind(status)
    said = f"stopped its reply to {asked}" if begun else f"refused {asked} (HTTP {status})"
    detail = f"The Claude API {said}: {error.message}"
    limit = rate_limit_of(status, error.response.headers, nothing_made=submits)
    # A 401 is only ever about the key (its errors page, read 2026-12-28, not met in a call).
    api_key = "refused" if http_refused_key(status) else None
    return ClaudeApiError(kind, detail, out_of_credit=out_of_credit, api_key=api_key, rate_limit=limit)


def no_reply(error: Exception) -> ClaudeApiError:
    """The error for a call that got no answer, or not a whole one (NO_REPLY). It has no rate limit, so nothing starts
    it over: the reply may have been made, and charged for, all the same."""
    if isinstance(error, httpx2.RequestError):
        # Its text can have the answer's own words.
        said = f"stopped partway through its answer: {type(error).__name__}"
    elif isinstance(error, UNREADABLE):
        said = not_reached(error)
    else:
        said = f"isn't reachable: {error}"
    return ClaudeApiError("busy", f"The Claude API {said}")


def _error_code(error: anthropic.APIStatusError) -> str | None:
    """The code that says which of a type's causes an error has, in its answer's error.details, when there is one."""
    found: Any = error.body
    for name in ("error", "details", "error_code"):
        found = found.get(name) if isinstance(found, dict) else None
    return found if isinstance(found, str) else None
