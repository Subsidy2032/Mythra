import dataclasses
import json
import random
import re

import pydantic
import pytest
from conftest import (
    DEFAULT_OUTPUTS,
    images_to_make,
    kit_mp3,
    kit_png,
    make_references,
    mark_speakers,
    produce,
    script_dict,
    shot,
    states,
)

from server.clients.mock_client.mock_mp4 import mp4, mp4_shape, panning
from server.clients.payloads import AudioOutput
from server.constants.ai_platforms import Model, ModelType
from server.production import speaker_faces
from server.production.context import StepContext
from server.production.models import LeftOutInput, TakeInput
from server.production.pipeline import STEPS_BY_NAME, StepFailedError, StepNotReadyError
from server.production.steps.base_step import Plan
from server.production.steps.shot_prompt import ONE_PICTURE
from server.production.target import Action, Target

# Shot 1: no line, hero + sidekick at the town. Shot 2: hero's dialogue at the town. Shot 3: narration, nobody.
THREE_SHOTS = script_dict(
    shots=[
        shot("Two figures cross the square", characters=["hero", "sidekick"], location="town"),
        shot("The hero smiles", characters=["hero"], location="town", line="We made it.", speaker="hero",
             line_kind="dialogue"),
        shot("Dust settles", line="And so it began.", line_kind="narration"),
    ],
    new_characters=[
        {"id": "hero", "name": "Hero", "description": "A tired traveller"},
        {"id": "sidekick", "name": "Sidekick", "description": "A cheerful dog"},
    ],
    music_needed=True,
)


@pytest.fixture
def scene(pipeline, project_id, kit):
    """A scene with THREE_SHOTS as its script."""
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(THREE_SHOTS)
    number = pipeline.new_scene(project_id)
    pipeline.run(project_id, number, "script")
    return number


def run_through(pipeline, project_id, scene, *step_names):
    for step_name in step_names:
        pipeline.run(project_id, scene, step_name)


# Reference images


def test_scene_lists_reference_images_for_its_characters_and_locations(pipeline, project_id, scene):
    assert states(pipeline, project_id, scene, "reference_image") == {
        ("reference_image", "hero"): "pending",
        ("reference_image", "sidekick"): "pending",
        ("reference_image", "town"): "pending",
    }


def test_reference_image_prompts_use_the_bible(pipeline, project_id, scene, kit):
    make_references(pipeline, project_id, scene)

    prompts = [request.prompt for request in kit.calls_of(ModelType.IMAGE)]
    assert any("A tired traveller" in prompt and "Muted film look" not in prompt for prompt in prompts)
    assert any("A dusty town square" in prompt and "Muted film look" in prompt for prompt in prompts)
    assert pipeline.asset_status(project_id, "character", "hero").state == "done"


def test_reference_images_are_shared_by_every_scene(pipeline, project_id, scene, kit):
    make_references(pipeline, project_id, scene)
    second = pipeline.new_scene(project_id)
    pipeline.run(project_id, second, "script")

    assert set(states(pipeline, project_id, second, "reference_image").values()) == {"done"}


def test_editing_a_character_makes_its_reference_stale(pipeline, project_id, scene, kit):
    make_references(pipeline, project_id, scene)

    pipeline.update_character(project_id, "hero", description="A traveller with a scar")

    assert pipeline.asset_status(project_id, "character", "hero").state == "stale"
    assert pipeline.asset_status(project_id, "character", "sidekick").state == "done"


def test_asset_takes_can_be_uploaded_selected_and_accepted(pipeline, project_id, scene, kit):
    pipeline.generate_asset(project_id, "character", "hero")
    pipeline.upload_asset(project_id, "character", "hero", kit_png("my drawing"))
    assert pipeline.asset_take_path(project_id, "character", "hero").read_bytes() == kit_png("my drawing")

    pipeline.select_asset_take(project_id, "character", "hero", 1)
    assert pipeline.asset_status(project_id, "character", "hero").selected == 1

    pipeline.update_character(project_id, "hero", description="Changed")
    pipeline.accept_asset(project_id, "character", "hero")
    assert pipeline.asset_status(project_id, "character", "hero").state == "done"


def test_unknown_asset_is_rejected(pipeline, project_id):
    with pytest.raises(ValueError):
        pipeline.generate_asset(project_id, "character", "nobody")


# Aspect ratios


def reference_messages(pipeline, project_id, scene):
    return {s.target.asset_id: s.message for s in pipeline.status(project_id, scene) if s.step == "reference_image"}


def test_character_references_are_square_when_the_model_allows(pipeline, project_id, scene, kit):
    make_references(pipeline, project_id, scene)
    ratios = {request.prompt.split(":")[0]: request.aspect_ratio for request in kit.calls_of(ModelType.IMAGE)}
    assert ratios == {
        "Character reference of Hero": "1:1",
        "Character reference of Sidekick": "1:1",
        "Reference image of Town": "16:9",
    }


def test_character_references_fall_back_to_the_project_shape(pipeline, project_id, scene, kit, store):
    store.add_model(Model("kit", "kit-image-wide", ModelType.IMAGE, aspect_ratios=("16:9",)))
    pipeline.set_model(project_id, "reference_image", "kit", "kit-image-wide")
    make_references(pipeline, project_id, scene)
    assert {request.aspect_ratio for request in kit.calls_of(ModelType.IMAGE)} == {"16:9"}


