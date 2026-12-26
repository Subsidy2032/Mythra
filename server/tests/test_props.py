import json

import pytest
from conftest import images_to_make, kit_png, make_references, produce, script_dict, shot, states

from server.constants.ai_platforms import ModelType
from server.production.models import Prop
from server.production.pipeline import StepFailedError, StepNotReadyError
from server.production.steps.reference_image_step import DESCRIPTION_FIRST_STYLED
from server.production.steps.shot_prompt import ONE_PICTURE
from server.production.suggestions import SuggestionRequest, text_prompt
from server.production.target import Action, Target

# Shot 1 shows the product (must match), a bottle the script made up, the hero and the town; shot 2 only the hero.
SCRIPT = {
    **script_dict(shots=[
        shot("The hero opens a can of Fizz", characters=["hero"], location="town", props=["bottle", "fizz"]),
        shot("The hero smiles", characters=["hero"], location="town"),
    ]),
    # Made up by the script, so it never has to match, even if the script says so.
    "new_props": [{"id": "bottle", "name": "Bottle", "description": "A green glass bottle", "must_match": True}],
}


@pytest.fixture
def fizz(pipeline, project_id):
    return pipeline.add_prop(project_id, "Fizz", "A red soda can with a white wave logo", must_match=True)


@pytest.fixture
def scene(pipeline, project_id, kit, fizz):
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(SCRIPT)
    number = pipeline.new_scene(project_id)
    pipeline.run(project_id, number, "script")
    return number


def upload_references(pipeline, project_id):
    for kind, asset_id in [("prop", "fizz"), ("prop", "bottle"), ("character", "hero"), ("location", "town")]:
        pipeline.upload_asset(project_id, kind, asset_id, kit_png(f"{asset_id} ref"))


# The bible


def test_props_are_saved_with_the_project(pipeline, project_id, fizz):
    assert fizz == Prop(id="fizz", name="Fizz", description="A red soda can with a white wave logo", must_match=True)
    pipeline.add_prop(project_id, "Old Lamp", "Brass, dented")

    pipeline.update_prop(project_id, "fizz", description="A red can", must_match=False)

    props = pipeline.load_project(project_id).props
    assert [(p.id, p.description, p.must_match) for p in props] == [("fizz", "A red can", False),
                                                                    ("old_lamp", "Brass, dented", False)]
    with pytest.raises(ValueError, match="already exists"):
        pipeline.add_prop(project_id, "fizz", "Again")
    with pytest.raises(LookupError, match="No prop 'nope'"):
        pipeline.update_prop(project_id, "nope", name="X")


# The script


def test_script_knows_the_props_and_which_must_match(pipeline, project_id, scene, kit):
    [prompt] = kit.calls_of(ModelType.TEXT)
    assert "- fizz: Fizz, A red soda can with a white wave logo (must match exactly)" in prompt
    assert "never redesign, relabel or invent variants" in prompt


def test_props_the_script_adds_never_have_to_match(pipeline, project_id, scene):
    bottle = pipeline.load_project(project_id).prop("bottle")
    assert (bottle.name, bottle.must_match) == ("Bottle", False)
    assert pipeline.script(project_id, scene).shots[0].props == ["bottle", "fizz"]


def test_script_with_an_unknown_prop_fails(pipeline, project_id, kit):
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(shots=[shot("A shot", props=["ghost"])]))
    number = pipeline.new_scene(project_id)
    with pytest.raises(StepFailedError, match="unknown props: ghost"):
        pipeline.run(project_id, number, "script")


# Reference images


def test_must_match_reference_is_never_generated(pipeline, project_id, scene, kit):
    with pytest.raises(StepNotReadyError, match="Upload a reference image of Fizz"):
        pipeline.run(project_id, scene, "reference_image")
    assert all("Fizz" not in request.prompt for request in kit.calls_of(ModelType.IMAGE))
    # It waits for the upload, rather than failing.
    status = pipeline.asset_status(project_id, "prop", "fizz")
    assert (status.state, status.ready) == ("pending", False)
    assert "it must match the real object exactly" in status.needs


def test_shots_wait_for_a_must_match_props_upload(pipeline, project_id, scene, kit):
    fizz = Action("reference_image", Target.for_asset("prop", "fizz"))
    # The run makes what it can, without failing on the image it can't make.
    pipeline.run_all(project_id, scene)
    make_references(pipeline, project_id, scene)
    pipeline.run_all(project_id, scene)

    keyframes = {each.target.shot: each for each in pipeline.status(project_id, scene) if each.step == "keyframe"}
    assert [keyframes["shot_01"].state, keyframes["shot_01"].waits_for] == ["pending", [fizz]]
    assert keyframes["shot_02"].state == "done"
    # The images to make leave it out: it's uploaded.
    assert images_to_make(pipeline, project_id, scene) == []
    assert all("Fizz" not in request.prompt for request in kit.calls_of(ModelType.IMAGE))

    pipeline.upload_asset(project_id, "prop", "fizz", kit_png("photo of the can"))
    produce(pipeline, project_id, scene)

    assert set(states(pipeline, project_id, scene).values()) <= {"done", "skipped"}


