"""Wraps a client so every model call is logged (which model, how long it took, whether it failed) and reported with
what it used, for its cost (server/costs/)."""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from server.clients.base_client import BaseClient
from server.clients.errors import ProviderError
from server.clients.usage import Usage, size_of
from server.constants.ai_platforms import Model
from server.logs import log_event

logger = logging.getLogger(__name__)

# Prompts are only logged at debug level, shortened to this many characters.
PROMPT_PREVIEW_CHARS = 300


@dataclass(frozen=True)
class Call:
    """One call of a model: what it used, in its provider's units, and whether it succeeded. nothing_made: whether its
    provider refused it for a rate limit before making anything, so it cost nothing, whatever its model's price."""

    model: Model
    usage: Usage
    ok: bool
    nothing_made: bool = False


type OnCall = Callable[[Call], None]


class LoggedClient:
    """seed: given to every call, for a model that takes one. on_call: told of every call, successful or not.

    A call's usage is what its provider reported (BaseClient.usage); without a report, a successful call used what its
    request asks for (BaseClient.expected_usage), and a failed one nothing, since providers rarely charge for a failure
    they don't report.
    """

    def __init__(self, client: BaseClient, seed: int | None = None, on_call: OnCall | None = None) -> None:
        self.client = client
        self.model = client.model
        self.seed = seed
        self.on_call = on_call

    def generate(self, input_data: Any) -> Any:
        model = str(self.model)
        prompt = _prompt_of(input_data)
        if prompt is not None:
            log_event(logger, logging.DEBUG, "model call prompt", model=model, prompt=_shorten(prompt))
        started = time.perf_counter()
        self.client.usage = None
        try:
            # Clients that don't take a seed are never given one, so they needn't accept it.
            if self.seed is None:
                output = self.client.generate(input_data)
            else:
                output = self.client.generate(input_data, seed=self.seed)
        except Exception as error:
            log_event(logger, logging.WARNING, "model call failed", model=model, seconds=_since(started),
                      error=f"{type(error).__name__}: {error}")
            limit = error.rate_limit if isinstance(error, ProviderError) else None
            self._report(input_data, ok=False, nothing_made=limit is not None and limit.nothing_made)
            raise
        usage = self._report(input_data, ok=True)
        log_event(logger, logging.INFO, "model call finished", model=model, seconds=_since(started),
                  prompt_chars=None if prompt is None else len(prompt), seed=self.seed, usage=usage)
        return output

    def _report(self, input_data: Any, *, ok: bool, nothing_made: bool = False) -> Usage:
        usage = self.client.usage
        if usage is None:
            usage = self.client.expected_usage(size_of(input_data)) if ok else {}
        if self.on_call is not None:
            self.on_call(Call(self.model, dict(usage), ok, nothing_made))
        return usage


def _prompt_of(input_data: Any) -> str | None:
    """The text sent to the model: the input itself, or its prompt or text field."""
    if isinstance(input_data, str):
        return input_data
    for name in ("prompt", "text"):
        value = getattr(input_data, name, None)
        if isinstance(value, str):
            return value
    return None


def _shorten(text: str) -> str:
    return text if len(text) <= PROMPT_PREVIEW_CHARS else text[:PROMPT_PREVIEW_CHARS] + "…"


def _since(started: float) -> float:
    return round(time.perf_counter() - started, 3)
