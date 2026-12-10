"""The prices and limits this deployment set on the settings page, over the tracked files' (server/model_prices.toml,
server/model_limits.toml), which stay the defaults a new deployment starts with. Only what was changed is stored.

Running processes pick up a change without restarting: every write counts up a version (settings_version), which each
process checks at most once in SETTINGS_CHECK_SECONDS, reading the settings again only when it moved. The process that
saved a change sees it at once.

    settings = DeploymentSettings(sessions)
    settings.current_prices().cost(model, usage)
    settings.set("limit", "sync", {"at_once": 3}, user_id=1)
"""

import logging
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import ValidationError
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from server.clients.base_client import BaseClient
from server.clients.usage import SubscriptionInfo
from server.config_files import read_toml
from server.constants.ai_platforms import Model
from server.costs.plans import Plans
from server.costs.prices import PaidBilling, PlatformPrices, Prices, PricesConfigError, meter_scale
from server.db.tables import DeploymentSettingRow, SettingsVersionRow, UserRow
from server.logs import log_event
from server.paths import MODEL_LIMITS_FILE, MODEL_PRICES_FILE
from server.production.failures import new_reference
from server.production.limits import Limit, Limits, LimitsConfigError

logger = logging.getLogger(__name__)

# How often a process checks whether the settings changed, at most.
SETTINGS_CHECK_SECONDS = 2.0
# A plan's end this many days away, or less than this share of its allowance left, is warned of.
ENDS_SOON_DAYS = 7
LOW_SHARE = 0.1

SettingKind = Literal["platform_price", "model_price", "limit"]


class UnknownSettingError(LookupError):
    """No platform, model or limits group has that name."""


@dataclass(frozen=True)
class OwnSetting:
    kind: str
    name: str
    value: dict[str, Any]
    updated_at: datetime
    # The username of who set it; None when that user is gone.
    updated_by: str | None


@dataclass(frozen=True)
class Unused:
    """A setting that can't be used now (the file no longer has its group, a model joined a group), with why."""

    kind: str
    name: str
    reason: str


@dataclass(frozen=True)
class MeterPrice:
    """A model's rate for one meter, under the billing in use: the file's (while the platform is billed as the file
    says), this deployment's, and the one in use; each per one unit (the page shows it per `per` units)."""

    meter: str
    label: str
    per: int
    file: float | None
    own: float | None
    rate: float | None


@dataclass(frozen=True)
class ModelPrices:
    model_id: str
    type: str
    meters: list[MeterPrice]
    # The billings this deployment set rates for, the one in use or not.
    own_billings: list[str]
    updated_at: datetime | None
    updated_by: str | None
    # Why its own rates can't be used, if they can't.
    problem: str | None


@dataclass(frozen=True)
class PlatformPricesView:
    platform: str
    provider: str
    # Whether this deployment can set its billing: not a free or fake platform.
    editable: bool
    file: PlatformPrices | None
    own: dict[str, Any] | None
    # The billing and plan in use.
    plan: PlatformPrices | None
    updated_at: datetime | None
    updated_by: str | None
    problem: str | None
    models: list[ModelPrices] = field(default_factory=list)


@dataclass(frozen=True)
class LimitFields:
    at_once: int
    per_minute: int | None
    per_day: int | None

    @classmethod
    def of(cls, limit: Limit) -> "LimitFields":
        return cls(limit.at_once, limit.per_minute, limit.per_day)


@dataclass(frozen=True)
class LimitView:
    """A group's or a model's limit: the file's (None when the file doesn't list it, so it runs one at a time), this
    deployment's fields, and the one in use."""

    name: str
    # A group's models; empty for a model.
    models: list[str]
    file: LimitFields | None
    own: dict[str, Any] | None
    limit: LimitFields
    updated_at: datetime | None
    updated_by: str | None
    problem: str | None


@dataclass(frozen=True)
class ReportedPlan:
    """A platform's plan as its provider reports it."""

    name: str
    allowance: float
    used: float | None
    left: float | None
    renews_at: datetime | None
    ends_at: datetime | None
    # How long ago it was read, in seconds.
    read_seconds_ago: float


