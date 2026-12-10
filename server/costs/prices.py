"""What model calls cost: read from server/model_prices.toml, with the MYTHRA_MODEL_PRICES setting over it.

Each platform is billed one of four ways (its `billing`):
    per_use    each call at its model's rates, in dollars; a subscription the account pays as well isn't counted
    allowance  calls use up a plan's allowance (credits, characters, units): a unit costs the plan's price divided by
               its allowance, so a model's rates are in the plan's units. The plan and its allowance are read from the
               provider where its client can tell (SubscriptionInfo), else given in the file.
    free       nothing: models that run on this machine
    fake       nothing, and their takes don't count toward how a user works (the mock, for development and tests)

    prices = load_prices()
    prices.cost(model, {"seconds": 5})   # Priced(cost=Decimal("0.785"), reason=None)
"""

import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field, NonNegativeFloat, PositiveFloat, model_validator

from server.clients.base_client import BaseClient
from server.clients.usage import Subscription, SubscriptionInfo, Usage
from server.config import get_settings
from server.config_files import read_toml, validate
from server.constants.ai_platforms import Model
from server.paths import MODEL_PRICES_FILE
from server.production.models import Id, Record

# Every amount is in this currency.
CURRENCY = "USD"
# How long a plan read from a provider is used before it's asked again, and how long a failed read is (a key not set
# yet, say) before trying again.
SUBSCRIPTION_SECONDS = 3600
FAILED_SUBSCRIPTION_SECONDS = 300

Billing = Literal["per_use", "allowance", "free", "fake"]
ModelName = Annotated[str, Field(pattern=r"^[^/\s]+/[^/\s]+$")]
Meter = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")]


class PricesConfigError(ValueError):
    """The prices file, or the setting over it, is invalid."""


@dataclass(frozen=True)
class Priced:
    """What something cost or will cost, or None with the reason it isn't known."""

    cost: Decimal | None
    reason: str | None = None


class _Platform(Record):
    billing: Billing
    # For an allowance: the plan's price by the name its provider reports, or one price; and how many units it allows,
    # when its client can't ask the provider.
    plan_prices: dict[str, NonNegativeFloat] = {}
    plan_price: NonNegativeFloat | None = None
    allowance: PositiveFloat | None = None

    @model_validator(mode="after")
    def _plan_for_allowances_only(self) -> "_Platform":
        has_plan = bool(self.plan_prices) or self.plan_price is not None or self.allowance is not None
        if self.billing == "allowance" and not self.plan_prices and self.plan_price is None:
            raise ValueError("an allowance needs plan_prices or plan_price")
        if self.billing != "allowance" and has_plan:
            raise ValueError(f"plans are only for allowance billing, not {self.billing}")
        return self


class _File(Record):
    platforms: dict[Id, _Platform] = {}
    # Each model's rate per unit of each meter its client reports.
    models: dict[ModelName, dict[Meter, NonNegativeFloat]] = {}


type SubscriptionOf = Callable[[Model], Subscription | None]


