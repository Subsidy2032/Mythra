"""How much each model may be used: how many requests run at once, and how many start in a minute or a day. Read from
server/model_limits.toml, with this deployment's own set on the settings page over it (server/deployment/settings.py).

A limit counts every generation that uses its models, across workers (JobQueue.start_generation). Models in a group
share the group's limit, keyed by the group's name; any other model's is its own, keyed by its name ("platform/id").
A model the file doesn't list runs one request at a time, with no limit per minute or day.

    limits = load_limits()
    limits.limit_for(model)   # Limit(key="sync", at_once=1)
"""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Annotated, Any, Protocol

from pydantic import Field

from server.config_files import read_toml, validate
from server.constants.ai_platforms import Model
from server.paths import MODEL_LIMITS_FILE
from server.production.models import Id, Record

DEFAULT_AT_ONCE = 1

ModelName = Annotated[str, Field(pattern=r"^[^/\s]+(/[^/\s]+)+$")]
# Strict, so true isn't read as 1.
Size = Annotated[int, Field(strict=True, ge=1)]


class LimitsConfigError(ValueError):
    """The limits file, or a limit set on the settings page, is invalid."""


@dataclass(frozen=True)
class Limit:
    # What generations count against: a group's name, or the model's.
    key: str
    # How many generations of it run at once.
    at_once: int = DEFAULT_AT_ONCE
    # How many start in any minute, or any 24 hours; None for no such limit.
    per_minute: int | None = None
    per_day: int | None = None


class _Entry(Record):
    at_once: Size = DEFAULT_AT_ONCE
    per_minute: Size | None = None
    per_day: Size | None = None


class _Group(_Entry):
    models: list[ModelName]


class _File(Record):
    groups: dict[Id, _Group] = {}
    # A number is how many run at once.
    models: dict[ModelName, Size | _Entry] = {}


class _Own(Record):
    """A limit set on the settings page: what it sets, over the file's; None clears one (at_once back to 1)."""

    at_once: Size | None = None
    per_minute: Size | None = None
    per_day: Size | None = None


class LimitSource(Protocol):
    def current_limits(self) -> "Limits":
        """The limits to use now."""
        ...


class Limits:
    def __init__(
        self, limits: Mapping[str, Limit], groups: Mapping[str, str], unused: Mapping[str, str] | None = None
    ) -> None:
        # Each key's limit, and the group of each model in one.
        self._limits = dict(limits)
        self._groups = dict(groups)
        # This deployment's own limits that couldn't be used, by name, with why.
        self.unused = dict(unused or {})

    @classmethod
    def parse(cls, data: Mapping, own: Mapping[str, Mapping[str, Any]] | None = None) -> "Limits":
        """Limits from a limits file's contents (LimitsConfigError when it's invalid), with this deployment's own (by
        group or model name) over them, each setting what it gives and keeping the file's others. An own limit that
        can't be used (a group the file no longer has, a model now in a group) is left out, and listed in unused with
        why, rather than refused: what's stored was checked when it was saved."""
        parsed = _validate(_File, data)
        limits: dict[str, Limit] = {}
        for name, entry in parsed.models.items():
            limits[name] = Limit(name, at_once=entry) if isinstance(entry, int) else _limit(name, entry)
        groups: dict[str, str] = {}
        for name, group in parsed.groups.items():
            limits[name] = _limit(name, group)
            for model in group.models:
                if model in groups or model in parsed.models:
                    raise LimitsConfigError(f"{model} is listed twice; a model has one limit")
                groups[model] = name
        unused: dict[str, str] = {}
        for key, value in (own or {}).items():
            try:
                if key in groups:
                    raise LimitsConfigError(f"{key} shares the {groups[key]} group's limit; set the group's instead")
                if key not in parsed.groups and "/" not in key:
                    raise LimitsConfigError(f"No group {key!r}; a model is named platform/id")
                given = _validate(_Own, value, key).model_dump(exclude_unset=True)
            except LimitsConfigError as error:
                unused[key] = str(error)
                continue
            if "at_once" in given and given["at_once"] is None:
                given["at_once"] = DEFAULT_AT_ONCE
            limits[key] = replace(limits.get(key, Limit(key)), **given)
        return cls(limits, groups, unused)

    def current_limits(self) -> "Limits":
        return self

    def group_of(self, model: str) -> str | None:
        """The group a model ("platform/id") shares a limit with, if any."""
        return self._groups.get(model)

    def listed(self, key: str) -> bool:
        """Whether a group or a model has a limit of its own, rather than one at a time."""
        return key in self._limits

    def groups(self) -> dict[str, list[str]]:
        """Each group's models, by the group's name."""
        found: dict[str, list[str]] = {}
        for model, group in sorted(self._groups.items()):
            found.setdefault(group, []).append(model)
        return found

    def limit_of(self, key: str) -> Limit:
        """The limit of a group or a model by its name."""
        return self._limits.get(key, Limit(key))

    def limit_for(self, model: Model) -> Limit:
        name = str(model)
        key = self._groups.get(name, name)
        return self._limits.get(key, Limit(key))

    def models(self) -> set[str]:
        """The names of the models the limits name, in groups or on their own."""
        return set(self._groups) | {key for key in self._limits if "/" in key}


def load_limits(path: Path = MODEL_LIMITS_FILE) -> Limits:
    """The limits in path alone, without this deployment's own."""
    data = read_toml(path, LimitsConfigError)
    try:
        return Limits.parse(data)
    except LimitsConfigError as error:
        raise LimitsConfigError(f"{path.name}: {error}") from error


def _limit(key: str, entry: _Entry) -> Limit:
    return Limit(key, at_once=entry.at_once, per_minute=entry.per_minute, per_day=entry.per_day)


def _validate[T: Record](model: type[T], data: object, where: str = "") -> T:
    return validate(model, data, LimitsConfigError, where)
