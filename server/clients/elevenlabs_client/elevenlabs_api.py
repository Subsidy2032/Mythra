"""Calls the ElevenLabs API over HTTP: text to speech, and the voices an account can use.

See https://elevenlabs.io/docs/api-reference/text-to-speech/convert and .../voices/search.
"""

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

API_URL = "https://api.elevenlabs.io"
# MP3, which the voice step saves its takes as, at the best quality every plan gets.
OUTPUT_FORMAT = "mp3_44100_128"
# The most voices one page of the list holds.
PAGE_SIZE = 100
TIMEOUT_SECONDS = 120


class ElevenLabsApiError(RuntimeError):
    """The ElevenLabs API couldn't be reached, or refused the request."""


def text_to_speech(key: str, voice_id: str, body: dict[str, Any]) -> bytes:
    """The MP3 of body's text spoken in the voice."""
    path = f"/v1/text-to-speech/{urllib.parse.quote(voice_id, safe='')}?output_format={OUTPUT_FORMAT}"
    return _request(key, path, body)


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
    request = urllib.request.Request(
        API_URL + path,
        data=None if body is None else json.dumps(body).encode(),
        headers={"xi-api-key": key, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        raise ElevenLabsApiError(f"ElevenLabs refused the request (HTTP {error.code}): {_error_text(error)}") from error
    except urllib.error.URLError as error:
        raise ElevenLabsApiError(f"ElevenLabs isn't reachable: {error.reason}") from error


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
