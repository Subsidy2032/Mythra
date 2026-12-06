"""Editing a scene by hand: trimming shots, moving lines and effects, setting levels, and placing the music and the
ambience. None of it calls a model, except lip sync for a lip-synced line that moves."""

import json
import re

import pytest
from conftest import kit_mp3, run_all_marking_speakers, script_dict, shot, states

from server.constants.ai_platforms import ModelType
from server.production.models import BedEdit, Cut, Editing, EffectEdit, ShotEdit
from server.production.steps.assembly_step import AssemblyStep
from server.production.target import Target

# Kit voices last 3 s and kit clips 4 s. shot_01 is narrated from 0.5 s, with thunder at 1 s; nobody speaks in
# shot_02, where a door slams at 3 s; shot_03 is dialogue, so it's lip-synced.
SCENE = script_dict(
    shots=[
        shot("Rain hits the square", location="town", line="Nobody expected him back.", line_start_seconds=0.5,
             sounds=[{"description": "Thunder", "start_seconds": 1.0, "duration_seconds": 2.0}]),
        shot("An empty street", location="town",
             sounds=[{"description": "A door slams", "start_seconds": 3.0, "duration_seconds": 1.0}]),
        shot("The hero looks up", characters=["hero"], location="town", line="I'm home.", speaker="hero",
             line_kind="dialogue"),
    ],
    ambience="Heavy rain",
    music_needed=True,
)


@pytest.fixture
def scene(pipeline, project_id, kit):
    """A scene made from SCENE, put together."""
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(SCENE)
    number = pipeline.new_scene(project_id)
    run_all_marking_speakers(pipeline, project_id, number)
    return number


def stale(pipeline, project_id, scene):
    return {step for (step, _), state in states(pipeline, project_id, scene).items() if state == "stale"}


def assembly_params(pipeline, project_id, scene):
    ctx = pipeline._context(project_id, scene)
    return AssemblyStep().plan(ctx, Target.for_scene(scene)).params


def test_a_scene_without_edits_is_planned_as_it_was_before_there_were_any(pipeline, project_id, scene):
    params = assembly_params(pipeline, project_id, scene)

    # To the character: the plan's hash is what keeps scenes put together before up to date.
    assert json.dumps(params["clips"]) == (
        '[["picture/shot_01", 0.0, 4, 0.0, 0], ["picture/shot_02", 4.0, 4, 0, 0], ["picture/shot_03", 8.0, 4, 0, 1.0]]'
    )
    assert json.dumps(params["sounds"]) == (
        '[["voice/shot_01", 0.5, 0.0], ["effect/shot_01/sfx_01", 1.0, -3.0], ["effect/shot_02/sfx_02", 7.0, -3.0], '
        '["voice/shot_03", 8.0, 0.0]]'
    )
    assert json.dumps(params["beds"]) == '[["ambience", -20.0, true, false], ["music", -12.0, false, true]]'
    assert json.dumps(params["seconds"]) == "12.0"


def test_saving_the_editing_as_it_is_changes_nothing(pipeline, project_id, scene):
    editing = pipeline.load_scene(project_id, scene).editing
    takes = len(pipeline.slot(project_id, scene, "script").takes)

    pipeline.edit_scene(project_id, scene, editing, {"shot_01": 0.5}, {"sfx_01": 1.0})

    assert stale(pipeline, project_id, scene) == set()
    assert len(pipeline.slot(project_id, scene, "script").takes) == takes


