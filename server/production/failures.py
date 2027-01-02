"""What the person making the film is told when something fails, and what the log gets instead.

The person is told what they can act on: what to change, that trying again later may work, or, for what only whoever
runs Mythra can fix, that it isn't them, with a reference to find the full story in the log by. What a provider, a
library or the code said in its own words goes to the log (see server/clients/errors.py for how providers' errors are
sorted).
"""

import secrets
from dataclasses import dataclass

from server.clients.base_client import PlatformNotRunError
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

    A provider's error is told by its kind (see ProviderError.message); an API key that isn't set, can't be read or was
    refused by the provider is expected, since the message says to set or check it in Settings, and so is a setup
    problem whose client gave advice, since the message says what to do (start Ollama, say). So is a model this process
    doesn't run (a demo's other platforms, a client whose libraries aren't installed): the reason is written for the
    person and says why. A StepError, and a ValueError, are problems with the project, written for the person (a shot
    without a voice, a line too long for the model), and are told as they are; one that reads a model's reply has the
    library's words for the log beside them (StepError.detail); a ValueError may still be a bug, so it's logged as one.
    Anything else is a problem in Mythra.
    """
    detail = str(error) or type(error).__name__
    if isinstance(error, ProviderError):
        # A key that isn't set, can't be read or was refused by the provider says where to set or check it, and advice
        # says what to do: nobody has to look in the log.
        if error.kind not in NEEDS_ATTENTION or error.api_key is not None or error.advice is not None:
            return Failure(error.message, detail, None, True)
        ref = new_reference()
        return Failure(f"{error.message} (ref {ref})", detail, ref, False)
    if isinstance(error, StepError):
        # A step's words are for the person; where it has others for the log (a model's reply that isn't valid, problem
        # by problem in the library's words), the log gets those.
        return Failure(detail, error.detail or detail, None, True)
    if isinstance(error, PlatformNotRunError):
        return Failure(detail, detail, None, True)
    ref = new_reference()
    if isinstance(error, ValueError):
        return Failure(f"{detail} (ref {ref})", detail, ref, False)
    return Failure(f"{UNEXPECTED} (ref {ref})", f"{type(error).__name__}: {detail}", ref, False)


@dataclass(frozen=True)
class KeyCheckResult:
    """What checking an API key with its provider found. works: the provider took it (True), refused it (False), or its
    answer didn't say (None); message: what the person is told; ref: for an answer whoever runs Mythra has to look
    into, its reference in the log."""

    works: bool | None
    message: str
    ref: str | None = None


def key_check(provider: str, error: ProviderError | None, note: str | None = None) -> KeyCheckResult:
    """What a key check tells the person: the provider took the key (error None, with the note its client had about
    it, or an account out of credit, which it took the key to say), refused it, couldn't be reached, or answered
    something else."""
    if error is None:
        return KeyCheckResult(True, f"{provider} took the key." + (f" {note}" if note else ""))
    if error.kind == "setup" and error.out_of_credit:
        return KeyCheckResult(True, f"{provider} took the key, but says Mythra's account with it is out of credit.")
    if error.kind == "setup":
        return KeyCheckResult(
            False, f"{provider} refused the key. Check that it was copied whole and is still active."
        )
    if error.kind == "busy":
        return KeyCheckResult(None, f"{provider} couldn't be reached to check the key. Try again in a few minutes.")
    ref = new_reference()
    return KeyCheckResult(None, f"{provider}'s answer didn't say whether the key works (ref {ref}).", ref)
