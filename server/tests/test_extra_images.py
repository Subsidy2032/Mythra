import json
from datetime import timedelta

import pytest
from conftest import script_dict, shot, states

from server.constants.ai_platforms import ModelType
from server.production.pipeline import StepFailedError
from server.production.suggestions import SuggestionRequest
from server.production.target import Target


@pytest.fixture
def hero(pipeline, project_id):
    """A character with a side view besides the main image."""
    pipeline.add_character(project_id, "Hero", "A tired traveller")
    pipeline.add_extra_image(project_id, "character", "hero", "Side view")
    return "hero"


def scene_with(pipeline, project_id, kit, *shots) -> int:
    """A scene whose script is these shots, with the bible as it is."""
    script = script_dict(list(shots), new_characters=[], new_locations=[])
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    return scene


def image_prompts(kit):
    return [request.prompt for request in kit.calls_of(ModelType.IMAGE)]


# The bible


def test_extra_images_are_added_with_a_label_and_an_id(pipeline, project_id, hero):
    back = pipeline.add_extra_image(project_id, "character", hero, " Back ", image_id="rear")

    assert (back.id, back.label) == ("rear", "Back")
    images = pipeline.load_project(project_id).character(hero).extra_images
    assert [(image.id, image.label) for image in images] == [("side_view", "Side view"), ("rear", "Back")]
    assert pipeline.update_extra_image(project_id, "character", hero, "rear", "From behind").label == "From behind"


@pytest.mark.parametrize(("label", "image_id", "error"), [
    ("Side view", None, "already has an image 'side_view'"),
    ("Main", None, "already has an image 'main'"),
    ("  ", None, "needs a label"),
])
def test_extra_images_need_a_label_and_a_new_id(pipeline, project_id, hero, label, image_id, error):
    with pytest.raises(ValueError, match=error):
        pipeline.add_extra_image(project_id, "character", hero, label, image_id=image_id)


def test_each_image_has_its_own_takes(pipeline, project_id, kit, hero):
    pipeline.generate_asset(project_id, "character", hero)
    pipeline.generate_asset(project_id, "character", hero, image="side_view")
    pipeline.upload_asset(project_id, "character", hero, b"\x89PNG side", image="side_view")

    assert image_prompts(kit) == [
        "Character reference of Hero: A tired traveller. Full body, neutral pose, plain background."
        " Style: Muted film look",
        "Character reference of Hero: A tired traveller. Showing: Side view. Full body, neutral pose, plain"
        " background. Style: Muted film look",
    ]
    assert len(pipeline.asset_slot(project_id, "character", hero).takes) == 1
    side = pipeline.asset_slot(project_id, "character", hero, image="side_view")
    assert [take.source for take in side.takes] == ["generated", "uploaded"]
    assert side.takes[0].media_key.startswith(f"{project_id}/assets/character/hero/reference_image/side_view/")
    assert pipeline.asset_take_path(project_id, "character", hero, image="side_view").read_bytes() == b"\x89PNG side"


def test_relabelling_an_image_makes_only_it_stale(pipeline, project_id, kit, hero):
    pipeline.generate_asset(project_id, "character", hero)
    pipeline.generate_asset(project_id, "character", hero, image="side_view")

    pipeline.update_extra_image(project_id, "character", hero, "side_view", "Profile")

    assert pipeline.asset_status(project_id, "character", hero, image="side_view").state == "stale"
    assert pipeline.asset_status(project_id, "character", hero).state == "done"


def test_unknown_images_are_refused(pipeline, project_id, hero):
    with pytest.raises(LookupError, match="Hero has no image 'back'"):
        pipeline.generate_asset(project_id, "character", hero, image="back")
    with pytest.raises(LookupError, match="has no image"):
        pipeline.update_extra_image(project_id, "character", hero, "back", "Back")


def test_must_match_props_images_are_all_uploaded(pipeline, project_id, kit):
    pipeline.add_prop(project_id, "Fizz", "A red can", must_match=True)
    pipeline.add_extra_image(project_id, "prop", "fizz", "Open can")

    with pytest.raises(ValueError, match="must match the real object"):
        pipeline.generate_asset(project_id, "prop", "fizz", image="open_can")
    pipeline.upload_asset(project_id, "prop", "fizz", b"\x89PNG open", image="open_can")
    assert pipeline.asset_status(project_id, "prop", "fizz", image="open_can").state == "done"


