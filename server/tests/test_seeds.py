import itertools
import random

import pytest
from conftest import KIT_PLATFORM, kit_png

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
    assert image_seeds(kit) == [1111, 42]
    assert pipeline.asset_status(project_id, "character", hero).state == "done"

    pipeline.set_asset_seed(project_id, "character", hero, None)
    assert pipeline.asset_status(project_id, "character", hero).state == "stale"


def test_uploaded_takes_have_no_seed(pipeline, project_id, hero):
    pipeline.upload_asset(project_id, "character", hero, kit_png("drawn by hand"))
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


def test_another_take_of_the_same_inputs_gets_a_new_seed(pipeline, project_id, kit, hero, new_seeds):
    pipeline.set_project_seed(project_id, ModelType.IMAGE, 7)
    pipeline.generate_asset(project_id, "character", hero)
    pipeline.generate_asset(project_id, "character", hero)

    # Seed 7 would only make the first take again.
    assert image_seeds(kit) == [7, 1111]
    assert pipeline.asset_status(project_id, "character", hero).state == "done"

    # Once the inputs change, a run uses the set seed again.
    pipeline.update_character(project_id, hero, description="A rested traveller")
    assert pipeline.asset_status(project_id, "character", hero).state == "stale"
    pipeline.generate_asset(project_id, "character", hero)
    assert image_seeds(kit) == [7, 1111, 7]


def test_another_model_makes_its_own_take_with_the_set_seed(pipeline, project_id, kit, hero, new_seeds, store):
    store.add_model(Model(KIT_PLATFORM, "kit-image-twin", ModelType.IMAGE, max_reference_images=4,
                          aspect_ratios=("16:9", "1:1"), supports_seed=True))
    pipeline.set_project_seed(project_id, ModelType.IMAGE, 7)
    pipeline.generate_asset(project_id, "character", hero)

    # The same request, so the take stays done; seed 7 makes another take with the new model, but only once.
    pipeline.set_model(project_id, "reference_image", KIT_PLATFORM, "kit-image-twin")
    assert pipeline.asset_status(project_id, "character", hero).state == "done"
    pipeline.generate_asset(project_id, "character", hero)
    pipeline.generate_asset(project_id, "character", hero)

    assert image_seeds(kit) == [7, 7, 1111]
    takes = pipeline.asset_slot(project_id, "character", hero).takes
    assert [(take.model, take.seed) for take in takes] == [
        ("kit/kit-image", 7), ("kit/kit-image-twin", 7), ("kit/kit-image-twin", 1111)
    ]


def test_pinning_the_selected_takes_own_seed_keeps_it_done(pipeline, project_id, hero, new_seeds):
    pipeline.set_project_seed(project_id, ModelType.IMAGE, 7)
    pipeline.generate_asset(project_id, "character", hero)
    pipeline.generate_asset(project_id, "character", hero)

    pipeline.set_asset_seed(project_id, "character", hero, 1111)
    assert pipeline.asset_status(project_id, "character", hero).state == "done"

    # The first take was made with 7, not the pinned seed, until the pin goes.
    pipeline.select_asset_take(project_id, "character", hero, 1)
    assert pipeline.asset_status(project_id, "character", hero).state == "stale"
    pipeline.set_asset_seed(project_id, "character", hero, None)
    assert pipeline.asset_status(project_id, "character", hero).state == "done"


# Project and entry seeds


def test_new_projects_get_a_random_seed_for_every_model_type(pipeline, monkeypatch):
    seeds = itertools.count(100)
    monkeypatch.setattr(random, "randint", lambda low, high: next(seeds))

    project = pipeline.create_project("Seeded", "A test")

    assert project.seeds == {model_type: 100 + i for i, model_type in enumerate(ModelType)}
    assert pipeline.load_project(project.id).seeds == project.seeds
    assert pipeline.create_project("Chosen", "A test", seeds={ModelType.IMAGE: 5}).seeds == {ModelType.IMAGE: 5}
    with pytest.raises(ValueError, match=f"from 0 to {MAX_SEED}"):
        pipeline.create_project("Too big", "A test", seeds={ModelType.IMAGE: MAX_SEED + 1})


def test_a_project_seed_is_used_by_every_run_of_its_type_and_is_an_input(pipeline, project_id, kit, hero):
    pipeline.add_location(project_id, "Crypt", "Damp and dark")
    pipeline.generate_asset(project_id, "character", hero)

    pipeline.set_project_seed(project_id, ModelType.IMAGE, 7)
    status = pipeline.asset_status(project_id, "character", hero)
    assert (status.state, status.seed, status.seed_from) == ("stale", 7, "project")

    pipeline.generate_asset(project_id, "character", hero)
    pipeline.generate_asset(project_id, "location", "crypt")
    assert image_seeds(kit)[1:] == [7, 7]
    assert pipeline.load_project(project_id).seeds == {ModelType.IMAGE: 7}

    pipeline.set_project_seed(project_id, ModelType.IMAGE, None)
    status = pipeline.asset_status(project_id, "character", hero)
    assert (status.state, status.seed, status.seed_from) == ("stale", None, None)
    with pytest.raises(ValueError, match=f"from 0 to {MAX_SEED}"):
        pipeline.set_project_seed(project_id, ModelType.IMAGE, MAX_SEED + 1)


def test_a_project_seed_is_kept_for_a_model_that_doesnt_take_one(pipeline, project_id, kit):
    pipeline.set_project_seed(project_id, ModelType.TEXT, 3)
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")

    assert [seed for model_type, seed in kit.seeds if model_type is ModelType.TEXT] == [None]
    script = next(status for status in pipeline.status(project_id, scene) if status.step == "script")
    assert (script.seed, script.seed_from) == (None, None)
    assert pipeline.load_project(project_id).seeds == {ModelType.TEXT: 3}


