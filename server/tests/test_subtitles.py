import json
import logging

import pytest
from conftest import script_dict, shot, states

from server.constants.ai_platforms import ModelType
from server.logs import ROOT_LOGGER
from server.production.pipeline import StepFailedError, StepNotReadyError
from server.production.steps.subtitles_step import _timestamp


def effect(description, start, duration):
    return {"description": description, "start_seconds": start, "duration_seconds": duration}


# Kit voices last 3 s, so each shot's clip is 4 s: shot_01 runs 0-4 s and shot_02 4-8 s.
CAPTIONED = script_dict(
    shots=[
        shot("Rain hits the square", location="town", line="Nobody expected him back.",
             sounds=[effect("Thunder", 0.5, 2.0)]),
        shot("The hero looks up", characters=["hero"], location="town", line="I'm home.", speaker="hero",
             line_kind="dialogue", sounds=[effect("Footsteps on stone", 1.0, 1.5)]),
    ],
    ambience="Heavy rain",
    music_needed=True,
)

EXPECTED = """WEBVTT

ambience
00:00:00.000 --> 00:00:03.000
[Heavy rain]

music
00:00:00.000 --> 00:00:03.000
♪ Soft strings ♪

shot_01
00:00:00.000 --> 00:00:03.000
<i>Nobody expected him back.</i>

sfx_01
00:00:00.500 --> 00:00:02.500
[Thunder]

shot_02
00:00:04.000 --> 00:00:07.000
HERO: I'm home.

sfx_02
00:00:05.000 --> 00:00:06.500
[Footsteps on stone]
"""


def scene_with(pipeline, project_id, kit, script):
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    pipeline.run(project_id, scene, "voice")
    return scene


def test_captions_follow_the_voice_timings(pipeline, project_id, kit):
    scene = scene_with(pipeline, project_id, kit, CAPTIONED)
    pipeline.run(project_id, scene, "subtitles")

    assert pipeline.read_take(project_id, scene, "subtitles").decode() == EXPECTED
    assert pipeline.take_path(project_id, scene, "subtitles").suffix == ".vtt"


def test_subtitles_use_no_model(pipeline, project_id, kit):
    scene = scene_with(pipeline, project_id, kit, CAPTIONED)
    calls_before = len(kit.calls)
    pipeline.run(project_id, scene, "subtitles")

    assert len(kit.calls) == calls_before
    with pytest.raises(ValueError, match="doesn't use a model"):
        pipeline.set_model(project_id, "subtitles", "kit", "kit-text")


def test_subtitles_wait_for_every_voice(pipeline, project_id, kit):
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(CAPTIONED)
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    pipeline.run(project_id, scene, "voice", shot="shot_01")

    [status] = [s for s in pipeline.status(project_id, scene) if s.step == "subtitles"]
    assert (status.state, status.ready) == ("pending", False)
    assert status.message == "shot_02 has no voice take yet, so its line can't be timed"
    with pytest.raises(StepNotReadyError):
        pipeline.run(project_id, scene, "subtitles")


def test_new_voice_timing_makes_the_subtitles_stale(pipeline, project_id, kit):
    scene = scene_with(pipeline, project_id, kit, CAPTIONED)
    pipeline.run(project_id, scene, "subtitles")

    pipeline.upload(project_id, scene, "voice", b"faster read", shot="shot_02", duration_seconds=2.0)

    assert states(pipeline, project_id, scene, "subtitles") == {("subtitles", None): "stale"}
    pipeline.run(project_id, scene, "subtitles")
    subtitles = pipeline.read_take(project_id, scene, "subtitles").decode()
    assert "00:00:04.000 --> 00:00:06.000\nHERO: I'm home." in subtitles


def test_edited_subtitles_can_be_uploaded(pipeline, project_id, kit):
    scene = scene_with(pipeline, project_id, kit, CAPTIONED)
    pipeline.run(project_id, scene, "subtitles")
    edited = EXPECTED.replace("[Thunder]", "[Thunder rumbles]").encode()

    pipeline.upload(project_id, scene, "subtitles", edited)

    assert pipeline.read_take(project_id, scene, "subtitles") == edited
    assert states(pipeline, project_id, scene, "subtitles") == {("subtitles", None): "done"}


def test_long_lines_are_wrapped_and_special_characters_escaped(pipeline, project_id, kit):
    line = "Fish & chips <tonight>, if the rain ever stops falling on this town."
    scene = scene_with(pipeline, project_id, kit, script_dict(shots=[shot(line=line)]))
    pipeline.run(project_id, scene, "subtitles")

    text = pipeline.read_take(project_id, scene, "subtitles").decode()
    # Wrapped by visible characters ("&" is one), then escaped.
    assert "<i>Fish &amp; chips &lt;tonight&gt;, if the rain ever\nstops falling on this town.</i>" in text


def test_effect_after_its_shot_ends_fails(pipeline, project_id, kit):
    late = script_dict(shots=[shot(line="Hello", sounds=[effect("Bang", 6.0, 1.0)])])
    scene = scene_with(pipeline, project_id, kit, late)

    with pytest.raises(StepFailedError, match="sfx_01 starts at 6s but shot_01's clip is 4s"):
        pipeline.run(project_id, scene, "subtitles")


def test_scene_with_nothing_to_caption_is_skipped(pipeline, project_id, kit):
    scene = scene_with(pipeline, project_id, kit, script_dict(shots=[shot("A silent shot")]))
    pipeline.run(project_id, scene, "subtitles")
    assert states(pipeline, project_id, scene, "subtitles") == {("subtitles", None): "skipped"}


def test_subtitle_runs_are_logged_without_a_model_call(pipeline, project_id, kit, caplog):
    scene = scene_with(pipeline, project_id, kit, CAPTIONED)
    caplog.set_level(logging.INFO, logger=ROOT_LOGGER)
    pipeline.run(project_id, scene, "subtitles")

    messages = [record.getMessage() for record in caplog.records]
    assert messages == ["step started", "step finished"]


@pytest.mark.parametrize(
    "seconds, expected", [(0, "00:00:00.000"), (4.25, "00:00:04.250"), (3725.5, "01:02:05.500")]
)
def test_timestamps(seconds, expected):
    assert _timestamp(seconds) == expected