def test_unsupported_aspect_ratio_is_reported_before_calling_the_provider(pipeline, project_id, scene, kit, store):
    project = store.load_project(project_id)
    project.aspect_ratio = "21:9"
    store.save_project(project)

    assert reference_messages(pipeline, project_id, scene)["town"] == (
        "kit/kit-image can't produce 21:9; it supports 16:9, 1:1"
    )
    with pytest.raises(StepFailedError, match="can't produce 21:9"):
        pipeline.generate_asset(project_id, "location", "town")
    assert kit.calls_of(ModelType.IMAGE) == []


def test_an_uploaded_image_refused_for_the_projects_shape_is_done_again_once_the_shape_fits(
    pipeline, project_id, scene, kit
):
    pipeline.upload_asset(project_id, "location", "town", kit_png("my photo"))
    pipeline.update_project(project_id, aspect_ratio="21:9")
    with pytest.raises(StepFailedError, match="can't produce 21:9"):
        pipeline.generate_asset(project_id, "location", "town")
    assert states(pipeline, project_id, scene)["reference_image", "town"] == "stale"
    assert "can't produce 21:9" in reference_messages(pipeline, project_id, scene)["town"]

    pipeline.update_project(project_id, aspect_ratio="16:9")

    assert states(pipeline, project_id, scene)["reference_image", "town"] == "done"
    assert len(pipeline.asset_slot(project_id, "location", "town").takes) == 1
    assert kit.calls_of(ModelType.IMAGE) == []


def test_model_without_aspect_ratios_explains_why_it_cant_run(pipeline, project_id, scene, kit, store):
    store.add_model(Model("kit", "kit-image-unknown", ModelType.IMAGE))
    pipeline.set_model(project_id, "reference_image", "kit", "kit-image-unknown")
    assert "has no aspect ratios set" in reference_messages(pipeline, project_id, scene)["town"]


def test_invalid_aspect_ratio_is_rejected(pipeline):
    with pytest.raises(pydantic.ValidationError):
        pipeline.create_project("Wide Movie", "A premise", aspect_ratio="wide")


# Reference images before the shots that use them


def waits_for(pipeline, project_id, scene):
    """What each output that waits for something a scene run doesn't make waits for: by (step, shot), each as
    (step, the shot or the image's entry)."""
    return {
        (status.step, status.target.shot): {(each.step, each.target.shot or each.target.asset_id)
                                            for each in status.waits_for}
        for status in pipeline.status(project_id, scene)
        if status.waits_for
    }


def test_a_scene_run_writes_the_script_and_leaves_its_shots_waiting_for_their_images(pipeline, project_id, kit):
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(THREE_SHOTS)
    scene = pipeline.new_scene(project_id)

    actions = pipeline.run_all(project_id, scene)

    assert actions[0].step == "script"
    assert not any(action.target.is_asset for action in actions)
    current = states(pipeline, project_id, scene)
    # The images of the entries the script added aren't made, so neither is anything drawn with them.
    assert {key: state for key, state in current.items() if key[0] == "reference_image"} == {
        ("reference_image", "hero"): "pending",
        ("reference_image", "sidekick"): "pending",
        ("reference_image", "town"): "pending",
    }
    assert [current[("keyframe", shot)] for shot in ("shot_01", "shot_02", "shot_03")] == ["pending", "pending", "done"]
    # What uses no image is made all the same, and so is the shot that shows no one, nowhere.
    assert [current[("voice", "shot_02")], current[("music", None)], current[("video", "shot_03")]] == ["done"] * 3
    hero, sidekick, town = (("reference_image", each) for each in ("hero", "sidekick", "town"))
    waiting = waits_for(pipeline, project_id, scene)
    assert waiting[("keyframe", "shot_01")] == {hero, sidekick, town}
    assert waiting[("keyframe", "shot_02")] == {hero, town}
    # Through what it's made from too.
    assert waiting[("lipsync", "shot_02")] == {hero, town}
    assert waiting[("assembly", None)] == {hero, sidekick, town}
    assert not any(shot == "shot_03" for _, shot in waiting)
    assert pipeline.next_actions(project_id, scene) == []

    make_references(pipeline, project_id, scene)
    pipeline.run_all(project_id, scene)

    assert set(states(pipeline, project_id, scene).values()) <= {"done", "skipped"}
    assert waits_for(pipeline, project_id, scene) == {}


def test_an_out_of_date_image_holds_back_the_shots_still_to_be_made(pipeline, project_id, scene, kit):
    make_references(pipeline, project_id, scene)
    pipeline.update_character(project_id, "hero", description="An old traveller")

    pipeline.run_all(project_id, scene)

    hero = Action("reference_image", Target.for_asset("character", "hero"))
    keyframes = {each.target.shot: each for each in pipeline.status(project_id, scene) if each.step == "keyframe"}
    assert [keyframes[shot].state for shot in ("shot_01", "shot_02", "shot_03")] == ["pending", "pending", "done"]
    assert [keyframes[shot].waits_for for shot in ("shot_01", "shot_02")] == [[hero], [hero]]
    assert images_to_make(pipeline, project_id, scene) == [hero.target]


def test_what_waits_for_the_user_holds_back_what_is_made_from_it(pipeline, project_id, scene, kit):
    video_made(pipeline, project_id, scene)
    mark(pipeline, project_id, scene, 0.25)

    # The speaker was marked on the keyframe this replaces.
    pipeline.redo(project_id, scene, "keyframe", shot="shot_02")

    waiting = waits_for(pipeline, project_id, scene)
    assert ("lipsync", "shot_02") in waiting[("assembly", None)]
    assert ("lipsync", "shot_02") not in waiting


