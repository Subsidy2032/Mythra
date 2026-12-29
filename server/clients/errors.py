"""What went wrong when a provider's API couldn't make what it was asked for, sorted by who can do something about it.

Each provider's API module raises a subclass of ProviderError, saying which kind of problem it is from what the
provider answered (its HTTP status, and its own error codes where they say more). str() of one is what the provider
said, for the logs and whoever runs Mythra; message is what the person making the film is told, which leaves the
provider's own words out unless they're the only way to know what to change (why it refused, or why its task failed).
"""

import http.client
import json
import math
import ssl
import urllib.error
from dataclasses import dataclass
from typing import Any, ClassVar, Literal

# refused: the provider won't make this (its content rules, say): the person can change what it's asked for.
# busy: rate limited, overloaded, timed out or unreachable: trying again later may work.
# setup: Mythra's account or setup with the provider (its key, its credits, a model not installed): whoever runs
#   Mythra has to fix it.
# invalid: the provider didn't accept the request Mythra built: a problem in Mythra.
# failed: the provider took the request and couldn't make it, or gave back something unusable: trying again may work.
ProblemKind = Literal["refused", "busy", "setup", "invalid", "failed"]

# Kinds whoever runs Mythra has to look into: logged as errors, and told to the person with a reference to the log,
# unless the message already says what to do (see failure_of in server/production/failures.py).
NEEDS_ATTENTION: tuple[ProblemKind, ...] = ("setup", "invalid")

# The longest, in seconds, a provider's rate limit is waited out, and a task that's paid for is asked about again after
# failures that pass (rate_limits.py): past it, what was asked for fails, and the person is told when to try again.
LONGEST_WAIT = 5 * 60

# What urllib and json raise when a request gets no answer, or not a whole one. IncompleteRead, an answer that stops
# partway, isn't an OSError.
UNREADABLE = (json.JSONDecodeError, UnicodeDecodeError)
NO_ANSWER = (OSError, http.client.HTTPException, *UNREADABLE)


@dataclass(frozen=True)
class RateLimit:
    """A refusal for asking too much or too often (HTTP 429), not for what was asked for or the account's credit.
    retry_after: the seconds the provider says to wait, when it says; nothing_made: whether the request refused is the
    one that asks for something to be made, so it can be asked for again from the start. A refusal about a task already
    submitted (its status, its file) never is: starting over would pay for it twice."""

    retry_after: float | None = None
    nothing_made: bool = False

    @property
    def too_long(self) -> bool:
        """Whether the provider says to wait longer than Mythra does."""
        return (self.retry_after or 0) > LONGEST_WAIT


class ProviderError(RuntimeError):
    """A provider couldn't make what it was asked for. detail: what it said (str() of the error); reason: its own
    words on why, when they're the only way to know what to change (only kept for refused and failed); provider: its
    name, where the class doesn't say it (PROVIDER); out_of_credit: whether the provider said Mythra's account ran out
    of credit or quota, or is in arrears (only kept for setup), so the person is told what has to be done; api_key:
    that the platform's API key isn't set ("missing"), can't be read ("unreadable") or was refused by the provider
    ("refused": the key itself, not what it may do, the account or where it's used from), which the person can fix on
    the settings page (only kept for setup, and not when the account is out of credit); advice: what to do about a
    problem with the setup, or one that trying again may not solve, when the client knows: whole sentences in Mythra's
    own words, never the provider's, since the person is told them after a colon (only kept for setup and busy);
    rate_limit: what the provider said when it refused for asking too much or too often, which can be waited out (only
    kept for busy, so a 429 about the account's credit has none); passing: whether the provider's servers, or the way to
    them, only failed for the moment (only kept for busy).
    A request is asked again after one only when it's about a task already submitted (asked_again in rate_limits.py):
    one that submits may have been taken, and paid for, all the same."""

    # The provider's name, as the person making the film knows it.
    PROVIDER: ClassVar[str] = "The model's provider"

    def __init__(
        self,
        kind: ProblemKind,
        detail: str,
        reason: str | None = None,
        *,
        provider: str | None = None,
        out_of_credit: bool = False,
        api_key: Literal["missing", "unreadable", "refused"] | None = None,
        advice: str | None = None,
        rate_limit: RateLimit | None = None,
        passing: bool = False,
    ) -> None:
        super().__init__(detail)
        self.kind: ProblemKind = kind
        self.provider = provider or self.PROVIDER
        self.reason = reason.strip().rstrip(".") if reason and kind in ("refused", "failed") else None
        self.out_of_credit = out_of_credit and kind == "setup"
        self.api_key = api_key if kind == "setup" and not out_of_credit else None
        self.advice = advice if kind in ("setup", "busy") else None
        self.rate_limit = rate_limit if kind == "busy" else None
        self.passing = passing and kind == "busy"

    @property
    def message(self) -> str:
        """What the person making the film is told."""
        provider, reason = self.provider, self.reason
        match self.kind:
            case "refused":
                said = f": {reason}" if reason else ""
                return f"{provider} refused to make this{said}. Change what it's asked for and try again."
            case "busy" if self.rate_limit is not None and self.rate_limit.too_long:
                wait = duration(self.rate_limit.retry_after or 0)
                return f"{provider} takes no more requests from Mythra's account for now. Try again in about {wait}."
            case "busy" if self.advice is not None:
                return f"{provider} can't be used right now: {self.advice}"
            case "busy":
                return f"{provider} is busy or can't be reached right now. Try again in a few minutes."
            case "setup" if self.api_key == "missing":
                return f"{provider}'s API key isn't set. Add it in Settings to use its models."
            case "setup" if self.api_key == "unreadable":
                return (
                    f"{provider}'s API key can't be read: Mythra's secret key file changed since it was saved. "
                    "Enter it again in Settings."
                )
            case "setup" if self.api_key == "refused":
                return (
                    f"{provider} refused Mythra's API key: it may have been revoked or have expired. Check it in "
                    "Settings."
                )
            case "setup" if self.out_of_credit:
                return f"{provider} can't be used right now: Mythra's account with it is out of credit."
            case "setup" if self.advice is not None:
                return f"{provider} can't be used right now: {self.advice}"
            case "setup":
                return f"{provider} can't be used right now: Mythra's account or setup with it needs attention."
            case "invalid":
                return (
                    f"{provider} didn't accept the request Mythra sent. This is a problem in Mythra, not in what you "
                    "asked for."
                )
            case "failed":
                said = f" ({reason})" if reason else ""
                return f"{provider} couldn't make it this time{said}. Try again."


