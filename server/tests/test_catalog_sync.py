import dataclasses
import logging

import pytest

from server.catalog_sync import CatalogSyncError, sync_catalog
from server.clients.base_client import BaseClient
from server.constants.ai_platforms import Model, ModelType, Platform

VIDEO, TEXT = ModelType.VIDEO, ModelType.TEXT
NEW = Model("synced", "new-video", VIDEO, clip_seconds=(5,), aspect_ratios=("16:9",), notes="First notes")


def sync(db_sessions, *models, platforms=()):
    """Sync the clients' models plus models, so only test models change."""
    return sync_catalog(db_sessions, [*BaseClient.declared_models(), *models], [*BaseClient.declared_platforms(),
                                                                                *platforms])


def test_the_test_database_has_every_declared_model(store):
    catalog = store.load_catalog()
    for model in BaseClient.declared_models():
        loaded = catalog.model(model.platform, model.id)
        assert loaded == dataclasses.replace(model, is_default=loaded.is_default)
    for platform in BaseClient.declared_platforms():
        assert catalog.platform(platform.name) == platform


def test_models_no_client_lists_are_retired(store):
    declared = {(model.platform, model.id) for model in BaseClient.declared_models()}
    undeclared = [model for model in store.load_catalog().models(include_retired=True)
                  if (model.platform, model.id) not in declared]
    assert undeclared, "the seed migrations added models without clients, such as the Anthropic ones"
    assert all(model.retired for model in undeclared)


def test_a_second_sync_changes_nothing(db_sessions):
    result = sync(db_sessions)
    assert (result.added, result.updated, result.retired, result.kept_defaults, result.platforms_changed) == (
        [], [], [], [], []
    )


def test_a_new_model_is_added_with_its_platform(db_sessions, store):
    result = sync(db_sessions, NEW)

    assert result.added == ["synced/new-video"]
    assert result.platforms_changed == ["synced"]
    assert store.load_catalog().model("synced", "new-video") == NEW
    assert store.load_catalog().platform("synced") == Platform("synced")


def test_changed_capabilities_and_notes_are_updated(db_sessions, store):
    sync(db_sessions, NEW)
    changed = dataclasses.replace(NEW, clip_seconds=(5, 10), supports_seed=True, notes="Checked again")

    result = sync(db_sessions, changed)

    assert result.updated == ["synced/new-video"]
    assert store.load_catalog().model("synced", "new-video") == changed


def test_an_unlisted_model_is_retired_and_comes_back_when_listed_again(db_sessions, store):
    sync(db_sessions, NEW)

    assert sync(db_sessions).retired == ["synced/new-video"]
    assert store.load_catalog().model("synced", "new-video").retired

    assert sync(db_sessions, NEW).updated == ["synced/new-video"]
    assert not store.load_catalog().model("synced", "new-video").retired


def test_an_unlisted_default_model_is_kept_with_a_warning(db_sessions, store, caplog):
    sync(db_sessions, NEW)
    store.set_default_model("synced", "new-video")

    with caplog.at_level(logging.WARNING, logger="server.catalog_sync"):
        result = sync(db_sessions)

    assert result.kept_defaults == ["synced/new-video"]
    assert result.retired == []
    model = store.load_catalog().model("synced", "new-video")
    assert model.is_default and not model.retired
    assert "catalog default model kept" in caplog.text


def test_a_sync_leaves_the_default_alone(db_sessions, store):
    sync(db_sessions, NEW)
    store.set_default_model("synced", "new-video")

    sync(db_sessions, dataclasses.replace(NEW, notes="Checked again"))

    assert store.load_catalog().default_model(VIDEO) == dataclasses.replace(NEW, notes="Checked again", is_default=True)


def test_a_platforms_default_voice_follows_its_clients(db_sessions, store):
    sync(db_sessions, NEW, platforms=[Platform("synced", default_voice="calm")])
    assert store.load_catalog().platform("synced").default_voice == "calm"

    result = sync(db_sessions, NEW, platforms=[Platform("synced", default_voice="loud")])

    assert result.platforms_changed == ["synced"]
    assert store.load_catalog().platform("synced").default_voice == "loud"


def test_a_model_that_changes_type_is_refused_and_nothing_changes(db_sessions, store):
    sync(db_sessions, NEW)

    with pytest.raises(CatalogSyncError, match="give the new one another ID"):
        sync(db_sessions, dataclasses.replace(NEW, type=TEXT, clip_seconds=()), dataclasses.replace(NEW, id="other"))

    catalog = store.load_catalog()
    assert catalog.model("synced", "new-video").type is VIDEO
    assert "other" not in {model.id for model in catalog.models("synced", include_retired=True)}