def test_the_scene_lists_the_images_lip_sync_finds_the_speaker_by(pipeline, project_id, kit,
                                                                 one_reference_keyframes):
    # The keyframe takes only the hero's image and the video none, but lip sync looks for the dog by its own.
    pipeline.set_model(project_id, "video", "kit", "kit-video-basic")
    barks = shot("The dog barks a greeting", characters=["hero", "sidekick"], location="town", line="Woof!",
                 speaker="sidekick", line_kind="dialogue")
    script = script_dict(shots=[barks], new_characters=THREE_SHOTS["new_characters"])
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")

    assert states(pipeline, project_id, scene, "reference_image") == {
        ("reference_image", "hero"): "pending",
        ("reference_image", "sidekick"): "pending",
    }
    assert ("reference_image", "sidekick") in waits_for(pipeline, project_id, scene)[("lipsync", "shot_01")]


def test_a_script_refers_to_a_character_named_in_any_script_by_its_id(pipeline, project_id, kit):
    dana = pipeline.add_character(project_id, "דנה", "A weary keeper")
    speaks = shot("She looks up", characters=[dana.id], line="Who's there?", speaker=dana.id, line_kind="dialogue")
    script = script_dict([speaks], new_characters=[], new_locations=[])
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    scene = pipeline.new_scene(project_id)

    pipeline.run(project_id, scene, "script")

    [prompt] = kit.calls_of(ModelType.TEXT)
    assert "- character_a1c259: דנה, A weary keeper" in prompt
    assert states(pipeline, project_id, scene, "script") == {("script", None): "done"}
    # People are told her name, not the ID.
    with pytest.raises(StepNotReadyError, match="reference images for character דנה"):
        pipeline.run(project_id, scene, "keyframe")


def test_messages_name_assets_as_people_do(pipeline, project_id, store):
    pipeline.add_character(project_id, "Mara Voss", "A weary keeper")
    pipeline.add_extra_image(project_id, "character", "mara_voss", "Side view")
    ctx = StepContext(store, pipeline.load_project(project_id))

    assert ctx.describe(Target.for_asset("character", "mara_voss")) == "character Mara Voss"
    side_view = Target.for_asset("character", "mara_voss", "side_view")
    assert ctx.describe(side_view) == "character Mara Voss, image Side view"
    # Those deleted since have only their IDs left.
    assert ctx.describe(Target.for_asset("prop", "old_lamp")) == "prop old_lamp"
    back = Target.for_asset("character", "mara_voss", "back")
    assert ctx.describe(back) == "character mara_voss image back"


# Keyframes


def test_keyframes_wait_for_their_reference_images(pipeline, project_id, scene, kit):
    ready = {s.target.shot: s.ready for s in pipeline.status(project_id, scene) if s.step == "keyframe"}
    assert ready == {"shot_01": False, "shot_02": False, "shot_03": True}

    with pytest.raises(StepNotReadyError, match="reference images for character Hero"):
        pipeline.run(project_id, scene, "keyframe")

    make_references(pipeline, project_id, scene)
    assert len(pipeline.run(project_id, scene, "keyframe")) == 3


def test_keyframe_sends_the_shot_description_and_its_references(pipeline, project_id, scene, kit):
    pipeline.upload_asset(project_id, "character", "hero", kit_png("hero ref"))
    pipeline.upload_asset(project_id, "character", "sidekick", kit_png("sidekick ref"))
    pipeline.upload_asset(project_id, "location", "town", kit_png("town ref"))

    pipeline.run(project_id, scene, "keyframe", shot="shot_01")

    [request] = kit.calls_of(ModelType.IMAGE)
    assert request.reference_images == (kit_png("hero ref"), kit_png("sidekick ref"), kit_png("town ref"))
    assert "Two figures cross the square" in request.prompt
    assert "A cheerful dog" in request.prompt
    assert request.aspect_ratio == "16:9"


@pytest.fixture
def one_reference_keyframes(pipeline, project_id, store):
    """Keyframes made by an image model that takes one reference image, fewer than the kit video model's two."""
    store.add_model(Model("kit", "kit-image-one", ModelType.IMAGE, max_reference_images=1, aspect_ratios=("16:9",)))
    pipeline.set_model(project_id, "keyframe", "kit", "kit-image-one")


def test_keyframe_sends_only_as_many_references_as_its_model_takes(pipeline, project_id, scene, kit,
                                                                   one_reference_keyframes):
    pipeline.upload_asset(project_id, "character", "hero", kit_png("hero ref"))
    pipeline.upload_asset(project_id, "character", "sidekick", kit_png("sidekick ref"))

    pipeline.run(project_id, scene, "keyframe", shot="shot_01")

    [request] = kit.calls_of(ModelType.IMAGE)
    assert request.reference_images == (kit_png("hero ref"),)
    assert request.prompt.endswith(f"\nReference images, in order:\n1. Hero\n{ONE_PICTURE}")


def test_references_no_model_takes_are_not_made(pipeline, project_id, scene, one_reference_keyframes):
    pipeline.set_model(project_id, "video", "kit", "kit-video-basic")

    # Keyframes take only the hero, first in shots 1 and 2, and videos take none.
    assert states(pipeline, project_id, scene, "reference_image") == {("reference_image", "hero"): "pending"}