def test_trimming_a_shot_shortens_the_scene_and_keeps_its_sound_with_its_picture(pipeline, project_id, scene, kit):
    calls_before = len(kit.calls)
    editing = Editing(shots={"shot_01": ShotEdit(trim_start_seconds=0.5), "shot_02": ShotEdit(trim_end_seconds=0.5)})
    pipeline.edit_scene(project_id, scene, editing)

    assert stale(pipeline, project_id, scene) == {"subtitles", "assembly"}
    assert pipeline.scene_length(project_id, scene).seconds == 11
    # Each shot's clip is as long as it was: only what plays of it changed.
    assert pipeline.scene_length(project_id, scene).shots == {"shot_01": 4, "shot_02": 4, "shot_03": 4}
    params = assembly_params(pipeline, project_id, scene)
    assert params["clips"] == [
        ["picture/shot_01", 0, 3.5, 0, 0, 0.5],
        ["picture/shot_02", 3.5, 3.5, 0, 0],
        ["picture/shot_03", 7.0, 4, 0, 1.0],
    ]
    # The line and the thunder are half a second earlier in the scene, as their picture is.
    assert params["sounds"][:3] == [
        ["voice/shot_01", 0.0, 0.0], ["effect/shot_01/sfx_01", 0.5, -3.0], ["effect/shot_02/sfx_02", 6.5, -3.0],
    ]
    assert params["spoken"] == [[0.0, 3.0], [7.0, 10.0]]

    pipeline.run_all(project_id, scene)
    assert len(kit.calls) == calls_before
    assert pipeline.slot(project_id, scene, "assembly").selected_take().duration_seconds == 11
    captions = pipeline.read_take(project_id, scene, "subtitles").decode()
    assert "shot_01\n00:00:00.000 --> 00:00:03.000" in captions
    assert "sfx_02\n00:00:06.500 --> 00:00:07.500" in captions


@pytest.mark.parametrize(("shots", "problem"), [
    ({"shot_01": ShotEdit(trim_start_seconds=1)},
     "shot_01's line starts 0.5s into its clip, and 1s is trimmed off its start; trim less, or move the line"),
    ({"shot_01": ShotEdit(trim_end_seconds=1)},
     "shot_01's line ends 3.5s into its 4s clip, and 1s is trimmed off its end; trim less, or move the line"),
    ({"shot_02": ShotEdit(trim_start_seconds=2, trim_end_seconds=1.8)},
     "shot_02's clip is 4s and 3.8s is trimmed off it, but a shot keeps at least 0.5s"),
    ({"shot_02": ShotEdit(trim_end_seconds=1)},
     "sfx_02 starts 3s into shot_02's clip, in a part trimmed off it; move it or trim less"),
])
def test_a_trim_that_doesnt_fit_is_refused_and_nothing_is_saved(pipeline, project_id, scene, shots, problem):
    with pytest.raises(ValueError) as error:
        pipeline.edit_scene(project_id, scene, Editing(shots=shots))

    assert str(error.value) == problem
    assert pipeline.load_scene(project_id, scene).editing.shots == {}
    assert stale(pipeline, project_id, scene) == set()


def test_a_transition_takes_at_most_half_of_what_a_trimmed_shot_plays(pipeline, project_id, scene):
    editing = Editing(
        shots={"shot_02": ShotEdit(trim_start_seconds=2)}, cuts={"shot_03": Cut(kind="fade_black", seconds=3)}
    )
    with pytest.raises(ValueError) as error:
        pipeline.edit_scene(project_id, scene, editing)

    assert str(error.value) == (
        "The fade through black into shot_03 is 3s, but a transition can take at most half of a shot, and shot_02's "
        "clip is 2s"
    )


def test_a_dissolve_has_the_time_a_trim_leaves_after_the_line(pipeline, project_id, scene):
    # shot_01's line ends 3.5 s into its clip, so half a second is left for a dissolve.
    pipeline.edit_scene(project_id, scene, Editing(cuts={"shot_02": Cut(kind="dissolve", seconds=0.5)}))
    with pytest.raises(ValueError, match=re.escape("shorten the dissolve to 0.2s or less")):
        pipeline.edit_scene(project_id, scene, Editing(
            shots={"shot_01": ShotEdit(trim_end_seconds=0.3)}, cuts={"shot_02": Cut(kind="dissolve", seconds=0.5)},
        ))


def test_moving_an_effect_makes_a_script_take_and_only_the_scene_stale(pipeline, project_id, scene, kit):
    calls_before = len(kit.calls)
    editing = pipeline.load_scene(project_id, scene).editing
    pipeline.edit_scene(project_id, scene, editing, effect_starts={"sfx_02": 2.25})

    slot = pipeline.slot(project_id, scene, "script")
    assert (len(slot.takes), slot.selected_take().source) == (2, "edited")
    script = pipeline.script(project_id, scene)
    assert script.shots[1].sounds[0].start_seconds == 2.25
    # Nothing else of the script changed.
    before = slot.take(1).content
    before["shots"][1]["sounds"][0]["start_seconds"] = 2.25
    assert slot.selected_take().content == before
    assert stale(pipeline, project_id, scene) == {"subtitles", "assembly"}
    pipeline.run_all(project_id, scene)
    assert len(kit.calls) == calls_before
    assert "sfx_02\n00:00:06.250" in pipeline.read_take(project_id, scene, "subtitles").decode()


