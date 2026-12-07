"""What the person making the film is told when something fails, and what the log gets instead.

The person is told what they can act on: what to change, that trying again later may work, or, for what only whoever
runs Mythra can fix, that it isn't them, with a reference to find the full story in the log by. What a provider or
the code said in its own words goes to the log (see server/clients/errors.py for how providers' errors are sorted).
"""

import secrets
from dataclasses import dataclass

from server.clients.errors import NEEDS_ATTENTION, ProviderError
from server.production.steps.base_step import StepError

# A problem in Mythra itself, which the person can't do anything about.
UNEXPECTED = "Something went wrong in Mythra. It's been logged."


@dataclass(frozen=True)
class Failure:
    """message: what the person is told; detail: what the log gets; ref: what both have, to find one from the other,
    when whoever runs Mythra has to look into it (None otherwise); expected: whether it's a problem with the project or
    the provider rather than in Mythra, logged as a warning without a traceback."""

    message: str
    detail: str
    ref: str | None
    expected: bool


def new_reference() -> str:
    """A short reference to a failure, given with its message and logged with it (see Failure)."""
    return secrets.token_hex(3)


def failure_of(error: BaseException) -> Failure:
    """How an error that stopped something is told and logged.

    A provider's error is told by its kind (see ProviderError.message). A StepError, and a ValueError, are problems
    with the project, written for the person (a shot without a voice, a line too long for the model), and are told as
    they are; a ValueError may still be a bug, so it's logged as one. Anything else is a problem in Mythra.
    """
    detail = str(error) or type(error).__name__
    if isinstance(error, ProviderError):
        if error.kind not in NEEDS_ATTENTION:
            return Failure(error.message, detail, None, True)
        ref = new_reference()
        return Failure(f"{error.message} (ref {ref})", detail, ref, False)
    if isinstance(error, StepError):
        return Failure(detail, detail, None, True)
    ref = new_reference()
    if isinstance(error, ValueError):
        return Failure(f"{detail} (ref {ref})", detail, ref, False)
    return Failure(f"{UNEXPECTED} (ref {ref})", f"{type(error).__name__}: {detail}", ref, False)
