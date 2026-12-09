"""Optional keyframes: a project that picks them lets its script leave a shot without a keyframe, whose video is made
from its description and reference images."""

import json

import pytest
from conftest import produce, script_dict, shot, states

from server.constants.ai_platforms import ModelType
from server.production.pipeline import StepFailedError

RUSH = "The camera rushes through the crowded market"
TALK = "The hero turns to the camera"


def scripted(kit, *shots):
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(shots=list(shots)))


def optional(pipeline, project_id):
    pipeline.set_workflow(project_id, "film", {"keyframes": "optional"})


def without_keyframe(visual=RUSH, **extra):
    return shot(visual, characters=["hero"], location="town", keyframe=False, **extra)


def test_without_the_option_every_shot_has_a_keyframe(pipeline, project_id, kit):
    scripted(kit, without_keyframe())
    scene = pipeline.new_scene(project_id)

    with pytest.raises(StepFailedError, match="Shot 1 has no keyframe, and this workflow's shots always start"):
        pipeline.run(project_id, scene, "script")
    [prompt] = kit.calls_of(ModelType.TEXT)
    assert '"keyframe"' not in prompt


def test_a_shot_without_a_keyframe_is_made_from_its_description_and_references(pipeline, project_id, kit):
    optional(pipeline, project_id)
    scripted(kit, without_keyframe(), shot("The square at dawn", location="town"))
    scene = pipeline.new_scene(project_id)

    produce(pipeline, project_id, scene)
    current = states(pipeline, project_id, scene)
    assert ("keyframe", "shot_01") not in current
    assert current[("keyframe", "shot_02")] == "done"
    rush = next(request for request in kit.calls_of(ModelType.VIDEO) if request.prompt.startswith(RUSH))
    assert rush.first_frame is None
    # The kit video model takes two.
    assert len(rush.reference_images) == 2
    with pytest.raises(ValueError, match="Shot 1 has no keyframe"):
        pipeline.redo(project_id, scene, "keyframe", "shot_01")
    [prompt] = kit.calls_of(ModelType.TEXT)
    assert "Set keyframe to false" in prompt


def test_its_speaker_is_marked_on_the_video(pipeline, project_id, kit):
    optional(pipeline, project_id)
    scripted(kit, without_keyframe(TALK, line="I'm home.", speaker="hero", line_kind="dialogue"))
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene)
    # Unmarked, lip sync found the speaker in the video by their reference image.
    assert states(pipeline, project_id, scene)[("lipsync", "shot_01")] == "done"
    with pytest.raises(ValueError, match="Video take 1 is in use"):
        pipeline.set_settings(project_id, scene, "lipsync", {"speaker": {"x": 0.5, "y": 0.5, "video": 2}},
                              shot="shot_01")

    pipeline.set_settings(project_id, scene, "lipsync", {"speaker": {"x": 0.5, "y": 0.5, "video": 1}}, shot="shot_01")
    assert pipeline.slot(project_id, scene, "lipsync", shot="shot_01").settings["speaker"] == {
        "x": 0.5, "y": 0.5, "video": 1,
    }
    produce(pipeline, project_id, scene)
    assert states(pipeline, project_id, scene)[("lipsync", "shot_01")] == "done"
    [lipsync] = [each for each in pipeline.dependents(project_id, scene, "video", shot="shot_01")
                 if each.step == "lipsync"]
    assert lipsync.asks == "The speaker's face has to be marked again on the new video's first frame."

    pipeline.redo(project_id, scene, "video", "shot_01")
    [lipsync] = [status for status in pipeline.status(project_id, scene) if status.step == "lipsync"]
    assert lipsync.needs == (
        "The speaker's face was marked on video take 1, and take 2 is in use; mark it again, or clear the mark to "
        "have lip sync find them"
    )


def test_making_keyframes_required_again_puts_such_a_script_out_of_date(pipeline, project_id, kit):
    optional(pipeline, project_id)
    scripted(kit, without_keyframe(), shot("The square at dawn", location="town"))
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")

    pipeline.set_workflow(project_id, "film", {"keyframes": "always"})

    [script] = [status for status in pipeline.status(project_id, scene) if status.step == "script"]
    assert (script.state, script.message) == ("stale", "Shot 1 has no keyframe, and every shot starts from one now")


def test_scripts_with_keyframes_stay_up_to_date_when_the_option_changes(pipeline, project_id, kit):
    scripted(kit, shot("The square at dawn", location="town"))
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")

    optional(pipeline, project_id)

    assert states(pipeline, project_id, scene, "script") == {("script", None): "done"}
