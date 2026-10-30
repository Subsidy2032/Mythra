"""How much each model may be used: how many requests run at once, and how many start in a minute or a day. Read from
server/model_limits.toml, with the MYTHRA_MODEL_LIMITS setting over it.

A limit counts every generation that uses its models, across workers (JobQueue.start_generation). Models in a group
share the group's limit, keyed by the group's name; any other model's is its own, keyed by its name ("platform/id").
A model the file doesn't list runs one request at a time, with no limit per minute or day.

    limits = load_limits()
    limits.limit_for(model)   # Limit(key="sync", at_once=1)
"""

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Annotated

import pydantic
from pydantic import Field

from server.config import get_settings
from server.constants.ai_platforms import Model
from server.paths import MODEL_LIMITS_FILE
from server.production.models import Id, Record

DEFAULT_AT_ONCE = 1

ModelName = Annotated[str, Field(pattern=r"^[^/\s]+/[^/\s]+$")]
# Strict, so true isn't read as 1.
Size = Annotated[int, Field(strict=True, ge=1)]


class LimitsConfigError(ValueError):
    """The limits file, or the setting over it, is invalid."""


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


class Limits:
    def __init__(self, limits: Mapping[str, Limit], groups: Mapping[str, str]) -> None:
        # Each key's limit, and the group of each model in one.
        self._limits = dict(limits)
        self._groups = dict(groups)

    @classmethod
    def parse(cls, data: Mapping, overrides: Mapping[str, int | Mapping[str, int]] | None = None) -> "Limits":
        """Limits from a limits file's contents, with overrides (by group or model name) over them. An override sets
        what it gives: a number is how many run at once, and a mapping sets any of at_once, per_minute and per_day,
        keeping the file's others."""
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
        for key, override in (overrides or {}).items():
            if key in groups:
                raise LimitsConfigError(f"{key} shares the {groups[key]} group's limit; set the group's instead")
            if key not in parsed.groups and "/" not in key:
                raise LimitsConfigError(f"No group {key!r}; a model is named platform/id")
            given = _validate(_Entry, {"at_once": override} if isinstance(override, int) else override, key)
            limits[key] = replace(limits.get(key, Limit(key)), **given.model_dump(exclude_unset=True))
        return cls(limits, groups)

    def limit_for(self, model: Model) -> Limit:
        name = str(model)
        key = self._groups.get(name, name)
        return self._limits.get(key, Limit(key))

    def models(self) -> set[str]:
        """The names of the models the limits name, in groups or on their own."""
        return set(self._groups) | {key for key in self._limits if "/" in key}


def load_limits(
    path: Path = MODEL_LIMITS_FILE, overrides: Mapping[str, int | Mapping[str, int]] | None = None
) -> Limits:
    """The limits in path, with overrides (the MYTHRA_MODEL_LIMITS setting by default) over them."""
    try:
        data = tomllib.loads(path.read_text())
    except tomllib.TOMLDecodeError as error:
        raise LimitsConfigError(f"{path.name}: {error}") from error
    try:
        return Limits.parse(data, get_settings().mythra_model_limits if overrides is None else overrides)
    except LimitsConfigError as error:
        raise LimitsConfigError(f"{path.name}: {error}") from error


def _limit(key: str, entry: _Entry) -> Limit:
    return Limit(key, at_once=entry.at_once, per_minute=entry.per_minute, per_day=entry.per_day)


def _validate[T: Record](model: type[T], data: object, where: str = "") -> T:
    try:
        return model.model_validate(data)
    except pydantic.ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(map(str, (where, *each['loc']) if where else each['loc']))}: {each['msg']}"
            for each in error.errors()
        )
        raise LimitsConfigError(problems) from error
