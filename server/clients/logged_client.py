"""Wraps a client so every model call is logged: which model, how long it took, and whether it failed."""

import logging
import time
from typing import Any

from server.clients.base_client import BaseClient
from server.logs import log_event

logger = logging.getLogger(__name__)

# Prompts are only logged at debug level, shortened to this many characters.
PROMPT_PREVIEW_CHARS = 300


class LoggedClient:
    """seed: given to every call, for a model that takes one."""

    def __init__(self, client: BaseClient, seed: int | None = None) -> None:
        self.client = client
        self.model = client.model
        self.seed = seed

    def generate(self, input_data: Any) -> Any:
        model = str(self.model)
        prompt = _prompt_of(input_data)
        if prompt is not None:
            log_event(logger, logging.DEBUG, "model call prompt", model=model, prompt=_shorten(prompt))
        started = time.perf_counter()
        try:
            # Clients that don't take a seed are never given one, so they needn't accept it.
            if self.seed is None:
                output = self.client.generate(input_data)
            else:
                output = self.client.generate(input_data, seed=self.seed)
        except Exception as error:
            log_event(logger, logging.WARNING, "model call failed", model=model, seconds=_since(started),
                      error=f"{type(error).__name__}: {error}")
            raise
        log_event(logger, logging.INFO, "model call finished", model=model, seconds=_since(started),
                  prompt_chars=None if prompt is None else len(prompt), seed=self.seed)
        return output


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
