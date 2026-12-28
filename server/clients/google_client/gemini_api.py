"""Calls the Gemini API's Interactions endpoint over HTTP.

See https://ai.google.dev/api/interactions-api, and https://ai.google.dev/api/models for checking a key.
"""

import json
import urllib.error
import urllib.request
from typing import Any

from server.clients.errors import (
    NO_ANSWER,
    ProblemKind,
    ProviderError,
    RateLimit,
    error_answer,
    http_kind,
    http_out_of_credit,
    http_refused_key,
    not_reached,
)
from server.clients.rate_limits import rate_limit_of, seconds_of

API_URL = "https://generativelanguage.googleapis.com/v1beta"
INTERACTIONS_URL = f"{API_URL}/interactions"
MODELS_URL = f"{API_URL}/models"
# A video takes from about 10 seconds to several minutes when the API is busy.
TIMEOUT_SECONDS = 900
LIST_TIMEOUT_SECONDS = 30


# What an error's status says, where it says more than the HTTP status: running out of quota is a 429 like a rate
# limit, and a key without access to a model is a 403 like any other.
STATUS_KINDS: dict[str, ProblemKind] = {
    "RESOURCE_EXHAUSTED": "busy",
    "PERMISSION_DENIED": "setup",
    "UNAUTHENTICATED": "setup",
    "FAILED_PRECONDITION": "setup",
}


# What an error's reason says, where it says more than its status: a key that isn't valid is a 400 INVALID_ARGUMENT like
# a request that isn't (https://cloud.google.com/apis/design/errors#error_info).
REASON_KINDS: dict[str, ProblemKind] = {
    "API_KEY_INVALID": "setup",
    "API_KEY_SERVICE_BLOCKED": "setup",
}


# How a safety block's message reads, where it comes back as a 400 like a request that isn't valid: "Request blocked
# due to safety violations", or for a picture of someone the model takes for a real person, "Input blocked: Sorry, we
# can't create videos with real people's names or likenesses" (with no status, 2026-12-25).
BLOCKED_WORDINGS = ("safety", "input blocked")


class GeminiApiError(ProviderError):
    """The Gemini API couldn't be reached, refused the request, or answered without what was asked for."""

    PROVIDER = "Google's Gemini"


def create_interaction(body: dict[str, Any], key: str) -> dict[str, Any]:
    """The finished interaction for a request that asks for one at once (not in the background or streamed)."""
    request = urllib.request.Request(
        INTERACTIONS_URL,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
    )
    return _answer(request, body["model"], TIMEOUT_SECONDS)


def list_models(key: str) -> dict[str, Any]:
    """The first page of models the key can use, one model long: what checking a key asks for."""
    request = urllib.request.Request(f"{MODELS_URL}?pageSize=1", headers={"x-goog-api-key": key})
    return _answer(request, "the list of models", LIST_TIMEOUT_SECONDS)


def _answer(request: urllib.request.Request, asked: str, timeout: float) -> dict[str, Any]:
    """The API's answer to a request for asked (a model's ID, or what's listed)."""
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        status, details, message = _error_text(error)
        said = f"HTTP {error.code}" + (f", {status}" if status else "")
        detail = f"The Gemini API refused {asked} ({said}): {message}"
        # A safety block can come back as an HTTP error like a request that isn't valid, recognized by its wording.
        if any(wording in message.lower() for wording in BLOCKED_WORDINGS):
            raise GeminiApiError("refused", detail, message.split(". ")[0]) from error
        kind = _kind(error.code, status, details)
        # Only the request that asks for something to be made has a body.
        limit = _rate_limit(error, details, submits=request.data is not None)
        out_of_credit = http_out_of_credit(error.code)
        api_key = "refused" if _refused_key(error.code, details) else None
        raise GeminiApiError(kind, detail, out_of_credit=out_of_credit, api_key=api_key, rate_limit=limit) from error
    except NO_ANSWER as error:
        raise GeminiApiError("busy", f"The Gemini API {not_reached(error)}") from error


def _kind(code: int, status: str | None, details: list[dict[str, Any]]) -> ProblemKind:
    """The kind of problem an error says: by the reasons its details give (such as API_KEY_INVALID), else its status,
    else its HTTP status."""
    for each in details:
        reason = each.get("reason")
        if isinstance(reason, str) and reason in REASON_KINDS:
            return REASON_KINDS[reason]
    return STATUS_KINDS.get(status or "") or http_kind(code)


def _refused_key(code: int, details: list[dict[str, Any]]) -> bool:
    """Whether an error says the key itself is refused: by its reason, or by a 401 that gives none. Any other reason is
    about something else, such as an API the key may not use (API_KEY_SERVICE_BLOCKED). From the documentation, read
    2026-12-28, not met in a call."""
    reasons = [each["reason"] for each in details if isinstance(each.get("reason"), str)]
    return "API_KEY_INVALID" in reasons or (not reasons and http_refused_key(code))


def _rate_limit(error: urllib.error.HTTPError, details: list[dict[str, Any]], *, submits: bool) -> RateLimit | None:
    """The rate limit a refusal says was reached, when its details show it's one that waiting gets past: they say how
    long to wait (a RetryInfo's retryDelay, such as "34s"), or name a quota per minute. None for anything else, which
    fails at once: a used-up day's quota says a few seconds too, but asking again then is refused all the same.

    Google doesn't document these details for this API: they're as developers report them (read 2026-12-25, not met in
    a call), with no Retry-After header."""
    quotas = [str(broken.get("quotaId", "")) for each in details for broken in _dicts(each.get("violations"))]
    delays = [delay for each in details if (delay := _delay(each.get("retryDelay"))) is not None]
    if any("PerDay" in quota for quota in quotas):
        return None
    if not delays and not any("PerMinute" in quota for quota in quotas):
        return None
    limit = rate_limit_of(error.code, error.headers, nothing_made=submits)
    if limit is None or limit.retry_after is not None or not delays:
        return limit
    return RateLimit(max(delays), limit.nothing_made)


def _delay(said: Any) -> float | None:
    """The seconds in a duration as Google writes one ("34.07s"), or None when it isn't one."""
    return seconds_of(said.removesuffix("s")) if isinstance(said, str) else None


def _dicts(value: Any) -> list[dict[str, Any]]:
    """The objects in a list of an answer's, or none when it isn't a list."""
    return [each for each in value if isinstance(each, dict)] if isinstance(value, list) else []


def _error_text(error: urllib.error.HTTPError) -> tuple[str | None, list[dict[str, Any]], str]:
    """The error's status (such as RESOURCE_EXHAUSTED), when there is one, its details, and its message."""
    try:
        details = error_answer(error)["error"]
        message = details["message"]
    except (KeyError, TypeError):
        return None, [], f"HTTP {error.code}"
    status = details.get("status")
    return status if isinstance(status, str) else None, _dicts(details.get("details")), message
