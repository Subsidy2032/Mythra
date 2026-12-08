"""What went wrong when a provider's API couldn't make what it was asked for, sorted by who can do something about it.

Each provider's API module raises a subclass of ProviderError, saying which kind of problem it is from what the
provider answered (its HTTP status, and its own error codes where they say more). str() of one is what the provider
said, for the logs and whoever runs Mythra; message is what the person making the film is told, which leaves the
provider's own words out unless they're the only way to know what to change (why it refused, or why its task failed).
"""

from typing import ClassVar, Literal

# refused: the provider won't make this (its content rules, say): the person can change what it's asked for.
# busy: rate limited, overloaded, timed out or unreachable: trying again later may work.
# setup: Mythra's account or setup with the provider (its key, its credits, a model not installed): whoever runs
#   Mythra has to fix it.
# invalid: the provider didn't accept the request Mythra built: a problem in Mythra.
# failed: the provider took the request and couldn't make it, or gave back something unusable: trying again may work.
ProblemKind = Literal["refused", "busy", "setup", "invalid", "failed"]

# Kinds whoever runs Mythra has to look into: logged as errors, and told to the person with a reference to the log.
NEEDS_ATTENTION: tuple[ProblemKind, ...] = ("setup", "invalid")


class ProviderError(RuntimeError):
    """A provider couldn't make what it was asked for. detail: what it said (str() of the error); reason: its own
    words on why, when they're the only way to know what to change (only kept for refused and failed); provider: its
    name, where the class doesn't say it (PROVIDER)."""

    # The provider's name, as the person making the film knows it.
    PROVIDER: ClassVar[str] = "The model's provider"

    def __init__(
        self, kind: ProblemKind, detail: str, reason: str | None = None, *, provider: str | None = None
    ) -> None:
        super().__init__(detail)
        self.kind: ProblemKind = kind
        self.provider = provider or self.PROVIDER
        self.reason = reason.strip().rstrip(".") if reason and kind in ("refused", "failed") else None

    @property
    def message(self) -> str:
        """What the person making the film is told."""
        provider, reason = self.provider, self.reason
        match self.kind:
            case "refused":
                said = f": {reason}" if reason else ""
                return f"{provider} refused to make this{said}. Change what it's asked for and try again."
            case "busy":
                return f"{provider} is busy or can't be reached right now. Try again in a few minutes."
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


def not_reached(error: OSError) -> str:
    """What went wrong with a call that got no answer, to follow the provider's name: it couldn't connect (a URLError,
    with its reason), or the connection dropped or timed out while waiting (a bare OSError such as TimeoutError, which
    urllib raises unwrapped once it's connected)."""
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
