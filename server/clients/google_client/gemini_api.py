"""Calls the Gemini API's Interactions endpoint over HTTP.

See https://ai.google.dev/api/interactions-api.
"""

import json
import urllib.error
import urllib.request
from typing import Any

from server.clients.errors import ProblemKind, ProviderError, http_kind, http_out_of_credit, not_reached

INTERACTIONS_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
# A video takes from about 10 seconds to several minutes when the API is busy.
TIMEOUT_SECONDS = 900


# What an error's status says, where it says more than the HTTP status: running out of quota is a 429 like a rate
# limit, and a key without access to a model is a 403 like any other.
STATUS_KINDS: dict[str, ProblemKind] = {
    "RESOURCE_EXHAUSTED": "busy",
    "PERMISSION_DENIED": "setup",
    "UNAUTHENTICATED": "setup",
    "FAILED_PRECONDITION": "setup",
}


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
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        status, message = _error_text(error)
        said = f"HTTP {error.code}" + (f", {status}" if status else "")
        detail = f"The Gemini API refused {body['model']} ({said}): {message}"
        # A safety block can come back as an HTTP error like a request that isn't valid, recognized by its wording.
        if "safety" in message.lower():
            raise GeminiApiError("refused", detail, message.split(". ")[0]) from error
        kind = STATUS_KINDS.get(status or "") or http_kind(error.code)
        raise GeminiApiError(kind, detail, out_of_credit=http_out_of_credit(error.code)) from error
    except OSError as error:
        raise GeminiApiError("busy", f"The Gemini API {not_reached(error)}") from error


def _error_text(error: urllib.error.HTTPError) -> tuple[str | None, str]:
    """The error's status (such as RESOURCE_EXHAUSTED), when there is one, and its message."""
    try:
        details = json.load(error)["error"]
        message = details["message"]
    except (ValueError, KeyError, TypeError):
        return None, f"HTTP {error.code}"
    status = details.get("status")
    return status if isinstance(status, str) else None, message
