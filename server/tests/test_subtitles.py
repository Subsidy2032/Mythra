import json
import logging

import pytest
from conftest import kit_mp3, script_dict, shot, states

from server.constants.ai_platforms import ModelType
from server.logs import ROOT_LOGGER
from server.production.pipeline import StepFailedError, StepNotReadyError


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
    ambience="Heavy rain falling all night, with a cold wind",
    music_needed=True,
)
CAPTIONED["ambience"]["caption"] = "Heavy rain"
CAPTIONED["music"]["caption"] = "Soft strings"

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


def test_music_and_ambience_without_captions(pipeline, project_id, kit):
    """Scripts written before they had captions: their descriptions are prompts, which viewers shouldn't read."""
    script = script_dict(shots=[shot("Rain")], ambience="Heavy rain all night", music_needed=True)
    scene = scene_with(pipeline, project_id, kit, script)
    pipeline.run(project_id, scene, "subtitles")

    assert pipeline.read_take(project_id, scene, "subtitles").decode() == """WEBVTT

music
00:00:00.000 --> 00:00:03.000
♪ Music ♪
"""


def test_new_caption_only_remakes_the_subtitles(pipeline, project_id, kit):
    scene = scene_with(pipeline, project_id, kit, CAPTIONED)
    pipeline.run(project_id, scene, "music")
    pipeline.run(project_id, scene, "ambience")
    pipeline.run(project_id, scene, "subtitles")
    calls_before = len(kit.calls)

    edited = pipeline.script(project_id, scene).model_copy(deep=True)
    edited.music.caption = "Sad strings"
    pipeline.edit_script(project_id, scene, edited)

    assert states(pipeline, project_id, scene, "subtitles") == {("subtitles", None): "stale"}
    assert states(pipeline, project_id, scene, "music") == {("music", None): "done"}
    assert states(pipeline, project_id, scene, "ambience") == {("ambience", None): "done"}
    pipeline.run(project_id, scene, "subtitles")
    assert "♪ Sad strings ♪" in pipeline.read_take(project_id, scene, "subtitles").decode()
    assert len(kit.calls) == calls_before


def test_effect_without_a_description_has_no_caption(pipeline, project_id, kit):
    silent = script_dict(shots=[shot(line="Hello", sounds=[effect("", 0.5, 1.0)])])
    scene = scene_with(pipeline, project_id, kit, silent)
    pipeline.run(project_id, scene, "subtitles")

    assert "[]" not in pipeline.read_take(project_id, scene, "subtitles").decode()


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
    assert status.message == "Shot 2 has no voice take yet, so its line can't be timed"
    with pytest.raises(StepNotReadyError):
        pipeline.run(project_id, scene, "subtitles")


def test_new_voice_timing_makes_the_subtitles_stale(pipeline, project_id, kit):
    scene = scene_with(pipeline, project_id, kit, CAPTIONED)
    pipeline.run(project_id, scene, "subtitles")

    pipeline.upload(project_id, scene, "voice", kit_mp3("faster read", 2.0), shot="shot_02", duration_seconds=2.0)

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

    with pytest.raises(StepFailedError, match="Effect 1 starts at 6s but Shot 1's clip is 4s"):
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

