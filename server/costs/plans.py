"""The plans platforms bill by allowance are on, as their providers report them (SubscriptionInfo), read at most once in
a while: the plan read from ElevenLabs gives what a credit is worth (server/costs/prices.py).

One Plans is kept for as long as the process runs, apart from the prices, so prices changed on the settings page don't
ask the providers again.
"""

import threading
import time
from collections.abc import Callable

from server.clients.base_client import BaseClient
from server.clients.usage import Subscription, SubscriptionInfo
from server.constants.ai_platforms import Model

# How long a plan read from a provider is used before it's asked again, and how long a failed read is (a key not set
# yet, say) before trying again.
SUBSCRIPTION_SECONDS = 3600
FAILED_SUBSCRIPTION_SECONDS = 300

type SubscriptionOf = Callable[[Model], Subscription | None]


class Plans:
    def __init__(self, subscription_of: SubscriptionOf | None = None, clock: Callable[[], float] = time.monotonic):
        self._subscription_of = subscription_of or _client_subscription
        self._clock = clock
        # Plans read from providers, by platform, with when they were read.
        self._read: dict[str, tuple[float, Subscription | None]] = {}
        self._lock = threading.Lock()

    def of(self, model: Model) -> Subscription | None:
        """The model's platform's plan as its provider reports it, read at most once in SUBSCRIPTION_SECONDS (once in
        FAILED_SUBSCRIPTION_SECONDS while it can't be read); None when it can't be read."""
        with self._lock:
            cached = self._read.get(model.platform)
            if cached is not None:
                read_at, subscription = cached
                fresh_for = SUBSCRIPTION_SECONDS if subscription is not None else FAILED_SUBSCRIPTION_SECONDS
                if self._clock() - read_at < fresh_for:
                    return subscription
        try:
            subscription = self._subscription_of(model)
        except Exception:
            subscription = None
        with self._lock:
            self._read[model.platform] = (self._clock(), subscription)
        return subscription


def _client_subscription(model: Model) -> Subscription | None:
    """The plan the model's client reads from its provider, or None for a client that can't."""
    client = BaseClient.get_client_class(model.platform, model.type)(model)
    return client.subscription() if isinstance(client, SubscriptionInfo) else None
