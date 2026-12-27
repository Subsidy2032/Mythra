"""Waiting out providers' rate limits: what a refusal for asking too much or too often (HTTP 429) says, how long to wait
after it, and asking again about a task that's paid for, after a failure that passes too.

When the request refused is the one that submits, the worker starts its target over (server/production/backoff.py).
Whatever is about a task already submitted, its status or its file, is asked for again in place (asked_again), since
starting over would pay for the task twice. So it is when the provider can't be reached or its servers fail for a
moment (ProviderError's passing), which a request that submits is never sent again after: it may have been taken.
"""

import logging
import math
import time
import urllib.error
from collections.abc import Callable
from email.utils import parsedate_to_datetime
from typing import Protocol

from server.clients.errors import LONGEST_WAIT, NO_ANSWER, ProviderError, RateLimit, not_reached
from server.logs import log_event

logger = logging.getLogger(__name__)

# The first wait after a refusal, in seconds, doubled with each refusal in a row: 10, 20, 40, 80 and 160 s, about 5
# minutes in all. A provider that says to wait longer is waited for as long as it says, up to errors.LONGEST_WAIT.
FIRST_WAIT = 10.0
MAX_WAITS = 5


class Headers(Protocol):
    """An answer's headers, whatever library read them, found by name in any case."""

    def get(self, name: str, /) -> str | None: ...


def rate_limit_of(status: int | None, headers: Headers | None, *, nothing_made: bool) -> RateLimit | None:
    """The rate limit an answer with an HTTP status says was reached, or None when its status isn't 429. nothing_made:
    whether the request is the one that submits (see RateLimit)."""
    return RateLimit(retry_after(headers), nothing_made) if status == 429 else None


def file_rate_limit(error: Exception) -> RateLimit | None:
    """The rate limit that kept a finished task's file from being downloaded, or None for any other problem."""
    if not isinstance(error, urllib.error.HTTPError):
        return None
    return rate_limit_of(error.code, error.headers, nothing_made=False)


def retry_after(headers: Headers | None) -> float | None:
    """The seconds an answer's headers say to wait, or None when they don't: retry-after-ms, else Retry-After, which is
    seconds or a date (one that has passed is no wait)."""
    if headers is None:
        return None
    milliseconds = seconds_of(headers.get("retry-after-ms"))
    if milliseconds is not None:
        return milliseconds / 1000
    said = headers.get("retry-after")
    seconds = seconds_of(said)
    if seconds is not None or said is None:
        return seconds
    try:
        return max(0.0, parsedate_to_datetime(said).timestamp() - time.time())
    except ValueError:
        return None


def wait_after(refusals: int, limit: RateLimit) -> float | None:
    """The seconds to wait after this many refusals in a row, the last one with limit; None to give up."""
    if refusals > MAX_WAITS or limit.too_long:
        return None
    return max(_doubled(refusals), limit.retry_after or 0)


def asked_again[T](ask: Callable[[], T], until: float) -> T:
    """What ask gets about a task that's paid for. A rate limit is waited out until time.monotonic() reaches until, and
    a failure that passes for LONGEST_WAIT from the first in a row, never past until. Then, or when the provider says to
    wait longer, the last error is raised, as any other is at once. Never for a request that submits."""
    tries = 0
    failing_until: float | None = None
    while True:
        try:
            return ask()
        except ProviderError as error:
            if error.rate_limit is None and not error.passing:
                raise
            now, said = time.monotonic(), 0.0
            if error.rate_limit is not None:
                # The provider answered, so a passing failure after it is the first in a row again.
                end, failing_until = until, None
                said = error.rate_limit.retry_after or 0.0
            else:
                if failing_until is None:
                    failing_until = min(until, now + LONGEST_WAIT)
                end = failing_until
            left = end - now
            if left <= 0 or said > left:
                raise
            tries += 1
            # The last wait is cut short, so it's asked once more before it's given up on.
            wait = min(max(_doubled(min(tries, MAX_WAITS)), said), left)
            log_event(logger, logging.WARNING, "asking again about a task", provider=error.provider, seconds=wait,
                      problem=_problem(error))
            time.sleep(wait)


def _problem(error: ProviderError) -> str:
    """What a request that's asked again met, in Mythra's words: the provider's own are logged only if it's given up
    on."""
    cause = error.__cause__
    return not_reached(cause) if isinstance(cause, NO_ANSWER) else "answered with an error"


def _doubled(refusals: int) -> float:
    return FIRST_WAIT * 2 ** (refusals - 1)


def seconds_of(said: str | None) -> float | None:
    """A length of time in seconds, as an answer writes it, or None when it isn't a number of zero or more."""
    try:
        number = float(said or "")
    except ValueError:
        return None
    return number if math.isfinite(number) and number >= 0 else None