@dataclass(frozen=True)
class PlanView:
    """A platform's plan: how it's billed, when it ends (as entered), what its provider reports, and what to know."""

    platform: str
    provider: str
    billing: str | None
    ends_on: date | None
    reported: ReportedPlan | None
    # What the reported plan costs, as this deployment prices it (its price by name, else the one price); None when
    # it isn't billed by allowance, nothing is reported, or the plan has no price.
    price: float | None
    # Why the provider's report couldn't be read, in words for the person.
    report_error: str | None
    warnings: list[str]


@dataclass(frozen=True)
class _Snapshot:
    version: int
    prices: Prices
    limits: Limits


class DeploymentSettings:
    def __init__(
        self,
        sessions: sessionmaker[Session],
        *,
        prices_file: Path = MODEL_PRICES_FILE,
        limits_file: Path = MODEL_LIMITS_FILE,
        plans: Plans | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Reads both files at once, so an invalid one stops the process from starting, saying why."""
        self.sessions = sessions
        self.plans = plans or Plans()
        self._clock = clock
        self._prices_data = read_toml(prices_file, PricesConfigError)
        self._limits_data = read_toml(limits_file, LimitsConfigError)
        try:
            self.file_prices = Prices.parse(self._prices_data, plans=self.plans)
        except PricesConfigError as error:
            raise PricesConfigError(f"{prices_file.name}: {error}") from error
        try:
            self.file_limits = Limits.parse(self._limits_data)
        except LimitsConfigError as error:
            raise LimitsConfigError(f"{limits_file.name}: {error}") from error
        self._snapshot: _Snapshot | None = None
        self._checked_at = float("-inf")
        self._lock = threading.Lock()

    # In use

    def current_prices(self) -> Prices:
        return self._current().prices

    def current_limits(self) -> Limits:
        return self._current().limits

    def unused(self) -> list[Unused]:
        """This deployment's settings that can't be used now, with why."""
        snapshot = self._current()
        found = [Unused(kind, name, reason) for (kind, name), reason in snapshot.prices.unused.items()]
        found += [Unused("limit", name, reason) for name, reason in snapshot.limits.unused.items()]
        return sorted(found, key=lambda each: (each.kind, each.name))

    def _current(self) -> _Snapshot:
        """The settings in use, read again only when their version moved."""
        with self._lock:
            snapshot = self._snapshot
            if snapshot is not None and self._clock() - self._checked_at < SETTINGS_CHECK_SECONDS:
                return snapshot
        try:
            # The version first: settings read after it are at least as new, so a snapshot is never older than its
            # version says (at worst it's read again).
            version = self._version()
            if snapshot is None or snapshot.version != version:
                snapshot = self._build(version)
        except SQLAlchemyError as error:
            if snapshot is None:
                raise
            log_event(logger, logging.WARNING, "settings couldn't be checked; keeping the ones read", error=str(error))
        with self._lock:
            self._snapshot, self._checked_at = snapshot, self._clock()
        return snapshot

    def _version(self) -> int:
        with self.sessions() as session:
            return session.scalar(select(SettingsVersionRow.version).where(SettingsVersionRow.id == 1)) or 0

    def _build(self, version: int) -> _Snapshot:
        own = self.own()
        prices = Prices.parse(
            self._prices_data,
            {each.name: each.value for each in own if each.kind == "platform_price"},
            {each.name: each.value for each in own if each.kind == "model_price"},
            plans=self.plans,
        )
        limits = Limits.parse(self._limits_data, {each.name: each.value for each in own if each.kind == "limit"})
        for (kind, name), reason in prices.unused.items():
            log_event(logger, logging.ERROR, "deployment setting can't be used", kind=kind, name=name, error=reason)
        for name, reason in limits.unused.items():
            log_event(logger, logging.ERROR, "deployment setting can't be used", kind="limit", name=name, error=reason)
        return _Snapshot(version, prices, limits)

    # What this deployment set

    def own(self, kind: SettingKind | None = None) -> list[OwnSetting]:
        with self.sessions() as session:
            query = select(DeploymentSettingRow, UserRow.username).outerjoin(
                UserRow, UserRow.id == DeploymentSettingRow.updated_by
            )
            if kind is not None:
                query = query.where(DeploymentSettingRow.kind == kind)
            rows = session.execute(query.order_by(DeploymentSettingRow.kind, DeploymentSettingRow.name)).all()
        return [OwnSetting(row.kind, row.name, row.value, row.updated_at, username) for row, username in rows]

    def set_platform(self, platform: str, value: Mapping[str, Any], *, user_id: int | None = None) -> None:
        """Set a platform's billing and plan, replacing the file's entry whole."""
        listed = self.file_prices.platform(platform)
        if platform not in _platforms():
            raise UnknownSettingError(f"No client runs {platform} models")
        if listed is not None and listed.billing in ("free", "fake"):
            raise ValueError(f"{_provider(platform)}'s models cost nothing, so its billing can't be changed")
        try:
            entry = PlatformPrices.model_validate(dict(value))
        except ValueError as error:
            raise ValueError(_said(error)) from error
        if entry.billing not in ("per_use", "allowance"):
            raise ValueError(f"A platform is billed per_use or by allowance here, not {entry.billing}")
        self._save("platform_price", platform, dict(value), user_id)

    def set_rates(
        self, model_name: str, billing: PaidBilling, rates: Mapping[str, float], *, user_id: int | None = None
    ) -> None:
        """Set a model's rates for a billing, by meter (in dollars per use, in the plan's units by allowance), over the
        file's; no rates for a billing go back to the file's."""
        model = _model(model_name)
        meters = BaseClient.get_client_class(model.platform, model.type).meters()
        unknown = sorted(set(rates) - set(meters))
        if unknown:
            raise ValueError(f"{model} isn't charged by {', '.join(unknown)}; its meters are {', '.join(meters)}")
        current = next((each.value for each in self.own("model_price") if each.name == model_name), {})
        value = {**current, billing: dict(rates)}
        if not rates:
            del value[billing]
        if value:
            self._save("model_price", model_name, value, user_id)
        else:
            self.reset("model_price", model_name, user_id=user_id)

    def set_limit(self, name: str, value: Mapping[str, int | None], *, user_id: int | None = None) -> None:
        """Set a group's or a model's limit: the fields given, over the file's; None clears one."""
        if name not in self.file_limits.groups() and "/" not in name:
            raise UnknownSettingError(f"No limits group {name!r}")
        if "/" in name:
            _model(name)
        self._save("limit", name, dict(value), user_id)

    def reset(self, kind: SettingKind, name: str, *, user_id: int | None = None) -> None:
        """Go back to the file's value."""
        with self.sessions.begin() as session:
            session.execute(
                delete(DeploymentSettingRow).where(DeploymentSettingRow.kind == kind, DeploymentSettingRow.name == name)
            )
            _bump(session)
        log_event(logger, logging.INFO, "deployment setting reset", kind=kind, name=name, user_id=user_id)
        self._refresh()

    def _save(self, kind: SettingKind, name: str, value: dict[str, Any], user_id: int | None) -> None:
        """Check the value against everything else set, then store it: one that wouldn't be used is refused."""
        own = {(each.kind, each.name): each.value for each in self.own()}
        own[(kind, name)] = value
        prices = Prices.parse(
            self._prices_data,
            {name: value for (each, name), value in own.items() if each == "platform_price"},
            {name: value for (each, name), value in own.items() if each == "model_price"},
            plans=self.plans,
        )
        own_limits = {name: value for (each, name), value in own.items() if each == "limit"}
        limits = Limits.parse(self._limits_data, own_limits)
        reason = prices.unused.get((kind, name)) if kind != "limit" else limits.unused.get(name)
        if reason is not None:
            raise ValueError(reason)
        values = {"value": value, "updated_by": user_id}
        with self.sessions.begin() as session:
            session.execute(
                insert(DeploymentSettingRow)
                .values(kind=kind, name=name, **values)
                .on_conflict_do_update(
                    index_elements=[DeploymentSettingRow.kind, DeploymentSettingRow.name],
                    set_={**values, "updated_at": func.now()},
                )
            )
            _bump(session)
        log_event(logger, logging.INFO, "deployment setting changed", kind=kind, name=name, user_id=user_id)
        self._refresh()

    def _refresh(self) -> None:
        """Read the settings again on the next use, so the process that changed them sees the change at once."""
        with self._lock:
            self._checked_at = float("-inf")

    # For the settings page

    def price_table(self) -> list[PlatformPricesView]:
        """Every platform a client runs, with its billing and its models' rates: the file's, this deployment's, and
        those in use."""
        prices = self.current_prices()
        own = {(each.kind, each.name): each for each in self.own()}
        views = []
        for platform in _platforms():
            listed, entry = self.file_prices.platform(platform), prices.platform(platform)
            own_entry = own.get(("platform_price", platform))
            models = []
            for model in _platform_models(platform):
                own_rates = own.get(("model_price", str(model)))
                rates_by_billing = own_rates.value if own_rates else {}
                file_rates = self.file_prices.rates(model) or {}
                in_use = prices.rates(model) or {}
                billed_as_file = listed is not None and entry is not None and listed.billing == entry.billing
                own_now = rates_by_billing.get(entry.billing, {}) if entry else {}
                meters = [
                    MeterPrice(
                        meter, meter.replace("_", " "), meter_scale(meter),
                        file_rates.get(meter) if billed_as_file else None, own_now.get(meter), in_use.get(meter),
                    )
                    for meter in BaseClient.get_client_class(model.platform, model.type).meters()
                ]
                models.append(ModelPrices(
                    model.id, model.type.value, meters, sorted(rates_by_billing),
                    own_rates.updated_at if own_rates else None, own_rates.updated_by if own_rates else None,
                    prices.unused.get(("model_price", str(model))),
                ))
            views.append(PlatformPricesView(
                platform, _provider(platform), listed is None or listed.billing not in ("free", "fake"),
                listed, own_entry.value if own_entry else None, entry,
                own_entry.updated_at if own_entry else None, own_entry.updated_by if own_entry else None,
                prices.unused.get(("platform_price", platform)), models,
            ))
        return views

    def plan_table(self, today: date | None = None) -> list[PlanView]:
        """The plan of each platform billed by allowance, or whose provider reports one, with warnings: it ended or
        ends soon, little is left, its price or its models' rates aren't set. Reading a report can call the provider
        (at most once in a while, see server/costs/plans.py)."""
        today = today or datetime.now(UTC).date()
        prices = self.current_prices()
        views = []
        for platform in _platforms():
            models = _platform_models(platform)
            entry = prices.platform(platform)
            reports = any(issubclass(BaseClient.get_client_class(m.platform, m.type), SubscriptionInfo) for m in models)
            if not models or not (reports or (entry and entry.billing == "allowance")):
                continue
            views.append(self._plan(platform, models, prices, today, reports))
        return views

    def check_plan(self, platform: str) -> PlanView:
        """The platform's plan, asking its provider again."""
        if platform not in _platforms():
            raise UnknownSettingError(f"No client runs {platform} models")
        self.plans.forget(platform)
        models = _platform_models(platform)
        reports = any(issubclass(BaseClient.get_client_class(m.platform, m.type), SubscriptionInfo) for m in models)
        return self._plan(platform, models, self.current_prices(), datetime.now(UTC).date(), reports)

    def _plan(self, platform: str, models: list[Model], prices: Prices, today: date, reports: bool) -> PlanView:
        provider, entry = _provider(platform), prices.platform(platform)
        allowance = entry is not None and entry.billing == "allowance"
        warnings: list[str] = []
        reported, report_error = None, None
        if reports:
            report = self.plans.report(models[0])
            if report.subscription is not None:
                plan = report.subscription
                reported = ReportedPlan(plan.name, plan.allowance, plan.used, plan.left, plan.renews_at, plan.ends_at,
                                        round(report.age))
            else:
                ref = new_reference()
                report_error = f"{provider}'s plan couldn't be read (ref {ref})"
                log_event(logger, logging.WARNING, "plan couldn't be read", platform=platform, ref=ref,
                          error=str(report.error) if report.error else "no report")
        if allowance and entry is not None:
            if entry.ends_on is not None and today > entry.ends_on:
                warnings.append(f"The plan ended on {entry.ends_on.isoformat()}: calls aren't priced until it's "
                                "switched to per use or the new plan is entered.")
            elif entry.ends_on is not None and (entry.ends_on - today).days < ENDS_SOON_DAYS:
                warnings.append(f"The plan ends on {entry.ends_on.isoformat()}.")
            if reported and entry.plan_price is None and reported.name not in entry.plan_prices:
                warnings.append(f"The account is on the {reported.name} plan, whose price isn't set.")
            unpriced = [model.id for model in models if not prices.rates(model)]
            if unpriced:
                warnings.append(f"No rates are set by allowance for {', '.join(unpriced)}.")
        if reported is not None:
            ends = reported.ends_at.date() if reported.ends_at is not None else None
            entered_end = allowance and entry is not None and entry.ends_on is not None
            if ends is not None and today > ends and allowance and not entered_end:
                warnings.append(f"{provider} says the plan ended on {ends.isoformat()}: calls aren't priced until it's "
                                "switched to per use or the new plan is entered.")
            elif ends is not None and today <= ends and (ends - today).days < ENDS_SOON_DAYS:
                warnings.append(f"{provider} says it ends on {ends.isoformat()}.")
            if reported.left is not None and reported.left < reported.allowance * LOW_SHARE:
                renews = f"; it renews on {reported.renews_at.date().isoformat()}" if reported.renews_at else ""
                warnings.append(f"{provider} reports {reported.left:,.0f} of {reported.allowance:,.0f} left{renews}.")
        price = None
        if allowance and entry is not None and reported is not None:
            price = entry.plan_prices.get(reported.name, entry.plan_price)
        return PlanView(platform, provider, entry.billing if entry else None, entry.ends_on if entry else None,
                        reported, price, report_error, warnings)

    def limit_table(self) -> tuple[list[LimitView], list[LimitView]]:
        """The groups' limits, and every other model's, each with the file's, this deployment's and the one in use."""
        limits = self.current_limits()
        own = {each.name: each for each in self.own("limit")}

        def view(name: str, models: list[str]) -> LimitView:
            mine = own.get(name)
            file = LimitFields.of(self.file_limits.limit_of(name)) if self.file_limits.listed(name) else None
            return LimitView(
                name, models, file, mine.value if mine else None, LimitFields.of(limits.limit_of(name)),
                mine.updated_at if mine else None, mine.updated_by if mine else None, limits.unused.get(name),
            )

        groups = [view(name, models) for name, models in sorted(self.file_limits.groups().items())]
        grouped = {model for models in self.file_limits.groups().values() for model in models}
        models = [view(str(model), []) for model in BaseClient.declared_models() if str(model) not in grouped]
        return groups, models


def _bump(session: Session) -> None:
    session.execute(update(SettingsVersionRow).where(SettingsVersionRow.id == 1).values(
        version=SettingsVersionRow.version + 1
    ))


def _platforms() -> list[str]:
    """The platforms a client runs, sorted."""
    return [platform.name for platform in BaseClient.declared_platforms()]


def _platform_models(platform: str) -> list[Model]:
    return [model for model in BaseClient.declared_models() if model.platform == platform]


def _model(name: str) -> Model:
    """The model a client runs by its name ("platform/id")."""
    for model in BaseClient.declared_models():
        if str(model) == name:
            return model
    raise UnknownSettingError(f"No client runs a model named {name}")


def _provider(platform: str) -> str:
    """A platform's provider as the person knows it: its key's provider's name, else its own, capitalized."""
    declared = BaseClient.key_platforms().get(platform)
    return declared.provider if declared else platform.capitalize()


def _said(error: ValueError) -> str:
    """A validation error's problems, without pydantic's framing."""
    if isinstance(error, ValidationError):
        return "; ".join(str(problem["msg"]).removeprefix("Value error, ") for problem in error.errors())
    return str(error)