def test_moving_a_narrated_line_leaves_its_video_alone(pipeline, project_id, scene):
    pipeline.edit_scene(project_id, scene, Editing(), line_starts={"shot_01": 1.0})

    assert pipeline.script(project_id, scene).shots[0].line_start_seconds == 1.0
    assert stale(pipeline, project_id, scene) == {"subtitles", "assembly"}


def test_moving_a_lip_synced_line_needs_lip_sync_again(pipeline, project_id, scene):
    pipeline.edit_scene(project_id, scene, Editing(), line_starts={"shot_03": 0.5})

    assert states(pipeline, project_id, scene, "video")[("video", "shot_03")] == "done"
    assert states(pipeline, project_id, scene, "lipsync")[("lipsync", "shot_03")] == "stale"


def test_a_line_cant_move_to_where_its_clip_would_change(pipeline, project_id, scene):
    with pytest.raises(ValueError) as error:
        pipeline.edit_scene(project_id, scene, Editing(), line_starts={"shot_03": 1.5})

    assert str(error.value) == (
        "shot_03's line can't start at 1.5s: its clip is 4s, and the line would need one of 8s, so its video would "
        "be made again. Change it in the script editor if that's what you want"
    )
    assert pipeline.script(project_id, scene).shots[2].line_start_seconds == 0


def test_only_what_the_script_has_can_move(pipeline, project_id, scene):
    with pytest.raises(LookupError, match="no shot 'shot_09'"):
        pipeline.edit_scene(project_id, scene, Editing(), line_starts={"shot_09": 1})
    with pytest.raises(LookupError, match="no sound effect 'sfx_09'"):
        pipeline.edit_scene(project_id, scene, Editing(), effect_starts={"sfx_09": 1})
    with pytest.raises(ValueError, match="shot_02 has no line to move"):
        pipeline.edit_scene(project_id, scene, Editing(), line_starts={"shot_02": 1})
    with pytest.raises(ValueError, match="sfx_01 starts at 6s but shot_01's clip is 4s"):
        pipeline.edit_scene(project_id, scene, Editing(), effect_starts={"sfx_01": 6})


def test_levels_move_each_sound_from_the_mixs(pipeline, project_id, scene):
    pipeline.edit_scene(project_id, scene, Editing(
        shots={"shot_01": ShotEdit(line_gain_db=-6)},
        effects={"sfx_02": EffectEdit(gain_db=3)},
        music=BedEdit(gain_db=6),
        ambience=BedEdit(gain_db=-10),
    ))

    params = assembly_params(pipeline, project_id, scene)
    assert params["sounds"] == [
        ["voice/shot_01", 0.5, -6.0], ["effect/shot_01/sfx_01", 1.0, -3.0], ["effect/shot_02/sfx_02", 7.0, 0.0],
        ["voice/shot_03", 8.0, 0.0],
    ]
    # A level alone leaves a bed under the whole picture.
    assert params["beds"] == [["ambience", -30.0, True, False], ["music", -6.0, False, True]]
    assert stale(pipeline, project_id, scene) == {"assembly"}


def test_an_effect_is_shortened_from_either_end(pipeline, project_id, scene, kit):
    calls_before = len(kit.calls)
    pipeline.edit_scene(project_id, scene, Editing(effects={
        "sfx_01": EffectEdit(trim_start_seconds=0.25, trim_end_seconds=1, fade_out_seconds=0.5),
    }))

    # It starts when it did, a quarter of a second into its sound, and a second of its end is left out.
    assert assembly_params(pipeline, project_id, scene)["sounds"][1:3] == [
        ["effect/shot_01/sfx_01", 1.0, -3.0, 0.25, 1, 0.5], ["effect/shot_02/sfx_02", 7.0, -3.0],
    ]
    assert stale(pipeline, project_id, scene) == {"subtitles", "assembly"}
    pipeline.run_all(project_id, scene)
    assert len(kit.calls) == calls_before
    assert states(pipeline, project_id, scene, "sound_effect")[("sound_effect", "sfx_01")] == "done"
    # Its caption lasts as long as what's left of it: 0.75 of its 2 seconds.
    assert "sfx_01\n00:00:01.000 --> 00:00:01.750" in pipeline.read_take(project_id, scene, "subtitles").decode()


