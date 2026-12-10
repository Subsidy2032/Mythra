"""The plans platforms bill by allowance are on, as their providers report them (SubscriptionInfo), read at most once in
a while: the plan read from ElevenLabs gives what a credit is worth (server/costs/prices.py).

One Plans is kept for as long as the process runs, apart from the prices, so prices changed on the settings page don't
ask the providers again.
"""

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from server.clients.base_client import BaseClient
from server.clients.errors import ProviderError
from server.clients.usage import Subscription, SubscriptionInfo
from server.constants.ai_platforms import Model

# How long a plan read from a provider is used before it's asked again, and how long a failed read is (a key not set
# yet, say) before trying again.
SUBSCRIPTION_SECONDS = 3600
FAILED_SUBSCRIPTION_SECONDS = 300

type SubscriptionOf = Callable[[Model], Subscription | None]


@dataclass(frozen=True)
class PlanReport:
    """What a platform's provider said of its plan: the plan, or why it couldn't be read (a provider's error, or
    another kind of failure), and how many seconds ago it was read."""

    subscription: Subscription | None
    error: BaseException | None
    age: float

    @property
    def provider_error(self) -> ProviderError | None:
        return self.error if isinstance(self.error, ProviderError) else None


class Plans:
    def __init__(self, subscription_of: SubscriptionOf | None = None, clock: Callable[[], float] = time.monotonic):
        self._subscription_of = subscription_of or _client_subscription
        self._clock = clock
        # Plans read from providers, by platform, with when they were read and why one couldn't be.
        self._read: dict[str, tuple[float, Subscription | None, BaseException | None]] = {}
        self._lock = threading.Lock()

    def of(self, model: Model) -> Subscription | None:
        """The model's platform's plan as its provider reports it, read at most once in SUBSCRIPTION_SECONDS (once in
        FAILED_SUBSCRIPTION_SECONDS while it can't be read); None when it can't be read."""
        return self.report(model).subscription

    def report(self, model: Model) -> PlanReport:
        """What the provider said of the model's platform's plan, read as often as of() reads it."""
        with self._lock:
            cached = self._read.get(model.platform)
            if cached is not None:
                read_at, subscription, error = cached
                fresh_for = SUBSCRIPTION_SECONDS if subscription is not None else FAILED_SUBSCRIPTION_SECONDS
                age = self._clock() - read_at
                if age < fresh_for:
                    return PlanReport(subscription, error, age)
        error: BaseException | None = None
        try:
            subscription = self._subscription_of(model)
        except Exception as failed:
            subscription, error = None, failed
        with self._lock:
            self._read[model.platform] = (self._clock(), subscription, error)
        return PlanReport(subscription, error, 0)

    def forget(self, platform: str) -> None:
        """Ask the provider again next time."""
        with self._lock:
            self._read.pop(platform, None)


def _client_subscription(model: Model) -> Subscription | None:
    """The plan the model's client reads from its provider, or None for a client that can't."""
    client = BaseClient.get_client_class(model.platform, model.type)(model)
    return client.subscription() if isinstance(client, SubscriptionInfo) else None
