"""Calls the OpenAI API over HTTP with JSON requests.

See https://developers.openai.com/api/reference/resources/images/methods/generate and .../edit.
"""

import json
import urllib.error
import urllib.request
from typing import Any

API_URL = "https://api.openai.com/v1"
# OpenAI says a complex image can take up to 2 minutes; this leaves room for a busy day.
TIMEOUT_SECONDS = 300


class OpenAIApiError(RuntimeError):
    """The OpenAI API couldn't be reached, refused the request, or answered without what was asked for."""


def post(path: str, body: dict[str, Any], key: str) -> dict[str, Any]:
    """The API's answer to a JSON request to path (such as "/images/generations")."""
    request = urllib.request.Request(
        API_URL + path,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        message = f"The OpenAI API refused {body.get('model')} (HTTP {error.code}): {_error_text(error)}"
        raise OpenAIApiError(message) from error
    except urllib.error.URLError as error:
        raise OpenAIApiError(f"The OpenAI API isn't reachable: {error.reason}") from error


def _error_text(error: urllib.error.HTTPError) -> str:
    """The error's message, with its code (such as moderation_blocked) when there is one."""
    try:
        details = json.load(error)["error"]
        message = details["message"]
    except (ValueError, KeyError, TypeError):
        return error.reason or "no details"
    code = details.get("code")
    return f"{message} ({code})" if code else message
