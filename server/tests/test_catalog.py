import dataclasses

import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from server.catalog import Catalog, ModelNotFoundError, PlatformNotFoundError
from server.clients.base_client import BaseClient
from server.constants.ai_platforms import Model, ModelType, Platform
from server.db.tables import ModelRow, ModelTypeRow

TEXT, VIDEO = ModelType.TEXT, ModelType.VIDEO


@pytest.fixture
def catalog():
    """A catalog with known contents, independent of the seeded models."""
    return Catalog(
        [
            Model("beta", "beta-video", VIDEO),
            Model("alpha", "alpha-text", TEXT),
            Model("alpha", "alpha-video", VIDEO),
            Model("alpha", "alpha-old", TEXT, retired=True),
            Model("zeta", "zeta-text", TEXT, is_default=True),
        ],
        [Platform("alpha", default_voice="alpha-voice"), Platform("empty")],
    )


# Catalog lookups


def test_platforms_are_listed_once_in_order(catalog):
    assert catalog.platforms() == ["alpha", "beta", "empty", "zeta"]


def test_platform_lookup_and_default_voice(catalog):
    assert catalog.platform("alpha").default_voice == "alpha-voice"
    assert catalog.platform("beta") == Platform("beta")
    with pytest.raises(PlatformNotFoundError):
        catalog.platform("gamma")


def test_model_lookup(catalog):
    assert catalog.model("alpha", "alpha-video") == Model("alpha", "alpha-video", VIDEO)


def test_unknown_platform_and_model_fail_differently(catalog):
    with pytest.raises(PlatformNotFoundError):
        catalog.model("gamma", "alpha-video")
    with pytest.raises(ModelNotFoundError):
        catalog.model("alpha", "missing")


def test_models_filter_by_platform_and_type_and_hide_retired(catalog):
    assert [m.id for m in catalog.models("alpha")] == ["alpha-text", "alpha-video"]
    assert [m.id for m in catalog.models(model_type=VIDEO)] == ["alpha-video", "beta-video"]
    assert [m.id for m in catalog.models("alpha", TEXT, include_retired=True)] == ["alpha-old", "alpha-text"]


def test_retired_models_can_still_be_looked_up(catalog):
    assert catalog.model("alpha", "alpha-old").retired


def test_default_model_is_the_one_marked_default(catalog):
    assert catalog.default_model(TEXT).id == "zeta-text"
    with pytest.raises(ModelNotFoundError):
        catalog.default_model(VIDEO)


def test_model_basics():
    model = Model("alpha", "alpha-video", VIDEO)
    assert str(model) == "alpha/alpha-video"
    assert (model.max_reference_images, model.supports_first_frame, model.clip_seconds) == (0, False, ())
    assert not model.retired
    with pytest.raises(dataclasses.FrozenInstanceError):
        model.id = "other"  # pyright: ignore[reportAttributeAccessIssue]


# The seeded catalog in the database


def test_seeded_catalog_has_consistent_models(store):
    models = store.load_catalog().models(include_retired=True)
    assert models
    for model in models:
        assert model.id
        assert model.max_reference_images >= 0
        assert all(seconds > 0 for seconds in model.clip_seconds)
        assert list(model.clip_seconds) == sorted(set(model.clip_seconds))


@pytest.mark.parametrize("model_type", ModelType, ids=lambda t: t.value)
def test_every_type_has_a_runnable_default(store, model_type):
    model = store.load_catalog().default_model(model_type)
    assert not model.retired
    assert BaseClient.has_client(model.platform, model.type)


def test_changing_the_default_model(store):
    old_default = store.load_catalog().default_model(VIDEO)
    store.add_model(Model("newplatform", "new-video", VIDEO))

    store.set_default_model("newplatform", "new-video")

    catalog = store.load_catalog()
    assert str(catalog.default_model(VIDEO)) == "newplatform/new-video"
    assert not catalog.model(old_default.platform, old_default.id).is_default


def test_default_model_cannot_be_retired_and_retired_model_cannot_be_default(store):
    default = store.load_catalog().default_model(VIDEO)
    with pytest.raises(ValueError, match="choose another default"):
        store.retire_model(default.platform, default.id)

    store.add_model(Model("newplatform", "old-video", VIDEO, retired=True))
    with pytest.raises(ValueError, match="retired"):
        store.set_default_model("newplatform", "old-video")


def test_database_allows_only_one_default_per_type(store):
    with pytest.raises(IntegrityError):
        store.add_model(Model("newplatform", "second-default", VIDEO, is_default=True))


def test_added_platform_keeps_its_default_voice(store):
    store.add_platform(Platform("newplatform", default_voice="narrator-1"))
    assert store.load_catalog().platform("newplatform").default_voice == "narrator-1"


def test_added_models_are_loaded(store):
    model = Model("newplatform", "new-video", VIDEO, max_reference_images=2, supports_first_frame=True,
                  clip_seconds=(5, 10), aspect_ratios=("16:9", "9:16"), notes="Checked against the docs")
    store.add_model(model)
    assert store.load_catalog().model("newplatform", "new-video") == model


def test_duplicate_models_are_rejected(store):
    store.add_model(Model("newplatform", "new-video", VIDEO))
    with pytest.raises(IntegrityError):
        store.add_model(Model("newplatform", "new-video", VIDEO))


def test_retired_models_stay_in_the_catalog(store):
    store.add_model(Model("newplatform", "new-video", VIDEO))
    store.retire_model("newplatform", "new-video")

    catalog = store.load_catalog()
    assert catalog.model("newplatform", "new-video").retired
    assert catalog.models("newplatform") == []


def test_retiring_an_unknown_model_fails(store):
    with pytest.raises(ModelNotFoundError):
        store.retire_model("newplatform", "missing")


def test_model_types_in_the_database_match_the_code(db_sessions):
    with db_sessions() as session:
        stored = set(session.scalars(select(ModelTypeRow.name)))
    assert stored == {model_type.value for model_type in ModelType}, (
        "ModelType and the model_types table differ; add a migration for the new or removed type"
    )


def test_unknown_model_type_is_rejected(db_sessions):
    row = ModelRow(platform="mock", id="typo-model", type="vidoe", capabilities={}, retired=False, notes="")
    with pytest.raises(IntegrityError), db_sessions.begin() as session:
        session.add(row)


def test_a_model_in_use_cannot_be_deleted(pipeline, db_sessions):
    project = pipeline.create_project("Uses Defaults", "A premise")
    choice = project.model_choices["script"]

    with pytest.raises(IntegrityError), db_sessions.begin() as session:
        session.execute(delete(ModelRow).where(ModelRow.platform == choice.platform, ModelRow.id == choice.model_id))


def test_a_models_capabilities_go_to_the_catalog_and_back_as_they_were(store):
    model = Model("kit", "kit-roundtrip", ModelType.VIDEO, max_reference_images=2, clip_seconds=(4, 8),
                  aspect_ratios=("16:9",), max_change_seconds=8, supports_sound=True, notes="Checked")
    store.add_model(model)

    assert store.load_catalog().model("kit", "kit-roundtrip") == model


def test_a_capability_the_catalog_lacks_is_not_supported_and_one_model_lost_is_ignored():
    model = Model.from_catalog("kit", "old", ModelType.IMAGE, {"max_reference_images": 3, "supports_magic": True})

    assert (model.max_reference_images, model.supports_seed, model.clip_seconds) == (3, False, ())