class Prices:
    def __init__(
        self,
        platforms: Mapping[str, _Platform],
        models: Mapping[str, Mapping[str, float]],
        *,
        subscription_of: SubscriptionOf | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._platforms = dict(platforms)
        self._models = {name: dict(rates) for name, rates in models.items()}
        self._subscription_of = subscription_of or _client_subscription
        self._clock = clock
        # Plans read from providers, by platform, with when they were read.
        self._subscriptions: dict[str, tuple[float, Subscription | None]] = {}
        self._lock = threading.Lock()

    @classmethod
    def parse(cls, data: Mapping, overrides: Mapping[str, Mapping[str, Any]] | None = None, **options: Any) -> "Prices":
        """Prices from a prices file's contents, with overrides over them: by platform name (setting any of its
        fields) or model name ("platform/id", setting rates), each keeping what it doesn't set."""
        parsed = validate(_File, data, PricesConfigError)
        platforms = dict(parsed.platforms)
        models = {name: dict(rates) for name, rates in parsed.models.items()}
        for key, override in (overrides or {}).items():
            if "/" in key:
                rates = validate(_File, {"models": {key: override}}, PricesConfigError).models[key]
                models[key] = {**models.get(key, {}), **rates}
            else:
                current = platforms[key].model_dump(exclude_unset=True) if key in platforms else {}
                platforms[key] = validate(_Platform, {**current, **override}, PricesConfigError, key)
        return cls(platforms, models, **options)

    def billing(self, platform: str) -> Billing | None:
        entry = self._platforms.get(platform)
        return None if entry is None else entry.billing

    def counts(self, model: Model | str) -> bool:
        """Whether calls of the model count toward how a user works: all but fake models'."""
        platform = model.platform if isinstance(model, Model) else model.split("/", 1)[0]
        return self.billing(platform) != "fake"

    def fake_platforms(self) -> set[str]:
        return {name for name, entry in self._platforms.items() if entry.billing == "fake"}

    def platforms(self) -> set[str]:
        return set(self._platforms)

    def rates(self, model: Model | str) -> dict[str, float] | None:
        return self._models.get(str(model))

    def models(self) -> set[str]:
        return set(self._models)

    def cost(self, model: Model, usage: Usage) -> Priced:
        """What a call that used usage cost, in CURRENCY."""
        entry = self._platforms.get(model.platform)
        if entry is None:
            return Priced(None, f"model_prices.toml doesn't say how {model.platform} is billed")
        if entry.billing in ("free", "fake"):
            return Priced(Decimal(0))
        rates = self._models.get(str(model))
        if rates is None:
            return Priced(None, f"model_prices.toml has no prices for {model}")
        total = Decimal(0)
        for meter, amount in usage.items():
            if not amount:
                continue
            if meter not in rates:
                return Priced(None, f"model_prices.toml has no price for {model}'s {meter.replace('_', ' ')}")
            total += _decimal(amount) * _decimal(rates[meter])
        if entry.billing == "allowance":
            unit, reason = self._unit_value(model, entry)
            if unit is None:
                return Priced(None, reason)
            total *= unit
        return Priced(total)

    def _unit_value(self, model: Model, entry: _Platform) -> tuple[Decimal | None, str | None]:
        """What one unit of an allowance platform's plan is worth: its price divided by its allowance."""
        subscription = self._subscription(model)
        if subscription is not None:
            price = entry.plan_prices.get(subscription.name, entry.plan_price)
            if price is None:
                return None, (f"{model.platform}'s account is on the {subscription.name} plan, which "
                              "model_prices.toml doesn't price")
            allowance = subscription.allowance
        else:
            price, allowance = entry.plan_price, entry.allowance
            if price is None or allowance is None:
                return None, (f"{model.platform}'s plan couldn't be read; give its plan_price and allowance in "
                              "model_prices.toml")
        if allowance <= 0:
            return None, f"{model.platform}'s plan allows nothing"
        return _decimal(price) / _decimal(allowance), None

    def _subscription(self, model: Model) -> Subscription | None:
        """The platform's plan as its provider reports it, read at most once in SUBSCRIPTION_SECONDS (once in
        FAILED_SUBSCRIPTION_SECONDS while it can't be read); None when it can't be read."""
        with self._lock:
            cached = self._subscriptions.get(model.platform)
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
            self._subscriptions[model.platform] = (self._clock(), subscription)
        return subscription


def load_prices(path: Path = MODEL_PRICES_FILE, overrides: Mapping[str, Mapping[str, Any]] | None = None) -> Prices:
    """The prices in path, with overrides (the MYTHRA_MODEL_PRICES setting by default) over them."""
    data = read_toml(path, PricesConfigError)
    try:
        return Prices.parse(data, get_settings().mythra_model_prices if overrides is None else overrides)
    except PricesConfigError as error:
        raise PricesConfigError(f"{path.name}: {error}") from error


def _client_subscription(model: Model) -> Subscription | None:
    """The plan the model's client reads from its provider, or None for a client that can't."""
    client = BaseClient.get_client_class(model.platform, model.type)(model)
    return client.subscription() if isinstance(client, SubscriptionInfo) else None


def _decimal(value: float) -> Decimal:
    return Decimal(str(value))
