import random

import pytest
from conftest import KIT_PLATFORM

from server.clients.mock_client.mock_image_client import MockImageClient
from server.clients.payloads import ImageInput
from server.constants.ai_platforms import Model, ModelType
from server.production.models import MAX_SEED
from server.production.suggestions import SuggestionRequest

# The kit's image model takes a seed; its text model doesn't.
DRAFT = {"title": "Seeds", "premise": "A test", "characters": [{"name": "Hero", "description": "Tired"}]}


@pytest.fixture
def hero(pipeline, project_id):
    pipeline.add_character(project_id, "Hero", "A tired traveller")
    return "hero"


@pytest.fixture
def new_seeds(monkeypatch):
    """The seeds runs and suggestions pick, in order, in place of random ones."""
    seeds = iter([1111, 2222, 3333])
    monkeypatch.setattr(random, "randint", lambda low, high: next(seeds))


def image_seeds(kit):
    return [seed for model_type, seed in kit.seeds if model_type is ModelType.IMAGE]


# Runs


def test_runs_give_models_that_take_one_a_new_seed_and_record_it(pipeline, project_id, kit, hero, new_seeds):
    pipeline.generate_asset(project_id, "character", hero)
    pipeline.generate_asset(project_id, "character", hero)

    assert image_seeds(kit) == [1111, 2222]
    slot = pipeline.asset_slot(project_id, "character", hero)
    assert [take.seed for take in slot.takes] == [1111, 2222]
    # A seed picked at random isn't an input.
    assert pipeline.asset_status(project_id, "character", hero).state == "done"


def test_models_that_dont_take_a_seed_get_none(pipeline, project_id, kit):
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")

    assert [seed for model_type, seed in kit.seeds if model_type is ModelType.TEXT] == [None]
    assert pipeline.slot(project_id, scene, "script").selected_take().seed is None


def test_a_pinned_seed_is_used_by_every_run_and_is_an_input(pipeline, project_id, kit, hero, new_seeds):
    pipeline.generate_asset(project_id, "character", hero)

    pipeline.set_asset_seed(project_id, "character", hero, 42)

    assert pipeline.asset_slot(project_id, "character", hero).seed == 42
    assert pipeline.asset_status(project_id, "character", hero).state == "stale"
    pipeline.generate_asset(project_id, "character", hero)
    pipeline.generate_asset(project_id, "character", hero)
    assert image_seeds(kit) == [1111, 42, 42]
    assert pipeline.asset_status(project_id, "character", hero).state == "done"

    pipeline.set_asset_seed(project_id, "character", hero, None)
    assert pipeline.asset_status(project_id, "character", hero).state == "stale"


def test_uploaded_takes_have_no_seed(pipeline, project_id, hero):
    pipeline.upload_asset(project_id, "character", hero, b"\x89PNG drawn by hand")
    assert pipeline.asset_slot(project_id, "character", hero).selected_take().seed is None


def test_seeds_are_pinned_only_for_models_that_take_one(pipeline, project_id, kit, hero):
    scene = pipeline.new_scene(project_id)
    with pytest.raises(ValueError, match="kit/kit-text doesn't take a seed"):
        pipeline.set_seed(project_id, scene, "script", 7)
    pipeline.run(project_id, scene, "script")
    with pytest.raises(ValueError, match="subtitles doesn't use a model"):
        pipeline.set_seed(project_id, scene, "subtitles", 7)
    with pytest.raises(ValueError, match=f"from 0 to {MAX_SEED}"):
        pipeline.set_asset_seed(project_id, "character", hero, MAX_SEED + 1)
    # Unpinning is always allowed.
    pipeline.set_seed(project_id, scene, "script", None)