def test_video_waits_for_references_its_keyframe_didnt_take(pipeline, project_id, scene, one_reference_keyframes):
    pipeline.upload_asset(project_id, "character", "hero", kit_png("hero ref"))
    run_through(pipeline, project_id, scene, "voice", "keyframe")

    with pytest.raises(StepNotReadyError, match="reference images for character Sidekick"):
        pipeline.run(project_id, scene, "video", shot="shot_01")


def test_new_reference_take_makes_only_its_shots_keyframes_stale(pipeline, project_id, scene, kit):
    make_references(pipeline, project_id, scene)
    pipeline.run(project_id, scene, "keyframe")

    pipeline.upload_asset(project_id, "character", "sidekick", kit_png("a better dog"))

    assert states(pipeline, project_id, scene, "keyframe") == {
        ("keyframe", "shot_01"): "stale",
        ("keyframe", "shot_02"): "done",
        ("keyframe", "shot_03"): "done",
    }


# Video


def test_video_waits_for_voice_and_keyframe(pipeline, project_id, scene, kit):
    make_references(pipeline, project_id, scene)
    pipeline.run(project_id, scene, "keyframe")
    with pytest.raises(StepNotReadyError, match="voice"):
        pipeline.run(project_id, scene, "video")


def test_video_sends_keyframe_references_and_a_clip_long_enough_for_the_line(pipeline, project_id, scene, kit):
    kit.handlers[ModelType.SPEECH] = lambda request: AudioOutput(
        b"speech", 5.0 if request.text == "We made it." else 3.0
    )
    make_references(pipeline, project_id, scene)
    run_through(pipeline, project_id, scene, "voice", "keyframe", "video")

    requests = kit.calls_of(ModelType.VIDEO)
    assert [request.duration_seconds for request in requests] == [4, 8, 4]
    first = requests[0]
    assert first.first_frame == pipeline.take_path(project_id, scene, "keyframe", shot="shot_01").read_bytes()
    # The kit model takes at most two reference images: the shot's characters come first.
    hero = pipeline.asset_take_path(project_id, "character", "hero").read_bytes()
    sidekick = pipeline.asset_take_path(project_id, "character", "sidekick").read_bytes()
    assert first.reference_images == (hero, sidekick)


def test_line_too_long_for_any_clip_fails_with_a_hint(pipeline, project_id, scene, kit):
    kit.handlers[ModelType.SPEECH] = lambda request: AudioOutput(b"speech", 9.0)
    make_references(pipeline, project_id, scene)
    run_through(pipeline, project_id, scene, "voice", "keyframe")

    with pytest.raises(StepFailedError, match="split the shot"):
        pipeline.run(project_id, scene, "video", shot="shot_02")


def test_new_voice_take_only_restales_video_when_the_clip_length_changes(pipeline, project_id, scene, kit):
    make_references(pipeline, project_id, scene)
    run_through(pipeline, project_id, scene, "voice", "keyframe", "video")

    pipeline.upload(project_id, scene, "voice", kit_mp3("same length", 3.5), shot="shot_02", duration_seconds=3.5)
    pipeline.upload(project_id, scene, "voice", kit_mp3("longer", 6.0), shot="shot_03", duration_seconds=6.0)

    assert states(pipeline, project_id, scene, "video") == {
        ("video", "shot_01"): "done",
        ("video", "shot_02"): "done",
        ("video", "shot_03"): "stale",
    }


def test_video_model_without_first_frame_or_references_gets_neither(pipeline, project_id, scene, kit):
    pipeline.set_model(project_id, "video", "kit", "kit-video-basic")
    make_references(pipeline, project_id, scene)
    run_through(pipeline, project_id, scene, "voice", "keyframe")

    pipeline.run(project_id, scene, "video", shot="shot_01")

    [request] = kit.calls_of(ModelType.VIDEO)
    assert (request.first_frame, request.reference_images, request.duration_seconds) == (None, (), 10)
    [take] = pipeline.slot(project_id, scene, "video", shot="shot_01").takes
    assert take.inputs == []
    assert take.left_out == [
        LeftOutInput(output="keyframe/shot_01", reason="The model can't start from a first frame"),
        *[
            LeftOutInput(output=f"reference_image/{entry}", reason="The model takes no reference images")
            for entry in ("character/hero", "character/sidekick", "location/town")
        ],
    ]


def test_a_model_that_cant_take_references_with_a_first_frame_gets_the_keyframe_alone(
    pipeline, project_id, scene, kit, store
):
    store.add_model(Model("kit", "kit-video-either", ModelType.VIDEO, max_reference_images=2,
                          supports_first_frame=True, clip_seconds=(4, 8), aspect_ratios=("16:9", "1:1")))
    pipeline.set_model(project_id, "video", "kit", "kit-video-either")
    make_references(pipeline, project_id, scene)
    run_through(pipeline, project_id, scene, "voice", "keyframe")

    pipeline.run(project_id, scene, "video", shot="shot_01")

    [request] = kit.calls_of(ModelType.VIDEO)
    assert request.first_frame is not None and request.reference_images == ()
    [take] = pipeline.slot(project_id, scene, "video", shot="shot_01").takes
    assert take.inputs == [TakeInput(output="keyframe/shot_01", take=1)]
    reason = "The model can't take reference images with a first frame"
    assert take.left_out == [
        LeftOutInput(output=f"reference_image/{entry}", reason=reason)
        for entry in ("character/hero", "character/sidekick", "location/town")
    ]


