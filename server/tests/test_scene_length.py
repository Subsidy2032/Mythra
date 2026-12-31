import json

import pytest
from conftest import script_dict, shot, states

from server.clients.mock_client.mock_mp4 import frame_size, mp4, panning
from server.clients.payloads import AudioOutput
from server.constants.ai_platforms import Model, ModelType
from server.production.models import Cut, Edge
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
    # The editor plays the scene at that length before the video is made.
    assert pipeline.timeline(project_id, scene).shots[3].clip_seconds == 8


def test_videos_are_made_as_long_as_planned(pipeline, project_id, scene, kit):
    for step in ("reference_image", "voice", "keyframe", "video"):
        pipeline.run(project_id, scene, step)

    assert [request.duration_seconds for request in kit.calls_of(ModelType.VIDEO)] == [8, 4, 8, 4]


def test_a_shot_is_as_long_as_its_video_until_the_video_is_made_again(pipeline, project_id, scene, kit):
    for step in ("reference_image", "voice", "keyframe", "video"):
        pipeline.run(project_id, scene, step)
    script = pipeline.script(project_id, scene)
    script.shots[1].seconds = 8
    pipeline.edit_script(project_id, scene, script)

    # Planned at 8 s now, its video of 4 s is out of date, and until it's made again the scene shows it as it is,
    # not held on its last frame for the 4 s it doesn't have.
    assert states(pipeline, project_id, scene, "video")[("video", "shot_02")] == "stale"
    assert pipeline.scene_length(project_id, scene).shots["shot_02"] == 4
    assert pipeline.timeline(project_id, scene).shots[1].clip_seconds == 4

    pipeline.run(project_id, scene, "video", shot="shot_02")
    assert pipeline.scene_length(project_id, scene).shots["shot_02"] == 8


def test_an_uploaded_video_is_as_long_as_its_file(pipeline, project_id, scene, kit):
    for step in ("reference_image", "voice", "keyframe", "video"):
        pipeline.run(project_id, scene, step)
    width, height = frame_size("16:9")

    pipeline.upload(project_id, scene, "video", mp4(width, height, (40, 90, 160), panning(width, height, 5.5)),
                    shot="shot_02")

    length = pipeline.scene_length(project_id, scene)
    assert length.shots["shot_02"] == 5.5
    assert length.seconds == 8 + 5.5 + 8 + 4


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


# Transitions, which change how long the scene runs but never its clips.


def test_transitions_and_black_change_the_scenes_length(pipeline, project_id, scene):
    # A dissolve overlaps two shots; a fade through black spends half on each, keeping the length; black adds to it.
    pipeline.set_cut(project_id, scene, "shot_02", Cut(kind="dissolve", seconds=2))
    pipeline.set_cut(project_id, scene, "shot_03", Cut(kind="fade_black", seconds=3))
    assert pipeline.scene_length(project_id, scene).seconds == 22
    pipeline.set_edges(project_id, scene, Edge(fade_seconds=1, black_seconds=1), Edge(fade_seconds=2, black_seconds=2))
    length = pipeline.scene_length(project_id, scene)

    assert length.seconds == 25
    assert length.shots == {"shot_01": 8, "shot_02": 4, "shot_03": 8, "shot_04": 4}
    assert pipeline.load_scene(project_id, scene).editing.cuts == {
        "shot_02": Cut(kind="dissolve", seconds=2), "shot_03": Cut(kind="fade_black", seconds=3),
    }


def test_a_straight_cut_removes_the_transition(pipeline, project_id, scene):
    pipeline.set_cut(project_id, scene, "shot_02", Cut(kind="dissolve", seconds=1))
    pipeline.set_cut(project_id, scene, "shot_02", Cut(kind="cut"))
    assert pipeline.load_scene(project_id, scene).editing.cuts == {}


@pytest.mark.parametrize(
    "cuts, edges, message",
    [
        ({"shot_02": Cut(kind="dissolve", seconds=2.5)}, None,
         "The dissolve into Shot 2 is 2.5s, but a transition can take at most half of a shot, and Shot 2's clip "
         "is 4s"),
        # Half of 3 s on each shot fits even the 4 s ones.
        ({"shot_04": Cut(kind="fade_black", seconds=3)}, None, None),
        ({}, (Edge(fade_seconds=3), Edge(fade_seconds=2)), None),
        ({}, (Edge(), Edge(fade_seconds=2.5)),
         "The scene's fade out is 2.5s, but a fade can take at most half of a shot, and Shot 4's clip is 4s"),
    ],
)
def test_a_transition_takes_at_most_half_of_a_shot(pipeline, project_id, scene, cuts, edges, message):
    for shot_id, cut in cuts.items():
        pipeline.set_cut(project_id, scene, shot_id, cut)
    if edges:
        pipeline.set_edges(project_id, scene, *edges)
    if message is None:
        pipeline.scene_length(project_id, scene)
        return
    with pytest.raises(StepError) as error:
        pipeline.scene_length(project_id, scene)
    assert str(error.value) == message


def test_a_transition_of_a_shot_no_longer_in_the_script_is_ignored(pipeline, project_id, scene):
    pipeline.set_cut(project_id, scene, "shot_02", Cut(kind="dissolve", seconds=2))
    script = pipeline.script(project_id, scene)
    pipeline.edit_script(project_id, scene, script.model_copy(update={"shots": [script.shots[0], *script.shots[2:]]}))
    assert pipeline.scene_length(project_id, scene).seconds == 20


def test_only_a_shot_after_another_has_a_transition(pipeline, project_id, scene):
    with pytest.raises(ValueError, match="Shot 1 is the scene's first shot"):
        pipeline.set_cut(project_id, scene, "shot_01", Cut(kind="dissolve"))
    with pytest.raises(LookupError, match="That shot isn't in scene 1's script any more"):
        pipeline.set_cut(project_id, scene, "shot_09", Cut(kind="dissolve"))