def test_a_pinned_seed_is_ignored_by_a_model_that_doesnt_take_one(pipeline, project_id, kit, hero, store):
    store.add_model(Model(KIT_PLATFORM, "kit-image-plain", ModelType.IMAGE, aspect_ratios=("1:1",)))
    pipeline.set_asset_seed(project_id, "character", hero, 42)

    pipeline.set_model(project_id, "reference_image", KIT_PLATFORM, "kit-image-plain")
    pipeline.generate_asset(project_id, "character", hero)

    assert image_seeds(kit) == [None]
    # The pin stays, for when a model that takes seeds is chosen again.
    assert pipeline.asset_slot(project_id, "character", hero).seed == 42
    assert pipeline.asset_status(project_id, "character", hero).state == "done"


# Mock


def test_mock_models_take_seeds_and_make_the_same_output_for_the_same_one(store):
    for model in store.load_catalog().models("mock"):
        assert model.supports_seed, model
    model = store.load_catalog().model("mock", "mock-image")
    mock, cat = MockImageClient(model), ImageInput(prompt="a cat")

    outputs = {mock.generate(cat, seed=seed) for seed in range(20)}
    assert mock.generate(cat, seed=5) == mock.generate(cat, seed=5) == random.Random(5).choice(mock.OUTPUTS)
    assert len(outputs) > 1


# Suggestions


def test_suggestions_take_a_seed_for_models_that_take_one(pipeline, kit, kit_catalog, new_seeds):
    models = {"image": {"platform": "kit", "model_id": "kit-image"}}
    entry = {"kind": "character", "index": 0}
    seeded = SuggestionRequest.model_validate({"field": "image", "draft": DRAFT, "entry": entry, "models": models,
                                               "seed": 9})
    unseeded = SuggestionRequest.model_validate({"field": "image", "draft": DRAFT, "entry": entry, "models": models})

    assert pipeline.suggest(seeded).seed == 9
    assert pipeline.suggest(unseeded).seed == 1111
    assert image_seeds(kit) == [9, 1111]


def test_suggestions_refuse_a_seed_for_models_that_dont_take_one(pipeline, kit, kit_catalog):
    models = {"text": {"platform": "kit", "model_id": "kit-text"}}
    request = SuggestionRequest.model_validate({"field": "title", "draft": DRAFT, "models": models, "seed": 9})
    with pytest.raises(ValueError, match="kit/kit-text doesn't take a seed"):
        pipeline.suggest(request)
    unseeded = SuggestionRequest.model_validate({"field": "title", "draft": DRAFT, "models": models})
    assert pipeline.suggest(unseeded).seed is None


# API


def test_api_pins_seeds(client, pipeline, project_id, kit, hero):
    asset = f"/projects/{project_id}/assets/character/{hero}"
    assert client.put(asset + "/seed", json={"seed": 42}).status_code == 204
    assert client.get(asset).json()["slot"]["seed"] == 42
    assert client.put(asset + "/seed", json={"seed": None}).status_code == 204
    assert client.put(asset + "/seed", json={"seed": -1}).status_code == 422
    assert client.put(asset + "/seed", json={}).status_code == 422

    scene = pipeline.new_scene(project_id)
    refused = client.put(f"/projects/{project_id}/scenes/{scene}/slots/script/seed", json={"seed": 1})
    assert (refused.status_code, refused.json()["detail"]) == (400, "kit/kit-text doesn't take a seed")


def test_api_returns_the_seed_of_takes_and_suggestions(client, pipeline, project_id, kit, hero, new_seeds):
    pipeline.generate_asset(project_id, "character", hero)
    assert client.get(f"/projects/{project_id}/assets/character/{hero}").json()["slot"]["takes"][0]["seed"] == 1111

    models = {"image": {"platform": "kit", "model_id": "kit-image"}}
    suggested = client.post("/suggestions", json={"field": "image", "draft": DRAFT, "models": models, "seed": 5,
                                                   "entry": {"kind": "character", "index": 0}})
    assert suggested.json()["seed"] == 5
    images = {model["id"]: model["supports_seed"] for model in client.get("/models?type=image").json()}
    assert (images["kit-image"], images["mock-image"]) == (True, True)