def test_takes_record_what_the_model_was_given_and_left_out(pipeline, project_id, scene, kit):
    make_references(pipeline, project_id, scene)
    pipeline.upload_asset(project_id, "location", "town", kit_png("town ref"))
    run_through(pipeline, project_id, scene, "voice", "keyframe", "video")

    # Loaded again, as saved.
    [keyframe] = pipeline.slot(project_id, scene, "keyframe", shot="shot_01").takes
    assert keyframe.inputs == [
        TakeInput(output="reference_image/character/hero", take=1),
        TakeInput(output="reference_image/character/sidekick", take=1),
        TakeInput(output="reference_image/location/town", take=2),
    ]
    assert keyframe.left_out == []
    # The kit video model takes two reference images.
    [video] = pipeline.slot(project_id, scene, "video", shot="shot_01").takes
    assert video.inputs == [
        TakeInput(output="keyframe/shot_01", take=1),
        TakeInput(output="reference_image/character/hero", take=1),
        TakeInput(output="reference_image/character/sidekick", take=1),
    ]
    assert video.left_out == [
        LeftOutInput(output="reference_image/location/town", reason="The model takes only 2 reference images"),
    ]
    # What wasn't made by running the step records nothing.
    pipeline.upload(project_id, scene, "video", mp4(160, 96, (40, 90, 160), panning(160, 96, 4)), shot="shot_01")
    assert pipeline.slot(project_id, scene, "video", shot="shot_01").takes[-1].inputs is None


def test_video_model_without_clip_lengths_explains_why_it_cant_run(pipeline, project_id, scene, kit):
    pipeline.set_model(project_id, "video", "kit", "kit-video-unknown")
    make_references(pipeline, project_id, scene)
    run_through(pipeline, project_id, scene, "voice", "keyframe")

    [status] = [s for s in pipeline.status(project_id, scene) if s.step == "video" and s.target.shot == "shot_01"]
    assert status.state == "pending"
    assert "clip_seconds" in status.message


def test_changing_the_video_model_makes_videos_stale(pipeline, project_id, scene, kit):
    make_references(pipeline, project_id, scene)
    run_through(pipeline, project_id, scene, "voice", "keyframe", "video")

    pipeline.set_model(project_id, "video", "kit", "kit-video-basic")

    assert set(states(pipeline, project_id, scene, "video").values()) == {"stale"}


# Lip sync


def test_lipsync_only_for_dialogue_and_uses_the_selected_takes(pipeline, project_id, scene, kit):
    make_references(pipeline, project_id, scene)
    run_through(pipeline, project_id, scene, "voice", "keyframe", "video")
    mark_speakers(pipeline, project_id, scene)
    pipeline.run(project_id, scene, "lipsync")

    assert states(pipeline, project_id, scene, "lipsync") == {
        ("lipsync", "shot_01"): "skipped",
        ("lipsync", "shot_02"): "done",
        ("lipsync", "shot_03"): "skipped",
    }
    [request] = kit.calls_of(ModelType.LIPSYNC)
    assert request.video == pipeline.take_path(project_id, scene, "video", shot="shot_02").read_bytes()
    assert request.audio == pipeline.take_path(project_id, scene, "voice", shot="shot_02").read_bytes()


def test_selecting_another_video_take_makes_lipsync_stale(pipeline, project_id, scene, kit):
    kit.handlers[ModelType.VIDEO] = lambda request: f"video {len(kit.calls_of(ModelType.VIDEO))}".encode()
    make_references(pipeline, project_id, scene)
    run_through(pipeline, project_id, scene, "voice", "keyframe", "video")
    pipeline.redo(project_id, scene, "video", shot="shot_02")
    mark_speakers(pipeline, project_id, scene)
    pipeline.run(project_id, scene, "lipsync")

    pipeline.select_take(project_id, scene, "video", 1, shot="shot_02")

    assert states(pipeline, project_id, scene, "lipsync")[("lipsync", "shot_02")] == "stale"


def lipsync_status(pipeline, project_id, scene, shot="shot_02"):
    return next(s for s in pipeline.status(project_id, scene) if s.step == "lipsync" and s.target.shot == shot)


def video_made(pipeline, project_id, scene):
    """The scene with every shot's voice, keyframe (take 1) and video made, which lip sync is made from."""
    make_references(pipeline, project_id, scene)
    run_through(pipeline, project_id, scene, "voice", "keyframe", "video")


def reference(pipeline, project_id, character):
    """A character's reference image in use, as lip sync is given it to find them by."""
    return pipeline.asset_take_path(project_id, "character", character).read_bytes()


def mark(pipeline, project_id, scene, x, keyframe=1, shot="shot_02", step="lipsync", needed=True):
    """Mark the speaker's face in the shot at x (and y 0.4) on keyframe take keyframe, with lip sync on or off."""
    speaker = {"x": x, "y": 0.4, "keyframe": keyframe}
    pipeline.set_settings(project_id, scene, step, {"speaker": speaker, "needed": needed}, shot=shot)


