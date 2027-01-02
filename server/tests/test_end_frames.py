"""End frames: a shot whose script gives a last frame gets a still of it, drawn with its keyframe, and its video goes
from the keyframe to it."""

import json

import pytest
from conftest import kit_png, produce, script_dict, shot, states

from server.constants.ai_platforms import Model, ModelType
from server.production.models import LeftOutInput, TakeInput
from server.production.steps.shot_prompt import OWN_KEYFRAME

OPENING = "Noa at the door, her hand on the handle"
ENDING = "Noa at the window, looking out"
ACTION = "Noa crosses the room to the window"


def produced(pipeline, project_id, kit, *shots):
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(shots=list(shots)))
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene)
    return scene


def ending_shot(**extra):
    return shot(ACTION, characters=["hero"], location="town", first_frame=OPENING, last_frame=ENDING, **extra)


def take_bytes(pipeline, project_id, scene, step, shot_id):
    return pipeline.read_take(project_id, scene, step, shot=shot_id)


def test_a_shot_without_a_last_frame_has_no_end_frame(pipeline, project_id, kit):
    scene = produced(pipeline, project_id, kit, shot(ACTION))

    assert [status.step for status in pipeline.status(project_id, scene) if status.step == "end_frame"] == []
    [video] = kit.calls_of(ModelType.VIDEO)
    assert video.last_frame is None
    assert "ends on" not in video.prompt


def test_the_end_frame_is_drawn_with_its_keyframe_and_the_video_goes_from_one_to_the_other(pipeline, project_id, kit):
    scene = produced(pipeline, project_id, kit, ending_shot())

    keyframe, end_frame = kit.calls_of(ModelType.IMAGE)[-2:]
    assert keyframe.prompt.splitlines()[0] == OPENING
    assert end_frame.prompt.splitlines()[0] == ENDING
    # Its keyframe first, then the bible's images.
    assert end_frame.reference_images[0] == take_bytes(pipeline, project_id, scene, "keyframe", "shot_01")
    assert f"1. {OWN_KEYFRAME}" in end_frame.prompt
    [take] = pipeline.slot(project_id, scene, "end_frame", shot="shot_01").takes
    assert take.inputs[0] == TakeInput(output="keyframe/shot_01", take=1)

    [video] = kit.calls_of(ModelType.VIDEO)
    assert video.first_frame == take_bytes(pipeline, project_id, scene, "keyframe", "shot_01")
    assert video.last_frame == take_bytes(pipeline, project_id, scene, "end_frame", "shot_01")
    # No model is known to take reference images with a last frame.
    assert video.reference_images == ()
    assert f"It ends on: {ENDING}" in video.prompt.splitlines()
    [video_take] = pipeline.slot(project_id, scene, "video", shot="shot_01").takes
    assert video_take.inputs == [
        TakeInput(output="keyframe/shot_01", take=1), TakeInput(output="end_frame/shot_01", take=1),
    ]
    reason = "The model can't take reference images with a last frame"
    assert video_take.left_out == [
        LeftOutInput(output=f"reference_image/{entry}", reason=reason) for entry in ("character/hero", "location/town")
    ]


def test_a_newer_keyframe_makes_its_end_frame_stale(pipeline, project_id, kit):
    scene = produced(pipeline, project_id, kit, ending_shot())

    pipeline.upload(project_id, scene, "keyframe", kit_png("another keyframe"), shot="shot_01")

    current = states(pipeline, project_id, scene)
    assert current[("end_frame", "shot_01")] == "stale"
    assert current[("video", "shot_01")] == "stale"
    assert [(action.step, action.target.shot) for action in pipeline.dependents(
        project_id, scene, "end_frame", shot="shot_01")] == [("video", "shot_01"), ("assembly", None)]


def test_a_video_model_that_cant_end_on_a_frame_gets_the_keyframe_and_its_references(
    pipeline, project_id, kit, store
):
    store.add_model(Model("kit", "kit-video-starts", ModelType.VIDEO, max_reference_images=2,
                          supports_first_frame=True, supports_references_with_first_frame=True, clip_seconds=(4, 8),
                          aspect_ratios=("16:9", "1:1")))
    pipeline.set_model(project_id, "video", "kit", "kit-video-starts")

    scene = produced(pipeline, project_id, kit, ending_shot())

    [video] = kit.calls_of(ModelType.VIDEO)
    assert video.first_frame is not None and video.last_frame is None
    assert len(video.reference_images) == 2
    [take] = pipeline.slot(project_id, scene, "video", shot="shot_01").takes
    assert LeftOutInput(output="end_frame/shot_01", reason="The model can't end on a last frame") in take.left_out
    # The script isn't asked for end frames the video can't use.
    [prompt] = kit.calls_of(ModelType.TEXT)
    assert '"last_frame"' not in prompt


def test_the_script_is_asked_for_last_frames_where_the_video_model_takes_them(pipeline, project_id, kit):
    produced(pipeline, project_id, kit, shot(ACTION))

    [prompt] = kit.calls_of(ModelType.TEXT)
    assert '"last_frame"' in prompt
    assert "end on a still picture of its last frame" in prompt


def test_taking_the_last_frame_out_and_back_brings_the_end_frame_back(pipeline, project_id, kit):
    scene = produced(pipeline, project_id, kit, ending_shot())
    script = pipeline.script(project_id, scene)

    without = script.model_copy(deep=True)
    without.shots[0].last_frame = ""
    pipeline.edit_script(project_id, scene, without)
    assert ("end_frame", "shot_01") not in states(pipeline, project_id, scene)
    with pytest.raises(ValueError, match="has no end frame"):
        pipeline.redo(project_id, scene, "end_frame", "shot_01")

    pipeline.edit_script(project_id, scene, script)
    current = states(pipeline, project_id, scene)
    assert current[("end_frame", "shot_01")] == "done"
    assert current[("video", "shot_01")] == "done"
