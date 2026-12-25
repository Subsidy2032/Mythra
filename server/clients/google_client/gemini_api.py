"""Calls the Gemini API's Interactions endpoint over HTTP.

See https://ai.google.dev/api/interactions-api, and https://ai.google.dev/api/models for checking a key.
"""

import json
import urllib.error
import urllib.request
from typing import Any

from server.clients.errors import ProblemKind, ProviderError, http_kind, http_out_of_credit, not_reached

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
        status, reasons, message = _error_text(error)
        said = f"HTTP {error.code}" + (f", {status}" if status else "")
        detail = f"The Gemini API refused {asked} ({said}): {message}"
        # A safety block can come back as an HTTP error like a request that isn't valid, recognized by its wording.
        if any(wording in message.lower() for wording in BLOCKED_WORDINGS):
            raise GeminiApiError("refused", detail, message.split(". ")[0]) from error
        kind = _kind(error.code, status, reasons)
        raise GeminiApiError(kind, detail, out_of_credit=http_out_of_credit(error.code)) from error
    except OSError as error:
        raise GeminiApiError("busy", f"The Gemini API {not_reached(error)}") from error


def _kind(code: int, status: str | None, reasons: list[str]) -> ProblemKind:
    """The kind of problem an error says: by its reasons, else its status, else its HTTP status."""
    for reason in reasons:
        if reason in REASON_KINDS:
            return REASON_KINDS[reason]
    return STATUS_KINDS.get(status or "") or http_kind(code)


def _error_text(error: urllib.error.HTTPError) -> tuple[str | None, list[str], str]:
    """The error's status (such as RESOURCE_EXHAUSTED), when there is one, the reasons its details give (such as
    API_KEY_INVALID), and its message."""
    try:
        details = json.load(error)["error"]
        message = details["message"]
    except (ValueError, KeyError, TypeError):
        return None, [], f"HTTP {error.code}"
    status = details.get("status")
    extra = details.get("details")
    extra = extra if isinstance(extra, list) else []
    reasons = [each["reason"] for each in extra if isinstance(each, dict) and isinstance(each.get("reason"), str)]
    return status if isinstance(status, str) else None, reasons, message
