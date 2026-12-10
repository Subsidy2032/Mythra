"""Writes text with Claude, through the Claude API's Messages endpoint.

Both models always think before answering (adaptive thinking; their thinking isn't returned). How much they think
is set by effort: high for requests that ask for reasoning, such as a scene's script with its many rules, and low for
short ones, such as a suggestion. Claude takes no seed, and the API refuses sampling settings, so the same prompt
can give different replies.

A safety classifier can decline a request (a refusal). For Claude Opus 5.5 the API then retries it on the model
Anthropic recommends for that kind of refusal (fallbacks "default"); Claude Haiku 5.5 has no such fallback.

Each call reports the tokens the API billed (its usage): input and output tokens, the output including the thinking. A
refused or cut-off reply is billed too, so it's reported before the error is raised.
"""

from typing import Any

import anthropic
from anthropic.types.beta import BetaMessage, BetaUsage

from server.clients.anthropic_client.anthropic_client import AnthropicClient
from server.clients.errors import ProviderError, http_kind, http_out_of_credit
from server.clients.payloads import TextInput
from server.clients.usage import Usage
from server.constants.ai_platforms import Model, ModelType

# Room for the thinking as well as the reply: a script with many shots is long. Streamed, so a long reply doesn't
# time out.
MAX_TOKENS = 64000
EFFORT = {True: "high", False: "low"}
# Models whose refusals the API can retry on another model (server-side fallback).
FALLBACK_MODELS = {"claude-opus-5-5"}
FALLBACK_BETA = "server-side-fallback-2026-07-01"

_VERIFIED = "Verified against the Claude API reference bundled with Claude Code (cached 2026-10-06) on 2026-10-27."


class ClaudeRefusalError(ProviderError):
    """Claude declined the request, or stopped before finishing its reply."""

    PROVIDER = "Claude"


class ClaudeApiError(ProviderError):
    """The Claude API couldn't be reached, or refused the request."""

    PROVIDER = "Claude"


class AnthropicTextClient(AnthropicClient[TextInput, str], model_type=ModelType.TEXT):
    MODELS = (
        Model(
            "anthropic", "claude-opus-5-5", ModelType.TEXT,
            notes=f"{_VERIFIED} Always thinks; effort sets how much "
            "(default medium). No seed: sampling settings are refused. Refusals are retried on Anthropic's "
            "recommended model (fallbacks default).",
        ),
        Model(
            "anthropic", "claude-haiku-5-5", ModelType.TEXT,
            notes=f"{_VERIFIED} Thinks by default; effort sets how much (default medium). No seed: sampling "
            "settings are refused. No server-side fallback for refusals.",
        ),
    )

    def generate(self, input_data: TextInput, seed: int | None = None) -> str:
        client = anthropic.Anthropic(api_key=self.api_key())
        try:
            with client.beta.messages.stream(**request_params(self.model.id, input_data)) as stream:
                message = stream.get_final_message()
        except anthropic.APIStatusError as error:
            # Running out of credits is a 400 like a request that isn't valid, recognized by its wording.
            out_of_credit = "credit balance" in error.message.lower() or http_out_of_credit(error.status_code)
            kind = "setup" if out_of_credit else http_kind(error.status_code)
            raise ClaudeApiError(
                kind,
                f"The Claude API refused {self.model.id} (HTTP {error.status_code}): {error.message}",
                out_of_credit=out_of_credit,
            ) from error
        except anthropic.APIConnectionError as error:
            raise ClaudeApiError("busy", f"The Claude API isn't reachable: {error}") from error
        self.usage = billed(message.usage)
        return reply_text(message)


def request_params(model_id: str, input_data: TextInput) -> dict[str, Any]:
    params: dict[str, Any] = {
        "model": model_id,
        "max_tokens": MAX_TOKENS,
        "output_config": {"effort": EFFORT[input_data.reasoning]},
        "messages": [{"role": "user", "content": input_data.prompt}],
    }
    if model_id in FALLBACK_MODELS:
        params["betas"] = [FALLBACK_BETA]
        params["fallbacks"] = "default"
    return params


def billed(usage: BetaUsage) -> Usage:
    """The tokens a reply was billed for. Prompt caching isn't used, so cache tokens are only reported when there are
    any; they have no price yet (server/model_prices.toml), so such a call's cost shows as unknown rather than wrong."""
    used: Usage = {"input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens}
    if usage.cache_creation_input_tokens:
        used["cache_write_tokens"] = usage.cache_creation_input_tokens
    if usage.cache_read_input_tokens:
        used["cache_read_tokens"] = usage.cache_read_input_tokens
    return used


def reply_text(message: BetaMessage) -> str:
    """The reply's text, or an error when Claude declined or was cut off. Its thinking blocks are left out."""
    if message.stop_reason == "refusal":
        details = message.stop_details
        said = [details.category, details.explanation] if details is not None else []
        reason = ": ".join(part for part in said if part)
        detail = f"{message.model} declined the request" + (f" ({reason})" if reason else "")
        raise ClaudeRefusalError("refused", detail, details.explanation if details is not None else None)
    if message.stop_reason in ("max_tokens", "model_context_window_exceeded"):
        raise ClaudeRefusalError("failed", f"{message.model}'s reply was cut off ({message.stop_reason})")
    text = "".join(block.text for block in message.content if block.type == "text")
    if not text.strip():
        raise ClaudeRefusalError("failed", f"{message.model} gave no text (stop reason {message.stop_reason})")
    return text
