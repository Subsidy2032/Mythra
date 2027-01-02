"""Calls the OpenAI API over HTTP with JSON requests.

See https://developers.openai.com/api/reference/resources/images/methods/generate and .../edit, and .../models for
checking a key.
"""

import json
import urllib.error
import urllib.request
from typing import Any

from server.clients.errors import (
    NO_ANSWER,
    ProblemKind,
    ProviderError,
    error_answer,
    http_kind,
    http_out_of_credit,
    http_passes,
    not_reached,
    passes,
)
from server.clients.rate_limits import rate_limit_of

API_URL = "https://api.openai.com/v1"
# OpenAI says a complex image can take up to 2 minutes; this leaves room for a busy day.
TIMEOUT_SECONDS = 300
# A request that makes nothing (a response's status, its cancel, the list of models) is answered at once. A status that
# isn't is asked for again for minutes, usually within the time a worker told to stop has (stop_grace_period in
# compose.yaml; see Waits in place in docs/backlog.md).
ASK_TIMEOUT_SECONDS = 60

# What an error's code says, where it says more than the HTTP status: running out of credits, or reaching a limit on
# spending, is a 429 like a rate limit. Those from credit_balance_exhausted on, and that the first may be the error's
# type instead, are from https://developers.openai.com/api/docs/guides/error-codes (read 2026-12-25), not met in a call.
CODE_KINDS: dict[str, ProblemKind] = {
    "moderation_blocked": "refused",
    "content_policy_violation": "refused",
    "insufficient_quota": "setup",
    "billing_hard_limit_reached": "setup",
    "invalid_api_key": "setup",
    "credit_balance_exhausted": "setup",
    "billing_not_active": "setup",
    "api_key_spend_limit_exceeded": "setup",
    "project_spend_limit_exceeded": "setup",
    "organization_spend_limit_exceeded": "setup",
    "organization_usage_limit_exceeded": "setup",
}
# The codes among those that say the account is out of credit, or of what it may spend.
OUT_OF_CREDIT_CODES = (
    "insufficient_quota",
    "billing_hard_limit_reached",
    "credit_balance_exhausted",
    "api_key_spend_limit_exceeded",
    "project_spend_limit_exceeded",
    "organization_spend_limit_exceeded",
    "organization_usage_limit_exceeded",
)
# The codes among those that say the key itself is refused. A 401 with another code isn't about the key (an IP allowlist
# is ip_not_authorized), and one without can be a permission it lacks (from the same page, read 2026-12-28, not met in a
# call).
REFUSED_KEY_CODES = ("invalid_api_key",)


class OpenAIApiError(ProviderError):
    """The OpenAI API couldn't be reached, refused the request, or answered without what was asked for."""

    PROVIDER = "OpenAI"


def post(path: str, body: dict[str, Any], key: str, *, submits: bool = True) -> dict[str, Any]:
    """The API's answer to a JSON request to path (such as "/images/generations"). submits: whether it asks for
    something to be made, rather than about what was asked for before."""
    return _request(path, key, body, str(body.get("model")), submits=submits)


def get(path: str, key: str) -> dict[str, Any]:
    """The API's answer to a GET of path (such as "/models")."""
    return _request(path, key, None, path.strip("/"), submits=False)


def _request(path: str, key: str, body: dict[str, Any] | None, asked: str, *, submits: bool) -> dict[str, Any]:
    """The API's answer to a request for asked (a model's ID, or what's listed), with body as JSON when there is
    one."""
    request = urllib.request.Request(
        API_URL + path,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
    )
    timeout = TIMEOUT_SECONDS if submits else ASK_TIMEOUT_SECONDS
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        code, message = _error_text(error)
        kind = CODE_KINDS.get(code or "") or http_kind(error.code)
        # OpenAI says so on a refusal that trying again won't change (its own SDKs obey it; not met in a call).
        hopeless = error.headers.get("x-should-retry") == "false"
        limit = None if hopeless else rate_limit_of(error.code, error.headers, nothing_made=submits)
        said = f"{message} ({code})" if code else message
        detail = f"The OpenAI API refused {asked} (HTTP {error.code}): {said}"
        out_of_credit = code in OUT_OF_CREDIT_CODES or http_out_of_credit(error.code)
        api_key = "refused" if code in REFUSED_KEY_CODES else None
        raise OpenAIApiError(kind, detail, message, out_of_credit=out_of_credit, api_key=api_key, rate_limit=limit,
                             passing=not hopeless and http_passes(error.code)) from error
    except NO_ANSWER as error:
        raise OpenAIApiError("busy", f"The OpenAI API {not_reached(error)}", passing=passes(error)) from error


def _error_text(error: urllib.error.HTTPError) -> tuple[str | None, str]:
    """The error's code (such as moderation_blocked), when there is one, and its message. An error of the type
    insufficient_quota has that as its code, whatever else its code says."""
    try:
        details = error_answer(error)["error"]
        message = details["message"]
    except (KeyError, TypeError):
        return None, error.reason or "no details"
    code = "insufficient_quota" if details.get("type") == "insufficient_quota" else details.get("code")
    return code if isinstance(code, str) else None, message