def test_asking_to_generate_a_must_match_reference_leaves_the_uploaded_one_alone(pipeline, project_id, scene, kit,
                                                                                 queue):
    pipeline.upload_asset(project_id, "prop", "fizz", kit_png("photo of the can"))

    with pytest.raises(ValueError, match="Upload a reference image of Fizz"):
        pipeline.generate_asset(project_id, "prop", "fizz")
    with pytest.raises(ValueError, match="Upload a reference image of Fizz"):
        queue.enqueue_asset(project_id, "prop", "fizz")

    assert kit.calls_of(ModelType.IMAGE) == []
    assert pipeline.asset_status(project_id, "prop", "fizz").state == "done"


def test_uploaded_must_match_reference_survives_description_and_style_changes(pipeline, project_id, scene):
    pipeline.upload_asset(project_id, "prop", "fizz", kit_png("photo of the can"))
    assert pipeline.asset_status(project_id, "prop", "fizz").state == "done"

    pipeline.update_prop(project_id, "fizz", description="A taller red can")
    pipeline.update_project(project_id, style="Pastel cartoon")

    assert pipeline.asset_status(project_id, "prop", "fizz").state == "done"


def test_other_props_are_generated(pipeline, project_id, scene, kit):
    pipeline.generate_asset(project_id, "prop", "bottle")

    [request] = kit.calls_of(ModelType.IMAGE)
    assert request.prompt == (
        "Reference image of Bottle: A green glass bottle. The object alone on a plain background."
        f" Style: Muted film look{DESCRIPTION_FIRST_STYLED}\n{ONE_PICTURE}"
    )
    assert request.aspect_ratio == "1:1"


def test_reference_step_lists_the_scenes_props(pipeline, project_id, scene):
    targets = {s.target.asset_id for s in pipeline.status(project_id, scene) if s.step == "reference_image"}
    assert targets == {"fizz", "bottle", "hero", "town"}


# Keyframes and video


def test_keyframe_gets_must_match_props_first_and_other_props_last(pipeline, project_id, scene, kit):
    upload_references(pipeline, project_id)

    pipeline.run(project_id, scene, "keyframe", shot="shot_01")

    [request] = kit.calls_of(ModelType.IMAGE)
    assert request.reference_images == tuple(
        kit_png(f"{asset_id} ref") for asset_id in ("fizz", "hero", "town", "bottle")
    )
    assert ("Fizz (must look exactly as in its reference image: same shape, colours, label and logo): "
            "A red soda can with a white wave logo") in request.prompt
    assert "Bottle: A green glass bottle" in request.prompt


def test_video_keeps_the_product_when_the_model_takes_fewer_references(pipeline, project_id, scene, kit):
    upload_references(pipeline, project_id)
    for step in ("voice", "keyframe"):
        pipeline.run(project_id, scene, step)

    pipeline.run(project_id, scene, "video", shot="shot_01")

    # The kit video model takes two reference images.
    [request] = kit.calls_of(ModelType.VIDEO)
    assert request.reference_images == (kit_png("fizz ref"), kit_png("hero ref"))


def test_new_product_photo_makes_only_its_shots_stale(pipeline, project_id, scene):
    upload_references(pipeline, project_id)
    pipeline.run(project_id, scene, "keyframe")

    pipeline.upload_asset(project_id, "prop", "fizz", kit_png("a better photo"))

    keyframes = {s.target.shot: s.state for s in pipeline.status(project_id, scene) if s.step == "keyframe"}
    assert keyframes == {"shot_01": "stale", "shot_02": "done"}


# Suggestions


def test_suggestions_know_the_props(pipeline):
    fizz = {"name": "Fizz", "description": "A red can", "must_match": True}
    draft = {"props": [fizz, {"name": "", "description": ""}]}
    request = SuggestionRequest.model_validate(
        {"field": "description", "draft": draft, "entry": {"kind": "prop", "index": 1}}
    )

    prompt = text_prompt(request)

    assert "1. Fizz: A red can (a real object that must match exactly)\n" in prompt
    assert "a description of the marked prop" in prompt


def test_no_image_is_suggested_for_a_must_match_prop(pipeline, kit):
    draft = {"props": [{"name": "Fizz", "description": "A red can", "must_match": True}]}
    entry = {"kind": "prop", "index": 0}
    request = SuggestionRequest.model_validate({"field": "image", "draft": draft, "entry": entry})

    with pytest.raises(ValueError, match="Upload a reference image of Fizz"):
        pipeline.suggest(request)


# API


def test_api_props(client, project_id):
    created = client.post(f"/projects/{project_id}/props", json={"name": "Fizz", "description": "A red can",
                                                                 "must_match": True})
    assert created.status_code == 201
    assert created.json() == {"id": "fizz", "name": "Fizz", "description": "A red can", "must_match": True,
                              "extra_images": [], "seed": None}
    lamp = client.post(f"/projects/{project_id}/props", json={"name": "Lamp", "description": "Brass"})
    assert lamp.json()["must_match"] is False

    updated = client.patch(f"/projects/{project_id}/props/fizz", json={"must_match": False})
    assert updated.json()["must_match"] is False
    assert [p["id"] for p in client.get(f"/projects/{project_id}").json()["props"]] == ["fizz", "lamp"]

    upload = client.post(f"/projects/{project_id}/assets/prop/fizz/takes",
                         files={"file": ("fizz.png", kit_png("photo"))})
    assert upload.status_code == 201
    assert client.get(f"/projects/{project_id}/assets/prop/fizz/file").content == kit_png("photo")
    assert client.post(f"/projects/{project_id}/assets/prop/nope/jobs").status_code == 400
