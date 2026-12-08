"""Brings the catalog in the database in line with the models the clients declare (MODELS in server/clients/).

The clients say which models exist and what they can do. The catalog stays in the database because projects refer
to its models, and the database decides what code doesn't: which model of each type new projects use (is_default).
A model no client lists any more is retired, not deleted, so projects that use it keep it.

python -m server.db.upgrade runs it after the migrations.
"""

import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from server.clients.base_client import BaseClient
from server.constants.ai_platforms import Model, Platform
from server.db.tables import ModelRow, PlatformRow
from server.logs import log_event

logger = logging.getLogger(__name__)

# The columns a client's declaration decides, besides the platform, ID and type that identify a model.
DECLARED_COLUMNS = (
    "max_reference_images",
    "supports_first_frame",
    "supports_references_with_first_frame",
    "supports_last_frame",
    "clip_seconds",
    "max_change_seconds",
    "aspect_ratios",
    "max_seconds",
    "supports_voice_cloning",
    "supports_seed",
    "supports_audio_reference",
    "supports_sound",
    "max_voices",
    "notes",
)


class CatalogSyncError(RuntimeError):
    """A declared model can't be synced, such as one that changed type."""


@dataclass
class SyncResult:
    """What a sync changed, as "platform/id" names."""

    added: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    retired: list[str] = field(default_factory=list)
    # Default models no client lists, kept active since a default can't be retired.
    kept_defaults: list[str] = field(default_factory=list)
    platforms_changed: list[str] = field(default_factory=list)


def sync_catalog(
    sessions: sessionmaker[Session],
    models: Sequence[Model] | None = None,
    platforms: Sequence[Platform] | None = None,
) -> SyncResult:
    """Make the catalog match models and their platforms (by default, everything the clients declare), in one
    transaction. Running it again changes nothing."""
    if models is None:
        import server.clients  # noqa: F401 (registers every client)

        models = BaseClient.declared_models()
    if platforms is None:
        platforms = BaseClient.declared_platforms()
    declared_platforms = {model.platform: Platform(model.platform) for model in models}
    declared_platforms.update({platform.name: platform for platform in platforms})

    result = SyncResult()
    with sessions.begin() as session:
        _sync_platforms(session, declared_platforms.values(), result)
        session.flush()
        _sync_models(session, models, result)
    return result


def _sync_platforms(session: Session, platforms: Iterable[Platform], result: SyncResult) -> None:
    rows = {row.name: row for row in session.scalars(select(PlatformRow).with_for_update())}
    for platform in platforms:
        row = rows.get(platform.name)
        if row is None:
            session.add(PlatformRow(name=platform.name, default_voice=platform.default_voice))
        elif row.default_voice != platform.default_voice:
            row.default_voice = platform.default_voice
        else:
            continue
        result.platforms_changed.append(platform.name)
        log_event(logger, logging.INFO, "catalog platform synced", platform=platform.name,
                  default_voice=platform.default_voice)


def _sync_models(session: Session, models: Sequence[Model], result: SyncResult) -> None:
    rows = {(row.platform, row.id): row for row in session.scalars(select(ModelRow).with_for_update())}
    for model in models:
        values = _declared_values(model)
        row = rows.get((model.platform, model.id))
        if row is None:
            session.add(ModelRow(platform=model.platform, id=model.id, type=model.type.value, retired=False,
                                 is_default=False, **values))
            result.added.append(str(model))
            log_event(logger, logging.INFO, "catalog model added", model=str(model))
            continue
        if row.type != model.type.value:
            raise CatalogSyncError(
                f"{model} is a {row.type} model in the catalog but its client lists it as {model.type.value}; "
                f"projects use it as a {row.type} model, so give the new one another ID"
            )
        changed = [name for name, value in values.items() if getattr(row, name) != value]
        for name in changed:
            setattr(row, name, values[name])
        if row.retired:
            row.retired = False
            changed.append("retired")
        if changed:
            result.updated.append(str(model))
            log_event(logger, logging.INFO, "catalog model updated", model=str(model), changed=",".join(changed))

    declared = {(model.platform, model.id) for model in models}
    for key, row in sorted(rows.items()):
        name = f"{row.platform}/{row.id}"
        if key in declared or row.retired:
            continue
        if row.is_default:
            result.kept_defaults.append(name)
            log_event(logger, logging.WARNING, "catalog default model kept", model=name,
                      reason="no client lists it, but the default can't be retired; make another model the default")
            continue
        row.retired = True
        result.retired.append(name)
        log_event(logger, logging.INFO, "catalog model retired", model=name, reason="no client lists it")


def _declared_values(model: Model) -> dict[str, object]:
    values: dict[str, object] = {name: getattr(model, name) for name in DECLARED_COLUMNS}
    values["clip_seconds"] = list(model.clip_seconds)
    values["aspect_ratios"] = list(model.aspect_ratios)
    return values