def test_deleting_an_image_deletes_its_takes(pipeline, project_id, store, hero):
    pipeline.upload_asset(project_id, "character", hero, b"\x89PNG main")
    pipeline.upload_asset(project_id, "character", hero, b"\x89PNG side", image="side_view")
    side = pipeline.asset_take_path(project_id, "character", hero, image="side_view")

    pipeline.delete_extra_image(project_id, "character", hero, "side_view")

    assert pipeline.load_project(project_id).character(hero).extra_images == []
    assert not side.exists()
    assert pipeline.asset_status(project_id, "character", hero).state == "done"
    with pytest.raises(LookupError, match="has no image 'side_view'"):
        pipeline.delete_extra_image(project_id, "character", hero, "side_view")


def test_extra_images_and_their_takes_are_not_orphans(pipeline, project_id, store, hero):
    pipeline.upload_asset(project_id, "character", hero, b"\x89PNG side", image="side_view")
    key = pipeline.asset_slot(project_id, "character", hero, image="side_view").takes[0].media_key
    assert key not in store.orphaned_media(min_age=timedelta(0))


# Shots


@pytest.fixture
def uploaded(pipeline, project_id, hero):
    """The hero's main image and side view, uploaded, so keyframe requests show which one they got."""
    pipeline.upload_asset(project_id, "character", hero, b"main")
    pipeline.upload_asset(project_id, "character", hero, b"side", image="side_view")


def keyframe_references(kit):
    return [request.reference_images for request in kit.calls_of(ModelType.IMAGE) if request.reference_images]


def test_shots_use_the_images_the_script_chose(pipeline, project_id, kit, hero, uploaded):
    scene = scene_with(
        pipeline, project_id, kit,
        shot("Hero in profile", characters=[hero], images={hero: ["side_view"]}),
        shot("Hero turns", characters=[hero], images={hero: ["main", "side_view"]}),
        shot("Hero waits", characters=[hero]),
    )

    pipeline.run(project_id, scene, "keyframe")

    assert keyframe_references(kit) == [(b"side",), (b"main", b"side"), (b"main",)]


def test_scripts_whose_shots_chose_a_deleted_image_go_stale(pipeline, project_id, kit, hero, uploaded):
    profile = shot("Hero in profile", characters=[hero], images={hero: ["side_view"]})
    scene = scene_with(pipeline, project_id, kit, profile)
    pipeline.run(project_id, scene, "keyframe")

    pipeline.delete_extra_image(project_id, "character", hero, "side_view")

    [script] = [status for status in pipeline.status(project_id, scene) if status.step == "script"]
    assert (script.state, script.message) == (
        "stale", "The script uses image 'side_view' of character 'hero', which was deleted",
    )
    # Its keyframe waits for the script to be redone.
    assert states(pipeline, project_id, scene, "keyframe") == {("keyframe", "shot_01"): "stale"}


def test_scene_runs_make_the_images_its_shots_use(pipeline, project_id, kit, hero):
    scene = scene_with(
        pipeline, project_id, kit,
        shot("Hero in profile", characters=[hero], images={hero: ["side_view"]}),
        shot("Hero turns", characters=[hero], images={hero: ["main", "side_view"]}),
    )

    images = [status.target for status in pipeline.status(project_id, scene) if status.step == "reference_image"]
    assert images == [Target.for_asset("character", hero, "side_view"), Target.for_asset("character", hero)]


def test_a_new_image_makes_only_the_shots_that_use_it_stale(pipeline, project_id, kit, hero, uploaded):
    scene = scene_with(
        pipeline, project_id, kit,
        shot("Hero in profile", characters=[hero], images={hero: ["side_view"]}),
        shot("Hero waits", characters=[hero]),
    )
    pipeline.run(project_id, scene, "keyframe")

    pipeline.upload_asset(project_id, "character", hero, b"new side", image="side_view")

    assert states(pipeline, project_id, scene, "keyframe") == {
        ("keyframe", "shot_01"): "stale", ("keyframe", "shot_02"): "done",
    }


