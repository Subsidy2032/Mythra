import json

import pytest
from conftest import script_dict, shot, states

from server.clients.payloads import AudioOutput
from server.constants.ai_platforms import Model, ModelType
from server.production.steps.base_step import StepError

# The kit video model makes clips of 4 or 8 seconds.
PLANNED = script_dict(shots=[
    shot("A long establishing shot", seconds=6),
    shot("A quick cut"),
    shot("A shot planned too long for any clip", seconds=20),
    shot("The hero speaks", characters=["hero"], line="I'm home.", speaker="hero", line_kind="dialogue", seconds=3),
])


@pytest.fixture
def scene(pipeline, project_id, kit):
    """A scene with PLANNED as its script."""
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(PLANNED)
    number = pipeline.new_scene(project_id, target_seconds=20)
    pipeline.run(project_id, number, "script")
    return number


def test_planned_seconds_choose_each_shots_clip(pipeline, project_id, scene):
    length = pipeline.scene_length(project_id, scene)

    # 6 s rounds up to 8; no plan and no line gets the shortest clip; 20 s is capped at the longest.
    assert length.shots == {"shot_01": 8, "shot_02": 4, "shot_03": 8, "shot_04": 4}
    assert (length.seconds, length.target_seconds) == (24, 20)


def test_a_longer_voice_line_wins_over_the_planned_seconds(pipeline, project_id, scene, kit):
    kit.handlers[ModelType.SPEECH] = lambda request: AudioOutput(b"speech", 5.0)
    pipeline.run(project_id, scene, "voice")

    assert pipeline.scene_length(project_id, scene).shots["shot_04"] == 8


def test_videos_are_made_as_long_as_planned(pipeline, project_id, scene, kit):
    for step in ("reference_image", "voice", "keyframe", "video"):
        pipeline.run(project_id, scene, step)

    assert [request.duration_seconds for request in kit.calls_of(ModelType.VIDEO)] == [8, 4, 8, 4]


def test_the_script_prompt_asks_for_the_target_and_the_video_models_clip_lengths(pipeline, project_id, scene, kit):
    prompt = kit.calls_of(ModelType.TEXT)[0]

    assert "This scene should run about 20 seconds" in prompt
    assert "The video model makes clips of 4 or 8 seconds, so give each shot one of those." in prompt
    assert '"seconds": 4' in prompt


def test_without_a_target_the_story_decides(pipeline, project_id, kit):
    number = pipeline.new_scene(project_id)
    pipeline.run(project_id, number, "script")

    prompt = kit.calls_of(ModelType.TEXT)[0]
    assert "Make the scene as long as the story needs." in prompt
    assert "about 20 seconds" not in prompt


def test_a_range_of_clip_lengths_is_described_as_a_range(pipeline, project_id, kit, store):
    store.add_model(Model("kit", "kit-video-range", ModelType.VIDEO, clip_seconds=(3, 4, 5, 6),
                          aspect_ratios=("16:9",)))
    pipeline.set_model(project_id, "video", "kit", "kit-video-range")
    number = pipeline.new_scene(project_id)
    pipeline.run(project_id, number, "script")

    assert "The video model makes clips of 3 to 6 seconds." in kit.calls_of(ModelType.TEXT)[0]


def test_changing_the_target_makes_the_script_outdated(pipeline, project_id, scene):
    assert states(pipeline, project_id, scene, "script") == {("script", None): "done"}

    pipeline.set_target_seconds(project_id, scene, 30)

    assert pipeline.load_scene(project_id, scene).target_seconds == 30
    assert states(pipeline, project_id, scene, "script") == {("script", None): "stale"}


def test_a_scene_without_a_script_has_no_length_yet(pipeline, project_id):
    number = pipeline.new_scene(project_id)
    with pytest.raises(StepError, match="no script yet"):
        pipeline.scene_length(project_id, number)