def test_lipsync_finds_an_unmarked_speaker_by_their_reference_image(pipeline, project_id, scene, kit, found_speakers):
    video_made(pipeline, project_id, scene)

    status = lipsync_status(pipeline, project_id, scene)
    assert (status.state, status.ready, status.needs) == ("pending", True, None)
    pipeline.run(project_id, scene, "lipsync", shot="shot_02")

    # It looks for the speaker (the hero, the shot's one character) in the shot's video, by their reference image.
    [call] = found_speakers.calls
    video = pipeline.read_take(project_id, scene, "video", shot="shot_02")
    hero = reference(pipeline, project_id, "hero")
    assert (call.media, call.speaker, call.others, call.mark, call.video) == (video, [hero], [], None, True)
    [request] = kit.calls_of(ModelType.LIPSYNC)
    shape = mp4_shape(video)
    assert shape is not None
    seconds, width, height = shape
    middle = (width // 4, height // 4, width * 3 // 4, height * 3 // 4)
    assert request.speaker_boxes == (middle,) * round(seconds * 24)
    assert request.speaker is None
    # Shots without dialogue have no lip sync.
    assert lipsync_status(pipeline, project_id, scene, "shot_01").state == "skipped"


def test_the_other_characters_in_the_shot_are_told_apart_from_the_speaker(pipeline, project_id, kit, found_speakers):
    pipeline.add_character(project_id, "Mara", "A ferry captain", character_id="mara")
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(shots=[
        shot("Mara and the hero talk", characters=["mara", "hero"], location="town", line="You came back.",
             speaker="mara", line_kind="dialogue"),
    ]))
    scene = pipeline.new_scene(project_id)

    produce(pipeline, project_id, scene)
    [call] = found_speakers.calls
    mara, hero = (reference(pipeline, project_id, each) for each in ("mara", "hero"))
    assert (call.speaker, call.others) == ([mara], [[hero]])


def test_a_take_made_before_unmarked_speakers_were_looked_for_stays_in_use(pipeline, project_id, scene, kit):
    video_made(pipeline, project_id, scene)
    pipeline.run(project_id, scene, "lipsync", shot="shot_02")
    ctx = pipeline._context(project_id, scene)
    step, target = STEPS_BY_NAME["lipsync"], Target.for_shot(scene, "shot_02")
    plan = ctx.plan(step, target)

    # As it was made then: from the video and the line alone, the line starting with the shot left out.
    then = Plan(files={name: plan.files[name] for name in ("video", "audio")})
    ctx.slot("lipsync", target).takes[-1].input_hash = ctx.plan_hash(then)
    ctx.save()

    assert lipsync_status(pipeline, project_id, scene).state == "done"
    # What it was made from changing still puts it out of date.
    pipeline.upload(project_id, scene, "voice", kit_mp3("another reading", 2.0), shot="shot_02")
    assert lipsync_status(pipeline, project_id, scene).state == "stale"


def test_a_marked_speaker_is_followed_through_the_video(pipeline, project_id, scene, kit, found_speakers):
    video_made(pipeline, project_id, scene)

    mark(pipeline, project_id, scene, 0.25)

    status = lipsync_status(pipeline, project_id, scene)
    assert (status.ready, status.needs) == (True, None)
    assert pipeline.slot(project_id, scene, "lipsync", shot="shot_02").settings == {
        "speaker": {"x": 0.25, "y": 0.4, "keyframe": 1},
        "needed": True,
    }
    pipeline.run(project_id, scene, "lipsync", shot="shot_02")
    # The face under the mark is the speaker's: no reference images are needed to find them.
    [call] = found_speakers.calls
    assert (call.speaker, call.others, call.mark) == ([], [], (0.25, 0.4))
    [request] = kit.calls_of(ModelType.LIPSYNC)
    assert request.speaker_boxes is not None and request.speaker is None


def test_a_mark_on_a_face_that_isnt_found_is_sent_as_the_point_it_is(pipeline, project_id, scene, kit, found_speakers):
    video_made(pipeline, project_id, scene)
    mark(pipeline, project_id, scene, 0.25)
    found_speakers.finding = lambda call: None

    pipeline.run(project_id, scene, "lipsync", shot="shot_02")

    [request] = kit.calls_of(ModelType.LIPSYNC)
    assert (request.speaker, request.speaker_boxes) == ((0.25, 0.4), None)


def test_a_speaker_who_isnt_found_fails_saying_what_to_do(pipeline, project_id, scene, kit, found_speakers):
    video_made(pipeline, project_id, scene)
    found_speakers.finding = lambda call: speaker_faces.Found([None] * 96, 64, 36)

    with pytest.raises(StepFailedError, match=re.escape(
        "Hero's face wasn't found in the video. Mark it on the keyframe, or turn lip sync off for this shot if their "
        "mouth isn't seen"
    )):
        pipeline.run(project_id, scene, "lipsync", shot="shot_02")
    assert kit.calls_of(ModelType.LIPSYNC) == []


def test_a_speaker_whose_reference_image_shows_no_face_is_asked_to_be_marked(pipeline, project_id, scene, kit,
                                                                             found_speakers):
    video_made(pipeline, project_id, scene)

    def no_face(call):
        raise speaker_faces.NoReferenceFace("none")

    found_speakers.finding = no_face

    with pytest.raises(StepFailedError, match=re.escape(
        "No face was found in Hero's reference image to look for in the video. Mark their face on the keyframe"
    )):
        pipeline.run(project_id, scene, "lipsync", shot="shot_02")