def test_an_entry_seed_overrides_the_project_seed_and_an_images_pin_overrides_both(pipeline, project_id, kit, hero):
    pipeline.set_project_seed(project_id, ModelType.IMAGE, 7)
    pipeline.add_extra_image(project_id, "character", hero, "Side view", image_id="side")
    pipeline.set_entry_seed(project_id, "character", hero, 8)
    pipeline.set_asset_seed(project_id, "character", hero, 9, image="side")

    pipeline.generate_asset(project_id, "character", hero)
    pipeline.generate_asset(project_id, "character", hero, image="side")
    assert image_seeds(kit) == [8, 9]
    assert pipeline.load_project(project_id).character(hero).seed == 8

    pipeline.set_asset_seed(project_id, "character", hero, None, image="side")
    status = pipeline.asset_status(project_id, "character", hero, image="side")
    assert (status.state, status.seed, status.seed_from) == ("stale", 8, "entry")
    pipeline.set_entry_seed(project_id, "character", hero, None)
    status = pipeline.asset_status(project_id, "character", hero)
    assert (status.state, status.seed, status.seed_from) == ("stale", 7, "project")


def test_an_entry_seed_is_only_for_its_reference_images(pipeline, project_id, hero):
    pipeline.set_project_seed(project_id, ModelType.IMAGE, 7)
    pipeline.set_entry_seed(project_id, "character", hero, 8)
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")

    keyframes = [status for status in pipeline.status(project_id, scene) if status.step == "keyframe"]
    assert keyframes
    assert {(status.seed, status.seed_from) for status in keyframes} == {(7, "project")}


def test_entry_seeds_are_checked(pipeline, project_id, hero):
    pipeline.add_prop(project_id, "Fizz", "A red can", must_match=True)
    with pytest.raises(ValueError, match="must match the real object"):
        pipeline.set_entry_seed(project_id, "prop", "fizz", 5)
    # Unsetting is always allowed.
    pipeline.set_entry_seed(project_id, "prop", "fizz", None)
    with pytest.raises(ValueError, match=f"from 0 to {MAX_SEED}"):
        pipeline.set_entry_seed(project_id, "character", hero, MAX_SEED + 1)
    with pytest.raises(LookupError, match="No location 'crypt'"):
        pipeline.set_entry_seed(project_id, "location", "crypt", 5)


# Mock


def test_mock_models_take_seeds_and_make_the_same_output_for_the_same_one(store):
    for model in store.load_catalog().models("mock"):
        assert model.supports_seed, model
    model = store.load_catalog().model("mock", "mock-image")
    mock, cat = MockImageClient(model), ImageInput(prompt="a cat")

    outputs = {mock.generate(cat, seed=seed) for seed in range(20)}
    assert mock.generate(cat, seed=5) == mock.generate(cat, seed=5) == random.Random("5\na cat").choice(mock.OUTPUTS)
    assert len(outputs) > 1


def test_one_seed_gives_mock_images_of_different_prompts_different_colors(store):
    mock = MockImageClient(store.load_catalog().model("mock", "mock-image"))

    outputs = {mock.generate(ImageInput(prompt=f"Character {number}"), seed=5) for number in range(20)}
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


def test_api_sets_project_and_entry_seeds(client, pipeline, project_id, hero):
    project = f"/projects/{project_id}"
    pipeline.add_location(project_id, "Crypt", "Damp and dark")
    pipeline.add_prop(project_id, "Lamp", "Brass")
    assert client.put(project + "/seeds/image", json={"seed": 7}).status_code == 204
    assert client.put(project + "/characters/hero/seed", json={"seed": 8}).status_code == 204
    assert client.put(project + "/locations/crypt/seed", json={"seed": 9}).status_code == 204
    assert client.put(project + "/props/lamp/seed", json={"seed": 10}).status_code == 204

    body = client.get(project).json()
    assert body["seeds"] == {"image": 7}
    assert [entry["seed"] for entry in body["characters"] + body["locations"] + body["props"]] == [8, 9, 10]
    status = client.get(project + "/assets/character/hero").json()["status"]
    assert (status["seed"], status["seed_from"]) == (8, "entry")

    assert client.put(project + "/seeds/pictures", json={"seed": 7}).status_code == 422
    assert client.put(project + "/characters/hero/seed", json={"seed": -1}).status_code == 422
    assert client.put(project + "/seeds/image", json={"seed": None}).status_code == 204
    assert client.get(project).json()["seeds"] == {}


def test_api_creates_projects_with_seeds(client, monkeypatch):
    monkeypatch.setattr(random, "randint", lambda low, high: 4)
    chosen = client.post("/projects", json={"title": "Chosen", "premise": "A test", "seeds": {"image": 3}})
    assert chosen.json()["seeds"] == {"image": 3}
    picked = client.post("/projects", json={"title": "Picked", "premise": "A test"})
    assert picked.json()["seeds"] == {model_type.value: 4 for model_type in ModelType}


def test_api_returns_the_seed_of_takes_and_suggestions(client, pipeline, project_id, kit, hero, new_seeds):
    pipeline.generate_asset(project_id, "character", hero)
    assert client.get(f"/projects/{project_id}/assets/character/{hero}").json()["slot"]["takes"][0]["seed"] == 1111

    models = {"image": {"platform": "kit", "model_id": "kit-image"}}
    suggested = client.post("/suggestions", json={"field": "image", "draft": DRAFT, "models": models, "seed": 5,
                                                   "entry": {"kind": "character", "index": 0}})
    assert suggested.json()["seed"] == 5
    images = {model["id"]: model["supports_seed"] for model in client.get("/models?type=image").json()}
    assert (images["kit-image"], images["mock-image"]) == (True, True)
