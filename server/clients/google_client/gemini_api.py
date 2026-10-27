"""Calls the Gemini API's Interactions endpoint over HTTP, with the key in GEMINI_API_KEY.

See https://ai.google.dev/api/interactions-api.
"""

import json
import urllib.error
import urllib.request
from typing import Any

from server.config import get_settings

INTERACTIONS_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
# A video takes from about 10 seconds to several minutes when the API is busy.
TIMEOUT_SECONDS = 900


class GeminiApiError(RuntimeError):
    """The Gemini API couldn't be reached, refused the request, or answered without what was asked for."""


def create_interaction(body: dict[str, Any]) -> dict[str, Any]:
    """The finished interaction for a request that asks for one at once (not in the background or streamed)."""
    key = get_settings().gemini_api_key
    if key is None:
        raise GeminiApiError("Set GEMINI_API_KEY in .env to use Google's models")
    request = urllib.request.Request(
        INTERACTIONS_URL,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "x-goog-api-key": key.get_secret_value()},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        raise GeminiApiError(f"The Gemini API refused {body['model']}: {_error_text(error)}") from error
    except urllib.error.URLError as error:
        raise GeminiApiError(f"The Gemini API isn't reachable: {error.reason}") from error


def _error_text(error: urllib.error.HTTPError) -> str:
    try:
        return json.load(error)["error"]["message"]
    except (ValueError, KeyError, TypeError):
        return f"HTTP {error.code}"
