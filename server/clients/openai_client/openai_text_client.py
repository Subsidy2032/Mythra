"""Writes text with OpenAI's GPT-6.3 Astra, through the Responses API: a scene's script, a location's set (from its
reference images, which it reads) or a scene's staging.

The reply is asked for as plain text, as every text model's is: a step that wants JSON says so in its prompt and reads
it tolerantly (a surrounding code fence is fine). How much the model reasons is set by effort: high for requests that
ask for reasoning, low for short ones. It takes no seed.

A request reasoning at high effort over images (a location's set) can take longer than an HTTP request is held open
for (one timed out after 5 minutes on 2026-12-22), so it's made in background mode: the API answers at once with the
response's ID, and the client asks for it every few seconds until it's done, or cancels it after MAX_SECONDS
(https://developers.openai.com/api/docs/guides/background). Background mode keeps the response for a while even
without store, which the request leaves off.

Each answer says how many tokens it used: input (part of it read from OpenAI's cache, at a lower price) and output,
which includes the reasoning. An answer cut short or refused is billed too, so its usage is reported before the error
is raised.
"""

import base64
import functools
import time
import urllib.parse
from contextlib import suppress
from typing import Any

from server.clients.image_files import image_type
from server.clients.openai_client import openai_api
from server.clients.openai_client.openai_client import OpenAIClient
from server.clients.payloads import TextInput
from server.clients.rate_limits import asked_again
from server.clients.usage import Usage
from server.constants.ai_platforms import Model, ModelType

EFFORT = {True: "high", False: "low"}
# Room for the reasoning as well as the reply (the model writes up to 128K tokens).
MAX_OUTPUT_TOKENS = 64000
# How often a background response is asked for while it runs, and how long it may run before it's cancelled.
POLL_SECONDS = 3.0
MAX_SECONDS = 30 * 60
# Its statuses while it runs; any other is final.
RUNNING = ("queued", "in_progress")
# The most images Mythra sends with a prompt: a location's reference images, for its set (the API takes 1,500).
MAX_IMAGES = 20

_VERIFIED = (
    "Verified against https://developers.openai.com/api/reference/resources/responses/methods/create, the "
    "structured outputs and images guides, and the model's page on 2026-12-22, not yet by a call through this client "
    "(the 2026-12-21 staging test called it from a script: a set in one call, 104 s, $0.35; through this client, a "
    "set at high effort ran past 5 minutes on 2026-12-22, so it's made in background mode). Reads images (text, "
    "image and audio in). No seed. $8 / $0.40 cached / $40 per million tokens up to 272K input tokens."
)


class OpenAITextClient(OpenAIClient[TextInput, str], model_type=ModelType.TEXT):
    METERS = ("input_tokens", "cache_read_tokens", "output_tokens")
    MODELS = (
        Model(
            "openai", "gpt-6.3-astra", ModelType.TEXT, max_reference_images=MAX_IMAGES,
            notes=f"{_VERIFIED} OpenAI's most capable model; it built a whole set well in the staging test.",
        ),
    )

    def generate(self, input_data: TextInput, seed: int | None = None) -> str:
        key = self.api_key()
        answer = openai_api.post("/responses", request_body(self.model.id, input_data), key)
        answer = finished(answer, key)
        self.usage = billed(answer)
        return reply_text(answer)


def finished(answer: dict[str, Any], key: str) -> dict[str, Any]:
    """A background response once it's done, asked for every POLL_SECONDS; cancelled, with an error, when it runs
    past MAX_SECONDS. It's paid for, so asking for it again after a rate limit goes on until then too, or until OpenAI
    says to wait longer than that, and after a failure that passes for a few minutes (asked_again); both for a
    minute at most in a suggestion (asking_briefly). It's cancelled whenever it's given up on, since nobody would read
    it."""
    deadline = time.monotonic() + MAX_SECONDS
    path = f"/responses/{urllib.parse.quote(str(answer.get('id', '')), safe='')}"
    ask = functools.partial(openai_api.get, path, key)
    while answer.get("status") in RUNNING:
        if time.monotonic() > deadline:
            _cancel(path, key)
            reason = f"it didn't finish within {MAX_SECONDS // 60} minutes, so it was cancelled"
            raise openai_api.OpenAIApiError("failed", f"{answer.get('model')}: {reason}", reason)
        time.sleep(POLL_SECONDS)
        try:
            answer = asked_again(ask, deadline)
        except Exception:
            _cancel(path, key)
            raise
    return answer


def _cancel(path: str, key: str) -> None:
    """Cancel a response that's given up on, so it stops costing; a cancel that fails changes nothing for the call,
    which failed anyway."""
    with suppress(Exception):
        openai_api.post(f"{path}/cancel", {}, key, submits=False)


def request_body(model_id: str, input_data: TextInput) -> dict[str, Any]:
    """The request: the images, each labelled with its number as the prompt names them, then the prompt."""
    content: list[dict[str, Any]] = []
    for number, image in enumerate(input_data.images, start=1):
        content.append({"type": "input_text", "text": f"Image {number}:"})
        content.append({"type": "input_image", "detail": "high",
                        "image_url": f"data:{image_type(image)};base64,{base64.b64encode(image).decode()}"})
    content.append({"type": "input_text", "text": input_data.prompt})
    return {
        "model": model_id,
        "input": [{"role": "user", "content": content}],
        "reasoning": {"effort": EFFORT[input_data.reasoning]},
        "max_output_tokens": MAX_OUTPUT_TOKENS,
        # Answered at once with its ID, and asked for until it's done (see finished).
        "background": True,
        # Mythra keeps what it needs; OpenAI needn't keep the request (beyond what background mode keeps for a while).
        "store": False,
    }


def billed(answer: dict[str, Any]) -> Usage | None:
    """The tokens the answer says it used, the cached part of the input apart; None if it doesn't say."""
    usage = answer.get("usage")
    if not isinstance(usage, dict):
        return None
    cached = (usage.get("input_tokens_details") or {}).get("cached_tokens", 0) or 0
    used: Usage = {"input_tokens": usage.get("input_tokens", 0) - cached,
                   "output_tokens": usage.get("output_tokens", 0)}
    if cached:
        used["cache_read_tokens"] = cached
    return used


def reply_text(answer: dict[str, Any]) -> str:
    """The answer's text, or an error when the model refused, stopped short or gave none. Its reasoning is left out."""
    parts = [
        part
        for item in answer.get("output") or []
        if item.get("type") == "message"
        for part in item.get("content") or []
    ]
    refusal = next((part.get("refusal") for part in parts if part.get("type") == "refusal"), None)
    if refusal:
        raise openai_api.OpenAIApiError("refused", f"{answer.get('model')} declined the request: {refusal}", refusal)
    error = answer.get("error")
    if answer.get("status") == "failed" or error:
        said = error.get("message") if isinstance(error, dict) else None
        raise openai_api.OpenAIApiError("failed", f"{answer.get('model')} failed: {said or 'no details'}", said)
    if answer.get("status") in ("canceled", "cancelled"):
        raise openai_api.OpenAIApiError("failed", f"{answer.get('model')}'s response was cancelled")
    if answer.get("status") == "incomplete":
        reason = (answer.get("incomplete_details") or {}).get("reason")
        kind = "refused" if reason == "content_filter" else "failed"
        raise openai_api.OpenAIApiError(kind, f"{answer.get('model')}'s reply was cut off ({reason})")
    text = "".join(part.get("text", "") for part in parts if part.get("type") == "output_text")
    if not text.strip():
        raise openai_api.OpenAIApiError("failed", f"{answer.get('model')} gave no text (status {answer.get('status')})")
    return text