def duration(seconds: float) -> str:
    """A length of time in words, rounded up: in seconds up to 2 minutes, in minutes up to 2 hours, then in hours."""
    whole = math.ceil(seconds)
    if whole < 120:
        return f"{whole} second{'' if whole == 1 else 's'}"
    if whole < 2 * 3600:
        return f"{math.ceil(whole / 60)} minutes"
    return f"{math.ceil(whole / 3600)} hours"


def not_reached(error: Exception) -> str:
    """What went wrong with a call that got no answer, or not a whole one (NO_ANSWER), to follow the provider's name: it
    couldn't connect (a URLError, with its reason), the connection dropped or timed out while waiting (a bare OSError
    such as TimeoutError, which urllib raises unwrapped once it's connected), or what came can't be used. It never has
    the answer's own words, nor the address asked, which can be a signed link."""
    if isinstance(error, urllib.error.HTTPError):
        return f"answered HTTP {error.code}"
    if isinstance(error, http.client.InvalidURL):
        return "can't be asked: the address isn't a valid one"
    if isinstance(error, http.client.IncompleteRead):
        return f"stopped partway through its answer: {error}"
    if isinstance(error, UNREADABLE):
        return f"gave an answer that can't be read: {error}"
    if isinstance(error, http.client.HTTPException) and not isinstance(error, OSError):
        # Its text can be the answer's first line.
        return f"gave an answer that can't be read: {type(error).__name__}"
    reason = getattr(error, "reason", error)
    if isinstance(reason, TimeoutError):
        return "didn't answer in time"
    return f"isn't reachable: {reason}"


def http_kind(status: int) -> ProblemKind:
    """The kind of problem an HTTP status says, when the provider's answer says nothing more specific."""
    if status in (401, 402, 403):
        return "setup"
    if status in (408, 409, 429) or status >= 500:
        return "busy"
    return "invalid"


def http_passes(status: int) -> bool:
    """Whether an HTTP status says the provider's servers, or what's in front of them, couldn't answer just now. Not a
    429, which says when to ask again (RateLimit), nor any other status, which is an answer (an expired link's too)."""
    return status == 408 or status >= 500


def passes(error: Exception) -> bool:
    """Whether what kept a request from its answer (NO_ANSWER) may be over if it's asked again soon. A certificate that
    isn't trusted and an address that isn't valid stay so."""
    if isinstance(error, urllib.error.HTTPError):
        return http_passes(error.code)
    lasting = (ssl.SSLCertVerificationError, http.client.InvalidURL)
    return not isinstance(error, lasting) and not isinstance(getattr(error, "reason", None), lasting)


def error_answer(error: urllib.error.HTTPError) -> Any:
    """The JSON a refusal came with, or None when it has none or it can't be read whole."""
    try:
        return json.load(error)
    except (ValueError, AttributeError, OSError, http.client.HTTPException):
        return None


def http_out_of_credit(status: int) -> bool:
    """Whether an HTTP status says the account ran out of credit, when the provider's answer says nothing more
    specific: 402 Payment Required."""
    return status == 402


def http_refused_key(status: int) -> bool:
    """Whether an HTTP status says the provider refused the API key itself: 401 Unauthorized. Only for a provider whose
    401 says nothing else: others also give one for an IP allowlist, a permission the key lacks or a used-up quota, and
    are read by their codes. A 403 is about what the key may do."""
    return status == 401
