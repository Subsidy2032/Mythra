"""Calls the ElevenLabs API over HTTP: text to speech, the voices an account can use, and its plan.

See https://elevenlabs.io/docs/api-reference/text-to-speech/convert, .../voices/search and .../user/subscription/get.
"""

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

API_URL = "https://api.elevenlabs.io"
# MP3, which the voice step saves its takes as, at the best quality every plan gets.
OUTPUT_FORMAT = "mp3_44100_128"
# The most voices one page of the list holds.
PAGE_SIZE = 100
TIMEOUT_SECONDS = 120


class ElevenLabsApiError(RuntimeError):
    """The ElevenLabs API couldn't be reached, or refused the request."""


@dataclass(frozen=True)
class Speech:
    audio: bytes
    # The credits the request used, from its character-cost header; None when the answer doesn't say.
    credits: float | None


def text_to_speech(key: str, voice_id: str, body: dict[str, Any]) -> Speech:
    """The MP3 of body's text spoken in the voice, with what it cost."""
    path = f"/v1/text-to-speech/{urllib.parse.quote(voice_id, safe='')}?output_format={OUTPUT_FORMAT}"
    audio, headers = _exchange(key, path, body)
    return Speech(audio, _number(headers.get("character-cost")))


def subscription(key: str) -> dict[str, Any]:
    """The account's plan: its tier, and how many credits it allows a period (character_limit), among others."""
    return json.loads(_request(key, "/v1/user/subscription"))


def voices(key: str) -> list[dict[str, Any]]:
    """Every voice the account can use (its own, and ElevenLabs' default ones), page by page."""
    found: list[dict[str, Any]] = []
    token = None
    while True:
        query = {"page_size": PAGE_SIZE} | ({"next_page_token": token} if token else {})
        page = json.loads(_request(key, f"/v2/voices?{urllib.parse.urlencode(query)}"))
        found += page.get("voices", [])
        token = page.get("next_page_token")
        if not page.get("has_more") or not token:
            return found


def _request(key: str, path: str, body: dict[str, Any] | None = None) -> bytes:
    return _exchange(key, path, body)[0]


def _exchange(key: str, path: str, body: dict[str, Any] | None = None) -> tuple[bytes, Mapping[str, str]]:
    """The answer's body and headers."""
    request = urllib.request.Request(
        API_URL + path,
        data=None if body is None else json.dumps(body).encode(),
        headers={"xi-api-key": key, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return response.read(), response.headers or {}
    except urllib.error.HTTPError as error:
        raise ElevenLabsApiError(f"ElevenLabs refused the request (HTTP {error.code}): {_error_text(error)}") from error
    except urllib.error.URLError as error:
        raise ElevenLabsApiError(f"ElevenLabs isn't reachable: {error.reason}") from error


def _number(value: str | None) -> float | None:
    try:
        return None if value is None else float(value)
    except ValueError:
        return None


def _error_text(error: urllib.error.HTTPError) -> str:
    """The error's message: detail.message for most errors, or each problem's msg for a request that isn't valid."""
    try:
        detail = json.load(error)["detail"]
    except (ValueError, KeyError, TypeError):
        return error.reason or "no details"
    if isinstance(detail, dict):
        return str(detail.get("message") or detail)
    if isinstance(detail, list):
        return "; ".join(str(problem.get("msg", problem)) for problem in detail if isinstance(problem, dict))
    return str(detail)
