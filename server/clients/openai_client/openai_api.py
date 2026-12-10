"""Calls the OpenAI API over HTTP with JSON requests.

See https://developers.openai.com/api/reference/resources/images/methods/generate and .../edit, and .../models for
checking a key.
"""

import json
import urllib.error
import urllib.request
from typing import Any

from server.clients.errors import ProblemKind, ProviderError, http_kind, http_out_of_credit, not_reached

API_URL = "https://api.openai.com/v1"
# OpenAI says a complex image can take up to 2 minutes; this leaves room for a busy day.
TIMEOUT_SECONDS = 300


# What an error's code says, where it says more than the HTTP status: running out of credits is a 429 like a rate limit.
CODE_KINDS: dict[str, ProblemKind] = {
    "moderation_blocked": "refused",
    "content_policy_violation": "refused",
    "insufficient_quota": "setup",
    "billing_hard_limit_reached": "setup",
    "invalid_api_key": "setup",
}
# The codes among those that say the account is out of credit.
OUT_OF_CREDIT_CODES = ("insufficient_quota", "billing_hard_limit_reached")


class OpenAIApiError(ProviderError):
    """The OpenAI API couldn't be reached, refused the request, or answered without what was asked for."""

    PROVIDER = "OpenAI"


def post(path: str, body: dict[str, Any], key: str) -> dict[str, Any]:
    """The API's answer to a JSON request to path (such as "/images/generations")."""
    return _request(path, key, body, str(body.get("model")))


def get(path: str, key: str) -> dict[str, Any]:
    """The API's answer to a GET of path (such as "/models")."""
    return _request(path, key, None, path.strip("/"))


def _request(path: str, key: str, body: dict[str, Any] | None, asked: str) -> dict[str, Any]:
    """The API's answer to a request for asked (a model's ID, or what's listed), with body as JSON when there is
    one."""
    request = urllib.request.Request(
        API_URL + path,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        code, message = _error_text(error)
        kind = CODE_KINDS.get(code or "") or http_kind(error.code)
        said = f"{message} ({code})" if code else message
        detail = f"The OpenAI API refused {asked} (HTTP {error.code}): {said}"
        out_of_credit = code in OUT_OF_CREDIT_CODES or http_out_of_credit(error.code)
        raise OpenAIApiError(kind, detail, message, out_of_credit=out_of_credit) from error
    except OSError as error:
        raise OpenAIApiError("busy", f"The OpenAI API {not_reached(error)}") from error


def _error_text(error: urllib.error.HTTPError) -> tuple[str | None, str]:
    """The error's code (such as moderation_blocked), when there is one, and its message."""
    try:
        details = json.load(error)["error"]
        message = details["message"]
    except (ValueError, KeyError, TypeError):
        return None, error.reason or "no details"
    code = details.get("code")
    return code if isinstance(code, str) else None, message
