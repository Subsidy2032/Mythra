"""Structured logging: fields that follow the current work, readable or JSON output, and setup.

Library code only gets loggers and calls log_event(). Entry points (commands, the future API) call
configure_logging() once. Fields set with log_context() are added to everything logged inside it:

    with log_context(project="night-signal", scene=1):
        log_event(logger, logging.INFO, "step finished", take=2)
"""

import json
import logging
import sys
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Any

from server.config import Settings, get_settings

# Parent of every server.* logger; configure_logging() attaches its handler here.
ROOT_LOGGER = "server"

# Read-only, since every context shares the default: log_context() sets a new mapping instead of changing it.
_context: ContextVar[Mapping[str, Any]] = ContextVar("log_context", default=MappingProxyType({}))


@contextmanager
def log_context(**fields: Any) -> Iterator[None]:
    """Add fields to everything logged inside the block; nested blocks add to the outer ones."""
    token = _context.set({**_context.get(), **fields})
    try:
        yield
    finally:
        _context.reset(token)


def log_event(
    logger: logging.Logger,
    level: int,
    message: str,
    *,
    exc_info: bool | BaseException = False,
    stacklevel: int = 1,
    **fields: Any,
) -> None:
    """Log a message with fields, on top of the current context's fields. Fields set to None are left out.

    exc_info and stacklevel work as in logging: exc_info adds the traceback of the exception being handled (True) or
    of one caught earlier; raise stacklevel in helpers that wrap this, so records point at their caller.
    """
    if not logger.isEnabledFor(level):
        return
    merged = {key: value for key, value in {**_context.get(), **fields}.items() if value is not None}
    logger.log(level, message, exc_info=exc_info, extra={"fields": merged}, stacklevel=stacklevel + 1)


class TextFormatter(logging.Formatter):
    """`2026-10-16 11:05:01 INFO server.production.pipeline: step finished scene=1 take=2`, and under it the traceback
    of a record that has one, each of its lines after four spaces."""

    def format(self, record: logging.LogRecord) -> str:
        time = datetime.fromtimestamp(record.created).strftime("%Y-%m-%d %H:%M:%S")
        line = f"{time} {record.levelname} {record.name}: {record.getMessage()}"
        fields = getattr(record, "fields", {})
        if fields:
            line += " " + " ".join(f"{key}={_text_value(value)}" for key, value in fields.items())
        if record.exc_info:
            line += "\n" + _text_traceback(self.formatException(record.exc_info))
        return line


class JsonFormatter(logging.Formatter):
    """One JSON object per line, for log collectors."""

    def format(self, record: logging.LogRecord) -> str:
        data = {
            **getattr(record, "fields", {}),
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            data["error"] = self.formatException(record.exc_info)
        return json.dumps(data, default=str)


def configure_logging(settings: Settings | None = None) -> None:
    """Send server logs to stderr with the level and format from the settings. Safe to call again."""
    settings = settings or get_settings()
    logger = logging.getLogger(ROOT_LOGGER)
    for handler in [handler for handler in logger.handlers if isinstance(handler, _ServerHandler)]:
        logger.removeHandler(handler)
    handler = _ServerHandler(sys.stderr)
    handler.setFormatter(JsonFormatter() if settings.mythra_log_format == "json" else TextFormatter())
    logger.addHandler(handler)
    logger.setLevel(settings.mythra_log_level)
    logger.propagate = False


class _ServerHandler(logging.StreamHandler):
    """The handler configure_logging() adds, so calling it again replaces it instead of adding another."""


def _text_value(value: Any) -> str:
    """A field's value as the text format writes it: as it is, or in quotes as JSON writes a string when it's empty,
    has a space, a quote or an "=", or has a character that isn't printable (a control character, a line separator,
    one that turns the text's direction). The value can be a request's text, a provider's or a model's, and a terminal
    showing the log would follow an escape character written as it is."""
    if isinstance(value, float):
        value = round(value, 3)
    text = str(value)
    if not text or not text.isprintable() or any(character.isspace() or character in '"=' for character in text):
        return json.dumps(text)
    return text


# What each line of a traceback starts with in the text format; a line of the log's own starts with its time.
_TRACEBACK_INDENT = "    "


def _text_traceback(text: str) -> str:
    """A traceback as the text format writes it: each of its lines after four spaces, its tabs as they are, and every
    other character that isn't printable as JSON's escape for it, as in a value, since an exception's message can have
    the same text in it. A line of the log's own starts with its time, so what follows a line break in a message, or
    in a note added to it, is still a line of the traceback, whatever it says."""
    escaped = "".join(
        character if character.isprintable() or character in "\n\t" else json.dumps(character)[1:-1]
        for character in text
    )
    return _TRACEBACK_INDENT + escaped.replace("\n", "\n" + _TRACEBACK_INDENT)