def test_frames_where_the_face_is_too_small_for_the_model_are_left_alone(pipeline, project_id, scene, kit,
                                                                        found_speakers, monkeypatch):
    video_made(pipeline, project_id, scene)
    model_of = StepContext.model
    monkeypatch.setattr(StepContext, "model", lambda ctx, step: dataclasses.replace(
        model_of(ctx, step), min_face_pixels=40 if step.NAME == "lipsync" else 0))
    # A wide shot where the face is 30 pixels, then a close-up where it's 60.
    small, large = (100, 50, 130, 80), (50, 20, 110, 80)
    found_speakers.finding = lambda call: speaker_faces.Found([small, None, large], 1280, 720)

    pipeline.run(project_id, scene, "lipsync", shot="shot_02")

    [request] = kit.calls_of(ModelType.LIPSYNC)
    assert request.speaker_boxes == (None, None, large)
    # Too small everywhere, it says so.
    found_speakers.finding = lambda call: speaker_faces.Found([small, small], 1280, 720)
    with pytest.raises(StepFailedError, match=re.escape(
        "Hero's face is too small in the video for the lip sync model to follow (it needs a face at least 40 pixels "
        "wide and tall)"
    )):
        pipeline.redo(project_id, scene, "lipsync", shot="shot_02")


def test_moving_the_speaker_makes_lipsync_stale(pipeline, project_id, scene, kit):
    video_made(pipeline, project_id, scene)
    mark(pipeline, project_id, scene, 0.25)
    pipeline.run(project_id, scene, "lipsync", shot="shot_02")

    # Marking the same place again changes nothing.
    mark(pipeline, project_id, scene, 0.25)
    assert lipsync_status(pipeline, project_id, scene).state == "done"
    mark(pipeline, project_id, scene, 0.7)
    assert lipsync_status(pipeline, project_id, scene).state == "stale"


def test_another_keyframe_take_needs_the_speaker_marked_again(pipeline, project_id, scene, kit):
    video_made(pipeline, project_id, scene)
    mark(pipeline, project_id, scene, 0.25)

    pipeline.redo(project_id, scene, "keyframe", shot="shot_02")

    assert lipsync_status(pipeline, project_id, scene).needs == (
        "The speaker's face was marked on keyframe take 1, and take 2 is in use; mark it again, or clear the mark to "
        "have lip sync find them"
    )
    # Moved, the mark has to be on the keyframe in use; left as it was, it can be sent back (with other settings).
    with pytest.raises(ValueError, match="Keyframe take 2 is in use; mark the speaker on that one"):
        mark(pipeline, project_id, scene, 0.3)
    mark(pipeline, project_id, scene, 0.3, keyframe=2)
    assert lipsync_status(pipeline, project_id, scene).needs is None


def test_clearing_the_mark_has_lip_sync_find_the_speaker(pipeline, project_id, scene, kit, found_speakers):
    video_made(pipeline, project_id, scene)
    mark(pipeline, project_id, scene, 0.25)
    pipeline.redo(project_id, scene, "keyframe", shot="shot_02")

    pipeline.set_settings(project_id, scene, "lipsync", {"speaker": None}, shot="shot_02")

    assert lipsync_status(pipeline, project_id, scene).needs is None
    run_through(pipeline, project_id, scene, "video", "lipsync")
    hero = reference(pipeline, project_id, "hero")
    assert (found_speakers.calls[-1].speaker, found_speakers.calls[-1].mark) == ([hero], None)


def test_lipsync_turned_off_for_a_shot_is_not_needed_at_once_and_keeps_its_takes(pipeline, project_id, scene, kit):
    video_made(pipeline, project_id, scene)
    mark(pipeline, project_id, scene, 0.25)
    pipeline.run(project_id, scene, "lipsync", shot="shot_02")

    mark(pipeline, project_id, scene, 0.25, needed=False)

    status = lipsync_status(pipeline, project_id, scene)
    assert (status.state, status.message, status.needs) == ("skipped", "Turned off for this shot", None)
    assert status.settings == {"speaker": {"x": 0.25, "y": 0.4, "keyframe": 1}, "needed": False}
    slot = pipeline.slot(project_id, scene, "lipsync", shot="shot_02")
    assert (slot.selected, len(slot.takes)) == (None, 1)
    # Running it again only says so again.
    pipeline.redo(project_id, scene, "lipsync", shot="shot_02")
    assert len(kit.calls_of(ModelType.LIPSYNC)) == 1
    assert lipsync_status(pipeline, project_id, scene).state == "skipped"


def test_lipsync_turned_back_on_uses_its_take_again(pipeline, project_id, scene, kit):
    video_made(pipeline, project_id, scene)
    mark(pipeline, project_id, scene, 0.25)
    pipeline.run(project_id, scene, "lipsync", shot="shot_02")
    mark(pipeline, project_id, scene, 0.25, needed=False)

    mark(pipeline, project_id, scene, 0.25)

    assert lipsync_status(pipeline, project_id, scene).state == "done"
    assert pipeline.slot(project_id, scene, "lipsync", shot="shot_02").selected == 1
    # Turned back on with the speaker moved, there's no take of it yet.
    mark(pipeline, project_id, scene, 0.25, needed=False)
    mark(pipeline, project_id, scene, 0.6)
    assert lipsync_status(pipeline, project_id, scene).state == "pending"