def test_an_effect_cant_be_trimmed_away(pipeline, project_id, scene):
    with pytest.raises(ValueError) as error:
        pipeline.edit_scene(project_id, scene, Editing(effects={
            "sfx_02": EffectEdit(trim_start_seconds=0.5, trim_end_seconds=0.45),
        }))

    # As long as its file is, which is a little short of the second it was asked for.
    assert str(error.value) == "sfx_02 lasts 0.99s and 0.95s is trimmed off it, but an effect keeps at least 0.1s"


def test_a_removed_effect_is_left_out_of_the_scene_and_its_captions_and_put_back(pipeline, project_id, scene, kit):
    calls_before = len(kit.calls)
    before = assembly_params(pipeline, project_id, scene)
    pipeline.edit_scene(project_id, scene, Editing(effects={"sfx_02": EffectEdit(removed=True, gain_db=3)}))

    assert [sound[0] for sound in assembly_params(pipeline, project_id, scene)["sounds"]] == [
        "voice/shot_01", "effect/shot_01/sfx_01", "voice/shot_03",
    ]
    assert stale(pipeline, project_id, scene) == {"subtitles", "assembly"}
    pipeline.run_all(project_id, scene)
    assert len(kit.calls) == calls_before
    assert "sfx_02" not in pipeline.read_take(project_id, scene, "subtitles").decode()
    # It stays in the script, with its sound as it was made.
    assert states(pipeline, project_id, scene, "sound_effect")[("sound_effect", "sfx_02")] == "done"

    # Put back, it plays as it did before it was removed, with what else was set about it.
    pipeline.edit_scene(project_id, scene, Editing(effects={"sfx_02": EffectEdit(gain_db=3)}))
    sounds = assembly_params(pipeline, project_id, scene)["sounds"]
    assert sounds[2] == ["effect/shot_02/sfx_02", 7.0, 0.0]
    assert len(sounds) == len(before["sounds"])


def test_a_removed_effect_isnt_waited_for_and_can_be_trimmed_off_with_its_shot(pipeline, project_id, scene):
    # The door slams 3 s into shot_02, so its shot can't end before it unless it's removed.
    trimmed = {"shot_02": ShotEdit(trim_end_seconds=1.5)}
    with pytest.raises(ValueError, match="sfx_02 starts 3s into shot_02's clip, in a part trimmed off it"):
        pipeline.edit_scene(project_id, scene, Editing(shots=trimmed))
    pipeline.edit_scene(project_id, scene, Editing(shots=trimmed, effects={"sfx_02": EffectEdit(removed=True)}))

    assert pipeline.timeline(project_id, scene).problems == []
    ctx = pipeline._context(project_id, scene)
    effects = [target.effect for step, target in AssemblyStep().dependencies(ctx, Target.for_scene(scene))
               if step == "sound_effect"]
    assert effects == ["sfx_01"]


def test_an_effects_length_is_its_files_not_its_plans(pipeline, project_id, kit):
    # The sound model makes every effect 3 s long, whatever it's asked for.
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(SCENE)
    kit.handlers[ModelType.SOUND] = lambda request: kit_mp3(f"long: {request.prompt[:20]}", 3.0)
    number = pipeline.new_scene(project_id)
    run_all_marking_speakers(pipeline, project_id, number)

    door = pipeline.timeline(project_id, number).shots[1].effects[0]
    assert door.seconds == pytest.approx(3.0, abs=0.05)
    # So 2 s can come off the door planned to last 1 s.
    pipeline.edit_scene(project_id, number, Editing(effects={"sfx_02": EffectEdit(trim_end_seconds=2)}))


def test_the_music_and_the_ambience_play_where_they_are_placed(pipeline, project_id, scene, kit):
    calls_before = len(kit.calls)
    pipeline.edit_scene(project_id, scene, Editing(
        music=BedEdit(start_seconds=2, end_seconds=9, offset_seconds=1.5, fade_out_seconds=3),
        ambience=BedEdit(offset_seconds=0.75),
    ))

    params = assembly_params(pipeline, project_id, scene)
    # Start, end, fade in, fade out and how far into its file: the music fades in over the default where it comes in
    # at a time of its own; the ambience still fades with the picture, which cuts in and fades out over a second.
    assert params["beds"] == [
        ["ambience", -20.0, True, False, 0, 12, 0, 1.0, 0.75],
        ["music", -12.0, False, True, 2, 9, 1.0, 3, 1.5],
    ]
    pipeline.run_all(project_id, scene)
    assert len(kit.calls) == calls_before
    # The music is captioned as it comes in.
    assert "music\n00:00:02.000 --> 00:00:05.000" in pipeline.read_take(project_id, scene, "subtitles").decode()


