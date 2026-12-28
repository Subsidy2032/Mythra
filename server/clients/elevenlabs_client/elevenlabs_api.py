"""Calls the ElevenLabs API over HTTP: speech, music, sound effects, the voices an account can use, and its plan.

See https://elevenlabs.io/docs/api-reference/text-to-speech/convert, .../music/compose,
.../text-to-sound-effects/convert, .../voices/search and .../user/subscription/get.
"""

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from server.clients.errors import (
    NO_ANSWER,
    UNREADABLE,
    ProblemKind,
    ProviderError,
    error_answer,
    http_kind,
    http_out_of_credit,
    not_reached,
)
from server.clients.rate_limits import rate_limit_of

API_URL = "https://api.elevenlabs.io"
# MP3, which the voice, music and sound steps save their takes as, at the best quality every plan gets.
OUTPUT_FORMAT = "mp3_44100_128"
# The most voices one page of the list holds.
PAGE_SIZE = 100
TIMEOUT_SECONDS = 120
# A track of several minutes takes longer to compose than a line takes to speak.
MUSIC_TIMEOUT_SECONDS = 600


# What an error's detail.status says, where it says more than the HTTP status: a quota_exceeded comes as a 401, and a
# music prompt naming an artist or a song as a 400 bad_prompt, with a suggestion of what to ask for instead.
STATUS_KINDS: dict[str, ProblemKind] = {
    "quota_exceeded": "setup",
    "invalid_api_key": "setup",
    "missing_permissions": "setup",
    "payment_required": "setup",
    "detected_unusual_activity": "setup",
    "too_many_concurrent_requests": "busy",
    "system_busy": "busy",
    "rate_limit_exceeded": "busy",
    "bad_prompt": "refused",
}
# The statuses among those that say the account is out of credit.
OUT_OF_CREDIT_STATUSES = ("quota_exceeded", "payment_required")
# The statuses among those that say the key itself is refused. A 401 alone doesn't: a used-up quota and a permission the
# key lacks are 401s too (from the documentation, read 2026-12-28, not met in a call).
REFUSED_KEY_STATUSES = ("invalid_api_key",)


class ElevenLabsApiError(ProviderError):
    """The ElevenLabs API couldn't be reached, or refused the request. status: its answer's detail.status, or its
    detail.code without one, such as missing_permissions, when it gave either."""

    PROVIDER = "ElevenLabs"
    status: str | None = None


@dataclass(frozen=True)
class Audio:
    data: bytes
    # The credits the request used, from its character-cost header; None when the answer doesn't say.
    credits: float | None


def text_to_speech(key: str, voice_id: str, body: dict[str, Any]) -> Audio:
    """The MP3 of body's text spoken in the voice, with what it cost."""
    return _audio(key, f"/v1/text-to-speech/{urllib.parse.quote(voice_id, safe='')}", body)


def compose_music(key: str, body: dict[str, Any]) -> Audio:
    """The MP3 of music composed from body's prompt, with what it cost."""
    return _audio(key, "/v1/music", body, MUSIC_TIMEOUT_SECONDS)


def sound_effect(key: str, body: dict[str, Any]) -> Audio:
    """The MP3 of a sound effect made from body's text, with what it cost."""
    return _audio(key, "/v1/sound-generation", body)


def _audio(key: str, path: str, body: dict[str, Any], timeout: float = TIMEOUT_SECONDS) -> Audio:
    data, headers = _exchange(key, f"{path}?output_format={OUTPUT_FORMAT}", body, timeout)
    return Audio(data, _number(headers.get("character-cost")))


def subscription(key: str) -> dict[str, Any]:
    """The account's plan: its tier, and how many credits it allows a period (character_limit), among others."""
    return _request(key, "/v1/user/subscription")


def voices(key: str) -> list[dict[str, Any]]:
    """Every voice the account can use (its own, and ElevenLabs' default ones), page by page."""
    found: list[dict[str, Any]] = []
    token = None
    while True:
        query = {"page_size": PAGE_SIZE} | ({"next_page_token": token} if token else {})
        page = _request(key, f"/v2/voices?{urllib.parse.urlencode(query)}")
        found += page.get("voices", [])
        token = page.get("next_page_token")
        if not page.get("has_more") or not token:
            return found


def _request(key: str, path: str) -> Any:
    """The JSON in the answer to a request that makes nothing."""
    data, _ = _exchange(key, path)
    try:
        return json.loads(data)
    except UNREADABLE as error:
        raise ElevenLabsApiError("busy", f"ElevenLabs {not_reached(error)}") from error


def _exchange(
    key: str, path: str, body: dict[str, Any] | None = None, timeout: float = TIMEOUT_SECONDS
) -> tuple[bytes, Mapping[str, str]]:
    """The answer's body and headers. Only a request that asks for something to be made has a body."""
    request = urllib.request.Request(
        API_URL + path,
        data=None if body is None else json.dumps(body).encode(),
        headers={"xi-api-key": key, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read(), response.headers or {}
    except urllib.error.HTTPError as error:
        status, text = _error_text(error)
        kind = STATUS_KINDS.get(status or "") or http_kind(error.code)
        out_of_credit = status in OUT_OF_CREDIT_STATUSES or http_out_of_credit(error.code)
        detail = f"ElevenLabs refused the request (HTTP {error.code}): {text}"
        limit = rate_limit_of(error.code, error.headers, nothing_made=body is not None)
        api_key = "refused" if status in REFUSED_KEY_STATUSES else None
        refusal = ElevenLabsApiError(
            kind, detail, text, out_of_credit=out_of_credit, api_key=api_key, rate_limit=limit
        )
        refusal.status = status
        raise refusal from error
    except NO_ANSWER as error:
        raise ElevenLabsApiError("busy", f"ElevenLabs {not_reached(error)}") from error


def _number(value: str | None) -> float | None:
    try:
        return None if value is None else float(value)
    except ValueError:
        return None


def _error_text(error: urllib.error.HTTPError) -> tuple[str | None, str]:
    """The error's detail.status, or its detail.code when it has no status, and its message: detail.message for most
    errors, or each problem's msg for a request that isn't valid. ElevenLabs' documentation calls status a
    legacy field, and gives invalid_api_key as a code (read 2026-12-28; an answer with only a code wasn't met in a
    call)."""
    try:
        detail = error_answer(error)["detail"]
    except (KeyError, TypeError):
        return None, error.reason or "no details"
    if isinstance(detail, dict):
        status = next((said for said in (detail.get("status"), detail.get("code")) if isinstance(said, str)), None)
        return status, str(detail.get("message") or detail)
    if isinstance(detail, list):
        return None, "; ".join(str(problem.get("msg", problem)) for problem in detail if isinstance(problem, dict))
    return None, str(detail)