def test_lipsync_can_be_turned_off_before_it_runs(pipeline, project_id, scene, kit):
    video_made(pipeline, project_id, scene)

    pipeline.set_settings(project_id, scene, "lipsync", {"needed": False}, shot="shot_02")

    status = lipsync_status(pipeline, project_id, scene)
    assert (status.state, status.ready, status.needs) == ("skipped", True, None)
    produce(pipeline, project_id, scene)
    assert kit.calls_of(ModelType.LIPSYNC) == []
    assert states(pipeline, project_id, scene, "assembly") == {("assembly", None): "done"}
    # On again, it's made, finding the speaker by their reference image.
    pipeline.set_settings(project_id, scene, "lipsync", {"needed": True}, shot="shot_02")
    status = lipsync_status(pipeline, project_id, scene)
    assert (status.state, status.ready, status.needs) == ("pending", True, None)


def test_a_marked_speaker_stays_when_another_keyframe_take_is_chosen(pipeline, project_id, scene, kit):
    video_made(pipeline, project_id, scene)
    mark(pipeline, project_id, scene, 0.25)
    pipeline.redo(project_id, scene, "keyframe", shot="shot_02")

    # The mark made on take 1 can still be sent back with lip sync turned off.
    mark(pipeline, project_id, scene, 0.25, needed=False)

    assert lipsync_status(pipeline, project_id, scene).state == "skipped"


def test_a_speaker_is_only_marked_where_lipsync_needs_one(pipeline, project_id, scene, kit):
    with pytest.raises(StepNotReadyError, match="scene 1, Shot 2 has no keyframe to mark the speaker on yet"):
        mark(pipeline, project_id, scene, 0.5)
    video_made(pipeline, project_id, scene)
    with pytest.raises(ValueError, match="lipsync for scene 1, Shot 3 isn't needed: Only dialogue shots need lip sync"):
        mark(pipeline, project_id, scene, 0.5, shot="shot_03")
    with pytest.raises(ValueError, match="Shot 3 isn't needed: Only dialogue shots need lip sync"):
        pipeline.set_settings(project_id, scene, "lipsync", {"needed": False}, shot="shot_03")
    with pytest.raises(ValueError, match="video takes no settings"):
        mark(pipeline, project_id, scene, 0.5, step="video")
    # Settings are read with the step's model, which knows only its own and checks their values.
    with pytest.raises(pydantic.ValidationError):
        mark(pipeline, project_id, scene, 1.2)
    with pytest.raises(pydantic.ValidationError):
        pipeline.set_settings(project_id, scene, "lipsync", {"mouth": "open"}, shot="shot_02")
    assert pipeline.slot(project_id, scene, "lipsync", shot="shot_02").settings == {}


# Music


def test_music_lasts_as_long_as_the_scene_clips(pipeline, project_id, scene, kit):
    pipeline.run(project_id, scene, "voice")
    pipeline.run(project_id, scene, "music")

    [request] = kit.calls_of(ModelType.MUSIC)
    assert request.duration_seconds == 12
    assert request.prompt.startswith("Soft strings")


def test_music_waits_for_every_voice(pipeline, project_id, scene, kit):
    pipeline.run(project_id, scene, "voice", shot="shot_02")
    with pytest.raises(StepNotReadyError):
        pipeline.run(project_id, scene, "music")


def test_music_is_skipped_when_the_script_says_so(pipeline, project_id, kit):
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene)
    assert states(pipeline, project_id, scene, "music") == {("music", None): "skipped"}
    assert kit.calls_of(ModelType.MUSIC) == []


# Whole scene


def test_a_scene_produced_has_every_output(pipeline, project_id, scene, kit):
    produce(pipeline, project_id, scene)

    assert pipeline.next_actions(project_id, scene) == []
    assert set(states(pipeline, project_id, scene).values()) <= {"done", "skipped"}
    for status in pipeline.status(project_id, scene):
        if status.state == "done" and not status.target.is_asset:
            assert pipeline.read_take(project_id, scene, status.step, shot=status.target.shot)


@pytest.mark.parametrize("pick", range(3))
def test_whole_scenes_run_on_the_mock_platform(pipeline, monkeypatch, pick):
    # Each run picks the same index from every mock's outputs, so all three mock scripts are covered.
    monkeypatch.setattr(random, "choice", lambda options: options[pick % len(options)])
    project = pipeline.create_project("Mock Movie", "Anything can happen.")

    for _ in range(2):
        scene = pipeline.new_scene(project.id)
        produce(pipeline, project.id, scene, marked=True)
        assert pipeline.next_actions(project.id, scene) == []
        assert set(states(pipeline, project.id, scene).values()) <= {"done", "skipped"}
        # Videos are real MP4s of the project's shape, and a lip-synced clip is as long as its video.
        for status in pipeline.status(project.id, scene):
            if status.step == "lipsync" and status.state == "done":
                shot = status.target.shot
                video = mp4_shape(pipeline.read_take(project.id, scene, "video", shot=shot))
                assert video and video[1:] == (160, 90)
                assert mp4_shape(pipeline.read_take(project.id, scene, "lipsync", shot=shot)) == video
        # The assembled scene is as long as its shots' clips, in the project's shape.
        seconds = pipeline.scene_length(project.id, scene).seconds
        assert mp4_shape(pipeline.read_take(project.id, scene, "assembly")) == (seconds, 160, 90)


def test_default_outputs_cover_every_model_type():
    assert set(DEFAULT_OUTPUTS) == set(ModelType)