def test_a_bed_cant_go_out_before_it_comes_in(pipeline, project_id, scene):
    with pytest.raises(ValueError) as error:
        pipeline.edit_scene(project_id, scene, Editing(music=BedEdit(start_seconds=5, end_seconds=4)))

    assert str(error.value) == "The music goes out at 4s, before it comes in at 5s"


def test_edits_of_shots_no_longer_in_the_script_are_ignored(pipeline, project_id, scene):
    pipeline.edit_scene(project_id, scene, Editing(shots={"shot_08": ShotEdit(trim_start_seconds=9)}))

    assert pipeline.scene_length(project_id, scene).seconds == 12


def test_the_timeline_lays_the_scene_out_for_its_editor(pipeline, project_id, scene):
    pipeline.edit_scene(project_id, scene, Editing(
        shots={"shot_02": ShotEdit(trim_end_seconds=0.5, line_gain_db=0)},
        cuts={"shot_03": Cut(kind="fade_black", seconds=1)},
        effects={"sfx_01": EffectEdit(trim_end_seconds=0.5, gain_db=-2)},
        music=BedEdit(end_seconds=10),
    ))
    timeline = pipeline.timeline(project_id, scene)

    assert (timeline.seconds, timeline.picture_start, timeline.picture_end, timeline.problems) == (11.5, 0, 11.5, [])
    first, second, third = timeline.shots
    assert (first.id, first.start, first.seconds, first.clip_seconds, first.cut) == ("shot_01", 0, 4, 4, None)
    assert (first.picture_step, first.picture_take) == ("video", 1)
    assert (first.line.start, first.line.take, first.line.seconds, first.line.lip_synced) == (0.5, 1, 3.0, False)
    [thunder] = first.effects
    assert (thunder.id, thunder.description, thunder.start, thunder.take, thunder.gain_db) == (
        "sfx_01", "Thunder", 1.0, 1, -2
    )
    assert (thunder.trim_start, thunder.trim_end, thunder.fade_out) == (0, 0.5, 0)
    assert thunder.seconds == pytest.approx(2.0, abs=0.05)
    assert (second.start, second.seconds, second.trim_start, second.trim_end, second.line) == (4, 3.5, 0, 0.5, None)
    assert (third.start, third.cut, third.picture_step) == (7.5, Cut(kind="fade_black", seconds=1), "lipsync")
    assert third.line.lip_synced
    assert (timeline.music.step, timeline.music.take, timeline.music.loop) == ("music", 1, False)
    place = timeline.music.place
    assert (place.start, place.end, place.offset, place.fade_in, place.fade_out) == (0, 10, 0, 0, 1.0)
    assert (timeline.ambience.loop, timeline.ambience.place.end, timeline.ambience.place.fade_out) == (True, 11.5, 1.0)
    assert timeline.editing == pipeline.load_scene(project_id, scene).editing


def test_the_timeline_says_what_no_longer_fits(pipeline, project_id, scene):
    pipeline.set_cut(project_id, scene, "shot_02", Cut(kind="dissolve", seconds=2.5))

    assert pipeline.timeline(project_id, scene).problems == [
        "The dissolve into shot_02 is 2.5s, but a transition can take at most half of a shot, and shot_01's clip is 4s"
    ]


def test_a_scene_being_made_has_a_timeline_without_takes(pipeline, project_id, kit):
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(SCENE)
    number = pipeline.new_scene(project_id)
    pipeline.run(project_id, number, "script")
    timeline = pipeline.timeline(project_id, number)

    first = timeline.shots[0]
    assert (first.picture_take, first.line.take, first.line.seconds) == (None, None, None)
    # Planned, until its take says how long it lasts.
    assert (first.effects[0].take, first.effects[0].seconds) == (None, 2.0)
    assert (timeline.music.take, timeline.music.seconds) == (None, None)
