"""What model calls cost: the list prices in server/model_prices.toml, with this deployment's own set on the settings
page over them (server/deployment/settings.py).

Each platform is billed one of four ways (its `billing`):
    per_use    each call at its model's rates, in dollars; a subscription the account pays as well isn't counted
    allowance  calls use up a plan's allowance (credits, characters, units): a unit costs the plan's price divided by
               its allowance, so a model's rates are in the plan's units. The plan and its allowance are read from the
               provider where its client can tell (SubscriptionInfo), else given.
    free       nothing: models that run on this machine
    fake       nothing, and their takes don't count toward how a user works (the mock, for development and tests)

A platform's own entry replaces the file's whole (its billing and plan go together). A model's rates mean dollars under
per_use and plan units under allowance, so its own rates are kept by billing, and only those of the billing in use
count; the file's count only while the platform is billed as the file says.

    prices = load_prices()
    prices.cost(model, {"seconds": 5})   # Priced(cost=Decimal("0.785"), reason=None)
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Literal, Protocol

from pydantic import Field, NonNegativeFloat, PositiveFloat, model_validator

from server.config_files import read_toml, validate
from server.constants.ai_platforms import Model
from server.costs.plans import Plans, SubscriptionOf
from server.paths import MODEL_PRICES_FILE
from server.production.models import Id, Record

# Every amount is in this currency.
CURRENCY = "USD"

Billing = Literal["per_use", "allowance", "free", "fake"]
# The billings a deployment can choose on the settings page; free and fake are the file's.
PaidBilling = Literal["per_use", "allowance"]
ModelName = Annotated[str, Field(pattern=r"^[^/\s]+(/[^/\s]+)+$")]
Meter = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")]
Rates = dict[Meter, NonNegativeFloat]


class PricesConfigError(ValueError):
    """The prices file, or a price set on the settings page, is invalid."""


@dataclass(frozen=True)
class Priced:
    """What something cost or will cost, or None with the reason it isn't known."""

    cost: Decimal | None
    reason: str | None = None


class PlatformPrices(Record):
    billing: Billing
    # For an allowance: the plan's price by the name its provider reports, or one price; and how many units it allows,
    # when its client can't ask the provider.
    plan_prices: dict[str, NonNegativeFloat] = {}
    plan_price: NonNegativeFloat | None = None
    allowance: PositiveFloat | None = None
    # The last day the plan can be used (a resource pack's 90 days), when it ends rather than renews.
    ends_on: date | None = None

    @model_validator(mode="after")
    def _plan_for_allowances_only(self) -> "PlatformPrices":
        has_plan = bool(self.plan_prices) or self.plan_price is not None or self.allowance is not None
        has_plan = has_plan or self.ends_on is not None
        if self.billing == "allowance" and not self.plan_prices and self.plan_price is None:
            raise ValueError("an allowance needs plan_prices or plan_price")
        if self.billing != "allowance" and has_plan:
            raise ValueError(f"plans are only for allowance billing, not {self.billing}")
        return self


class _File(Record):
    platforms: dict[Id, PlatformPrices] = {}
    # Each model's rate per unit of each meter its client reports.
    models: dict[ModelName, Rates] = {}


class _OwnRates(Record):
    # A model's own rates, by the billing they're for.
    rates: dict[PaidBilling, Rates]


class PriceSource(Protocol):
    def current_prices(self) -> "Prices":
        """The prices to use now."""
        ...