@pytest.mark.parametrize(("shots", "error"), [
    ([shot("Empty room", images={"hero": ["side_view"]})], "chooses images of 'hero', which isn't in the shot"),
    ([shot("Hero", characters=["hero"], images={"hero": ["back"]})], "image 'back' of 'hero', which has no such"),
])
def test_the_scripts_image_choices_are_checked(pipeline, project_id, kit, hero, shots, error):
    with pytest.raises(StepFailedError, match=error):
        scene_with(pipeline, project_id, kit, *shots)


def test_characters_the_script_adds_have_only_a_main_image(pipeline, project_id, kit):
    newcomer = {"id": "kid", "name": "Kid", "description": "A curious child"}
    script = script_dict([shot("Kid", characters=["kid"], images={"kid": ["main"]})], new_characters=[newcomer])
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    pipeline.run(project_id, pipeline.new_scene(project_id), "script")

    script["shots"][0]["images"] = {"kid": ["side_view"]}
    with pytest.raises(StepFailedError, match="has no such image"):
        pipeline.run(project_id, pipeline.new_scene(project_id), "script")


def test_the_script_is_told_about_the_other_images(pipeline, project_id, kit, hero):
    scene_with(pipeline, project_id, kit, shot("Hero waits", characters=[hero]))

    [prompt] = kit.calls_of(ModelType.TEXT)
    assert "- hero: Hero, A tired traveller (other images: side_view: Side view)\n" in prompt
    assert '"images": {' in prompt


# Suggestions


def test_suggested_images_can_show_an_extra_images_label(pipeline, project_id, kit):
    draft = {"style": "Noir", "characters": [{"name": "Hero", "description": "Tired"}]}
    request = SuggestionRequest.model_validate({
        "field": "image", "draft": draft, "entry": {"kind": "character", "index": 0}, "image_label": "Side view",
        "project_id": project_id,
    })

    pipeline.suggest(request)

    assert "Hero: Tired. Showing: Side view." in image_prompts(kit)[0]
    with pytest.raises(ValueError, match="only for images"):
        SuggestionRequest.model_validate({"field": "title", "draft": draft, "image_label": "Side view"})


# API


def test_api_extra_images(client, project_id, kit, worker, hero):
    asset = f"/projects/{project_id}/assets/character/{hero}"
    added = client.post(asset + "/images", json={"label": "Back"})
    assert (added.status_code, added.json()) == (201, {"id": "back", "label": "Back"})
    assert client.patch(asset + "/images/back", json={"label": "From behind"}).json()["label"] == "From behind"
    assert client.post(asset + "/images", json={"label": "Back"}).status_code == 400

    uploaded = client.post(asset + "/takes", params={"image": "back"}, files={"file": ("b.png", b"\x89PNG back")})
    assert len(uploaded.json()["takes"]) == 1
    assert client.get(asset + "/file", params={"image": "back"}).content == b"\x89PNG back"
    status = client.get(asset, params={"image": "back"}).json()["status"]
    assert (status["state"], status["target"]["image"]) == ("done", "back")
    assert client.get(asset).json()["slot"]["takes"] == []

    job = client.post(asset + "/jobs", params={"image": "side_view"}).json()
    assert job["asset_image"] == "side_view"
    worker.run_once()
    assert client.get(f"/jobs/{job['id']}").json()["progress"] == [
        {"step": "reference_image", "asset_kind": "character", "asset_id": "hero", "image": "side_view"},
    ]
    assert len(client.get(asset, params={"image": "side_view"}).json()["slot"]["takes"]) == 1

    assert client.get(asset, params={"image": "nope"}).status_code == 404
    assert client.post(asset + "/jobs", params={"image": "nope"}).status_code == 400

    assert client.delete(asset + "/images/back").status_code == 204
    assert client.get(asset, params={"image": "back"}).status_code == 404
    assert client.delete(asset + "/images/back").status_code == 404
