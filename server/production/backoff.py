"""Leaving a model alone after its provider refused a request for a rate limit, so the refused target can be started
again instead of failing its job.

The wait is the model's, or its group's (a limit's key, server/production/limits.py), not the target's: the next target
would be refused too, and refused requests can count toward the provider's limit (OpenAI says so in
https://developers.openai.com/api/docs/guides/rate-limits, read 2026-12-25). It's kept in the worker's memory: another
worker learns of the limit by having a request of its own refused, which makes nothing.

A generation can make several requests (a staged keyframe's layers): each one refused is told. When others of them were
made, it isn't started again, but the model is left alone all the same, for what uses it next.

    attempt = backoff.attempt(limit.key)   # as a generation starts
    backoff.refused(attempt, error)        # for each request of it refused: whether that's worth waiting out
    backoff.made(attempt)                  # for each request of it that succeeded
    backoff.reason(limit.key)              # why the model's targets wait now, or None
"""

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from server.clients.errors import LONGEST_WAIT, ProviderError, duration
from server.clients.rate_limits import wait_after


@dataclass(frozen=True)
class Attempt:
    """A generation of a limit's model, with what the model's refusals were as it started (see _Wait)."""

    key: str
    refusals: int = 0
    changes: int = 0


@dataclass
class _Wait:
    """How many refusals in a row a model has met, until when it's left alone, and what its targets are told.
    changes: how many times refusals has changed, so an attempt can tell whether it did since it started."""

    refusals: int = 0
    changes: int = 0
    until: float = 0.0
    reason: str = ""


class Backoff:
    """clock: the time in seconds, as time.monotonic() gives it. Attempts are taken as generations start, in the
    worker's main thread, and end in their own threads."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._waits: dict[str, _Wait] = {}
        self._lock = threading.Lock()

    def reason(self, key: str) -> str | None:
        """Why targets of a limit's models wait now, or None when they needn't. It stays the same for the whole wait,
        since a job's reasons are saved, and its page read again, whenever they change."""
        with self._lock:
            wait = self._current(key)
            return wait.reason if wait is not None and self._clock() < wait.until else None

    def attempt(self, key: str) -> Attempt:
        """A generation of a limit's model that starts now."""
        with self._lock:
            wait = self._current(key)
            return Attempt(key) if wait is None else Attempt(key, wait.refusals, wait.changes)

    def refused(self, attempt: Attempt, error: ProviderError, made_some: bool = False) -> bool:
        """Leave the model alone for a while after an attempt was refused, longer after each refusal in a row; False
        when it's been refused too many times, or for too long, to go on waiting, so the attempt fails. An attempt can
        have several requests refused: they count once, and the longest wait holds. made_some: whether it made something
        all the same, which starts the refusals over as made() does, so this one counts as the first in a row."""
        if error.rate_limit is None:
            return False
        with self._lock:
            # Forgotten while the attempt went on, its refusals carry on from the attempt: they're still in a row.
            wait = self._current(attempt.key) or _Wait(attempt.refusals, attempt.changes)
            if made_some:
                wait.refusals = 0
                wait.changes += 1
            # Attempts that started together and were refused together count once: the first of them counts, and the
            # others find the refusals changed since they started. So does one refused after another was made
            # meanwhile, which starts them over, so a model isn't given up on while it lets some through.
            first = wait.changes == attempt.changes
            refusals = wait.refusals + 1 if first else max(wait.refusals, 1)
            seconds = wait_after(refusals, error.rate_limit)
            if seconds is None:
                return False
            wait.refusals = refusals
            wait.changes += first
            until = self._clock() + seconds
            if until > wait.until:
                wait.until = until
                wait.reason = (
                    f"Waits for {attempt.key}: {error.provider} takes no more requests for now, so it's asked again "
                    f"within {duration(seconds)}"
                )
            self._waits[attempt.key] = wait
            return True

    def made(self, attempt: Attempt) -> None:
        """Start the refusals over, since the model took a request. A wait under way goes on."""
        with self._lock:
            wait = self._current(attempt.key)
            if wait is not None:
                wait.refusals = 0
                wait.changes += 1

    def _current(self, key: str) -> _Wait | None:
        """The model's refusals so far; forgotten once it's been LONGEST_WAIT since its last wait ended."""
        wait = self._waits.get(key)
        if wait is not None and self._clock() >= wait.until + LONGEST_WAIT:
            del self._waits[key]
            return None
        return wait