class Prices:
    def __init__(
        self,
        platforms: Mapping[str, PlatformPrices],
        models: Mapping[str, Mapping[str, float]],
        *,
        plans: Plans | None = None,
        subscription_of: SubscriptionOf | None = None,
        clock: Callable[[], float] | None = None,
        unused: Mapping[tuple[str, str], str] | None = None,
        today: Callable[[], date] | None = None,
    ) -> None:
        self._platforms = dict(platforms)
        self._models = {name: dict(rates) for name, rates in models.items()}
        self._plans = plans or (Plans(subscription_of, clock) if clock else Plans(subscription_of))
        # This deployment's own prices that couldn't be used, by kind and name, with why.
        self.unused = dict(unused or {})
        # Today's date in UTC, by which a plan that ends has ended.
        self._today = today or (lambda: datetime.now(UTC).date())

    @classmethod
    def parse(
        cls,
        data: Mapping,
        own_platforms: Mapping[str, Any] | None = None,
        own_rates: Mapping[str, Any] | None = None,
        **options: Any,
    ) -> "Prices":
        """Prices from a prices file's contents (PricesConfigError when it's invalid), with this deployment's own over
        them: platforms' entries by name, and models' rates ("platform/id") by billing. An own price that can't be used
        is left out, and listed in unused with why, rather than refused: what's stored was checked when it was saved."""
        parsed = validate(_File, data, PricesConfigError)
        platforms = dict(parsed.platforms)
        unused: dict[tuple[str, str], str] = {}
        for name, value in (own_platforms or {}).items():
            try:
                platforms[name] = validate(PlatformPrices, value, PricesConfigError)
            except PricesConfigError as error:
                unused[("platform_price", name)] = str(error)
        own: dict[str, dict[PaidBilling, Rates]] = {}
        for name, value in (own_rates or {}).items():
            try:
                validate(_File, {"models": {name: {}}}, PricesConfigError)
                own[name] = dict(validate(_OwnRates, {"rates": value}, PricesConfigError).rates)
            except PricesConfigError as error:
                unused[("model_price", name)] = str(error)
        models: dict[str, dict[str, float]] = {}
        for name in {*parsed.models, *own}:
            platform = name.split("/", 1)[0]
            entry, listed = platforms.get(platform), parsed.platforms.get(platform)
            if entry is None:
                continue
            rates = dict(parsed.models.get(name, {})) if listed and listed.billing == entry.billing else {}
            if entry.billing in ("per_use", "allowance"):
                rates.update(own.get(name, {}).get(entry.billing, {}))  # pyright: ignore[reportArgumentType]
            if rates:
                models[name] = rates
        return cls(platforms, models, unused=unused, **options)

    def current_prices(self) -> "Prices":
        return self

    def billing(self, platform: str) -> Billing | None:
        entry = self._platforms.get(platform)
        return None if entry is None else entry.billing

    def costs_nothing(self, platform: str) -> bool:
        """Whether the platform's models cost nothing, whatever they're asked."""
        return self.billing(platform) in ("free", "fake")

    def platform(self, platform: str) -> PlatformPrices | None:
        """The platform's entry in use: its own, else the file's."""
        return self._platforms.get(platform)

    def counts(self, model: Model | str) -> bool:
        """Whether calls of the model count toward how a user works: all but fake models'."""
        platform = model.platform if isinstance(model, Model) else model.split("/", 1)[0]
        return self.billing(platform) != "fake"

    def fake_platforms(self) -> set[str]:
        return {name for name, entry in self._platforms.items() if entry.billing == "fake"}

    def platforms(self) -> set[str]:
        return set(self._platforms)

    def rates(self, model: Model | str) -> dict[str, float] | None:
        """The model's rates in use, by meter."""
        return self._models.get(str(model))

    def models(self) -> set[str]:
        return set(self._models)

    def cost(self, model: Model, usage: Mapping[str, float]) -> Priced:
        """What a call that used usage cost, in CURRENCY."""
        entry = self._platforms.get(model.platform)
        if entry is None:
            return Priced(None, f"No billing is set for {model.platform}: set it in Settings")
        if entry.billing in ("free", "fake"):
            return Priced(Decimal(0))
        rates = self._models.get(str(model))
        under = "per use" if entry.billing == "per_use" else "by allowance"
        if rates is None:
            return Priced(None, f"No price is set for {model} billed {under}: set one in Settings")
        total = Decimal(0)
        for meter, amount in usage.items():
            if not amount:
                continue
            if meter not in rates:
                said = meter.replace("_", " ")
                return Priced(None, f"No price is set for {model}'s {said} billed {under}: set one in Settings")
            total += _decimal(amount) * _decimal(rates[meter])
        if entry.billing == "allowance":
            if entry.ends_on is not None and self._today() > entry.ends_on:
                return Priced(None, (f"{model.platform}'s plan ended on {entry.ends_on.isoformat()}: switch it to per "
                                     "use in Settings, or enter the new plan"))
            unit, reason = self._unit_value(model, entry)
            if unit is None:
                return Priced(None, reason)
            total *= unit
        return Priced(total)

    def _unit_value(self, model: Model, entry: PlatformPrices) -> tuple[Decimal | None, str | None]:
        """What one unit of an allowance platform's plan is worth: its price divided by its allowance. An allowance
        entered (on the settings page, or in the file) is used over what the provider reports, so a plan set by hand
        isn't changed by a report it doesn't match."""
        subscription = None if entry.allowance is not None and entry.plan_price is not None else self._plans.of(model)
        if subscription is not None:
            # A plan the provider says ends (a package) ends then, unless a last day was entered.
            ends = subscription.ends_at.date() if subscription.ends_at and entry.ends_on is None else None
            if ends is not None and self._today() > ends:
                return None, (f"{model.platform}'s plan ended on {ends.isoformat()}, as its provider reports: switch "
                              "it to per use in Settings, or enter the new plan")
            price = entry.plan_prices.get(subscription.name, entry.plan_price)
            if price is None:
                return None, f"{model.platform}'s account is on the {subscription.name} plan, whose price isn't set"
            allowance = entry.allowance or subscription.allowance
        else:
            price, allowance = entry.plan_price, entry.allowance
            if price is None or allowance is None:
                return None, f"{model.platform}'s plan couldn't be read: set its price and allowance in Settings"
        if allowance <= 0:
            return None, f"{model.platform}'s plan allows nothing"
        return _decimal(price) / _decimal(allowance), None


def load_prices(path: Path = MODEL_PRICES_FILE, **options: Any) -> Prices:
    """The prices in path alone, without this deployment's own."""
    data = read_toml(path, PricesConfigError)
    try:
        return Prices.parse(data, **options)
    except PricesConfigError as error:
        raise PricesConfigError(f"{path.name}: {error}") from error


def meter_scale(meter: str) -> int:
    """How many units of a meter the settings page shows a rate for, so rates are easy to read: a million tokens, a
    thousand characters, else one."""
    if meter == "tokens" or meter.endswith("_tokens"):
        return 1_000_000
    if meter == "characters":
        return 1000
    return 1


def _decimal(value: float) -> Decimal:
    return Decimal(str(value))
