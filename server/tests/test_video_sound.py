"""Sound made with the picture: workflows whose video model makes a shot's sound effects, ambience, music or line in
its clip, rather than steps of their own."""

import json

import av
import pytest
from conftest import kit_project, run_all_marking_speakers, script_dict, shot, states

from server.clients.payloads import SpokenLine, TimedSound, VideoSound
from server.constants.ai_platforms import ModelType
from server.production.models import Editing, EffectEdit, Heard, ShotEdit
from server.production.pipeline import StepFailedError


def effect(description, start, duration):
    return {"description": description, "start_seconds": start, "duration_seconds": duration}


SCENE = script_dict(
    shots=[
        shot("Rain hits the square", location="town", line="It never stops.", sounds=[effect("Thunder", 0.5, 2.0)]),
        shot("The hero looks up", characters=["hero"], location="town", line="I'm home.", speaker="hero",
             line_kind="dialogue", sounds=[effect("Footsteps on stone", 1.0, 1.5)]),
    ],
    ambience="Heavy rain on a stone square",
    music_needed=True,
)


def produced(pipeline, kit, **choices) -> tuple[str, int]:
    """A film with the options given, whose scene (SCENE) is made and put together."""
    project_id = kit_project(pipeline, "Sounds", workflow_choices=choices)
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(SCENE)
    scene = pipeline.new_scene(project_id)
    run_all_marking_speakers(pipeline, project_id, scene)
    return project_id, scene


def made_steps(pipeline, project_id, scene) -> set[str]:
    return {step for step, _ in states(pipeline, project_id, scene)}


def has_audio(path) -> bool:
    with av.open(str(path)) as container:
        return bool(container.streams.audio)


def test_a_film_makes_every_sound_on_its_own_and_silent_clips(pipeline, kit, kit_catalog):
    project_id, scene = produced(pipeline, kit)

    assert all(request.sound is None for request in kit.calls_of(ModelType.VIDEO))
    assert {"voice", "lipsync", "sound_effect", "ambience", "music"} <= made_steps(pipeline, project_id, scene)
    assert [shot.sound for shot in pipeline.timeline(project_id, scene).shots] == [None, None]


def test_effects_made_with_the_video_are_part_of_its_clip(pipeline, kit, kit_catalog):
    project_id, scene = produced(pipeline, kit, effects="video")

    assert "sound_effect" not in made_steps(pipeline, project_id, scene)
    assert not kit.calls_of(ModelType.SOUND)[1:]  # only the ambience is made by the sound model
    assert [request.sound for request in kit.calls_of(ModelType.VIDEO)] == [
        VideoSound(effects=(TimedSound("Thunder", 0.5, 2.0),)),
        VideoSound(effects=(TimedSound("Footsteps on stone", 1.0, 1.5),)),
    ]
    assert set(states(pipeline, project_id, scene).values()) <= {"done", "skipped"}
    video = pipeline.take_path(project_id, scene, "video", shot="shot_01")
    assert has_audio(video)

    timeline = pipeline.timeline(project_id, scene)
    first = timeline.shots[0]
    assert (first.sound.kinds, first.sound.gain_db) == (["effect"], 0)
    assert [(effect.id, effect.in_picture, effect.take) for effect in first.effects] == [("sfx_01", True, None)]
    # The line is still voiced on its own, and the ambience and music are beds.
    assert first.line.take is not None and not first.line.in_picture
    assert timeline.music is not None and timeline.ambience is not None
    # The captions still say when the effects are heard.
    cues = pipeline.take_file(project_id, scene, "subtitles").path.read_text()
    assert "[Thunder]" in cues


def test_edits_of_effects_in_the_clip_are_kept_but_not_played(pipeline, kit, kit_catalog):
    project_id, scene = produced(pipeline, kit, effects="video")
    take = pipeline.slot(project_id, scene, "video", shot="shot_01").selected
    moved = ShotEdit(effects={"sfx_01": EffectEdit(start_seconds=3, removed=True)})
    pipeline.edit_scene(project_id, scene, Editing(shots={"shot_01": {take: moved}}))

    # Nothing plays any differently, so nothing has to be made again.
    assert {key: state for key, state in states(pipeline, project_id, scene).items() if state == "stale"} == {}
    assert pipeline.timeline(project_id, scene).editing.shots["shot_01"][take] == moved

    pipeline.edit_scene(project_id, scene, Editing(shots={"shot_01": {take: ShotEdit(sound_gain_db=-6)}}))
    assert pipeline.timeline(project_id, scene).shots[0].sound.gain_db == -6
    assert states(pipeline, project_id, scene)[("assembly", None)] == "stale"


def test_the_clip_sound_is_mixed_under_the_shot(pipeline, kit, kit_catalog):
    project_id, scene = produced(pipeline, kit, effects="video")
    ctx = pipeline._context(project_id, scene)
    plan = ctx.plan(ctx.workflow.step("assembly"), pipeline.targets(project_id, scene, "assembly", redo=True)[0])

    # Each shot's clip sound, from where the shot starts, as long as it plays.
    assert plan.params["clip_sounds"] == [["sound/shot_01", 0.0, 0.0, 0, 4], ["sound/shot_02", 4.0, 0.0, 0, 4]]
    assert plan.files["sound/shot_02"].step == "video"
    assert has_audio(pipeline.take_path(project_id, scene, "assembly"))


def test_lines_spoken_in_the_video_need_no_voice_or_lip_sync(pipeline, kit, kit_catalog):
    project_id = kit_project(pipeline, "Talkies", workflow_choices={"lines": "video"})
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(SCENE)
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    pipeline.set_voice(project_id, "hero", "kit", "kit-deep")
    pipeline.run_all(project_id, scene)

    assert not {"voice", "lipsync"} & made_steps(pipeline, project_id, scene)
    assert not kit.calls_of(ModelType.SPEECH) and not kit.calls_of(ModelType.LIPSYNC)
    sounds = [request.sound.lines for request in kit.calls_of(ModelType.VIDEO)]
    assert sounds == [
        (SpokenLine("A narrator", "It never stops.", 0, on_screen=False, voice=None),),
        # The hero's voice on the video model's platform; the narrator has none there, so the model picks one.
        (SpokenLine("Hero", "I'm home.", 0, on_screen=True, voice="kit-deep"),),
    ]
    assert set(states(pipeline, project_id, scene).values()) <= {"done", "skipped"}

    # Three words take 1.7s to say, so the clips are as long as the script plans; the captions are timed by the words.
    first = pipeline.timeline(project_id, scene).shots[0]
    assert (first.line.in_picture, first.line.take, first.line.seconds) == (True, None, 1.7)
    cues = pipeline.take_file(project_id, scene, "subtitles").path.read_text()
    assert "00:00:00.000 --> 00:00:01.700" in cues


def spoken_in_the_video(pipeline, kit) -> tuple[str, int]:
    """A film whose clips say their lines and make their effects, with SCENE made and put together."""
    project_id = kit_project(pipeline, "Marked", workflow_choices={"lines": "video", "effects": "video"})
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(SCENE)
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    pipeline.set_voice(project_id, "hero", "kit", "kit-deep")
    pipeline.run_all(project_id, scene)
    return project_id, scene


def test_where_the_clip_has_a_sound_can_be_marked_for_its_caption(pipeline, kit, kit_catalog):
    project_id, scene = spoken_in_the_video(pipeline, kit)
    take = pipeline.slot(project_id, scene, "video", shot="shot_01").selected
    marked = ShotEdit(line_heard=Heard(start_seconds=0.4, seconds=1.2),
                      effects_heard={"sfx_01": Heard(start_seconds=1, seconds=0.5)})
    pipeline.edit_scene(project_id, scene, Editing(shots={"shot_01": {take: marked}}))

    # Only the captions and the scene change: the clip is as it was.
    stale = {key for key, state in states(pipeline, project_id, scene).items() if state == "stale"}
    assert stale == {("subtitles", None), ("assembly", None)}
    first = pipeline.timeline(project_id, scene).shots[0]
    assert (first.line.start, first.line.seconds, first.line.planned_start, first.line.planned_seconds) == (
        0.4, 1.2, 0, 1.7
    )
    [thunder] = first.effects
    assert (thunder.start, thunder.seconds, thunder.planned_start, thunder.planned_seconds) == (1, 0.5, 0.5, 2.0)

    pipeline.run_all(project_id, scene)
    cues = pipeline.take_file(project_id, scene, "subtitles").path.read_text()
    assert "shot_01\n00:00:00.400 --> 00:00:01.600\n" in cues
    assert "sfx_01\n00:00:01.000 --> 00:00:01.500\n" in cues
    # The second shot's are where the script plans them.
    assert "shot_02\n00:00:04.000 --> 00:00:05.300\n" in cues
    # The music drops under the line where it's marked.
    ctx = pipeline._context(project_id, scene)
    plan = ctx.plan(ctx.workflow.step("assembly"), pipeline.targets(project_id, scene, "assembly", redo=True)[0])
    assert plan.params["spoken"] == [[0.4, 1.6], [4.0, 5.3]]


def test_a_marked_line_holds_a_trim_where_it_is(pipeline, kit, kit_catalog):
    project_id, scene = spoken_in_the_video(pipeline, kit)
    take = pipeline.slot(project_id, scene, "video", shot="shot_01").selected

    def edit(**fields):
        pipeline.edit_scene(project_id, scene, Editing(shots={"shot_01": {take: ShotEdit(**fields)}}))

    # The script plans the line from the clip's start, so its start can't be trimmed until it's marked later.
    with pytest.raises(ValueError, match=r"shot_01's line starts 0s into its clip, and 0\.3s is trimmed off its start"):
        edit(trim_start_seconds=0.3)
    edit(trim_start_seconds=0.3, line_heard=Heard(start_seconds=0.4, seconds=1.2))
    with pytest.raises(ValueError, match=r"shot_01's line ends 4\.5s into its 4s clip, after it ends"):
        edit(line_heard=Heard(start_seconds=3.5, seconds=1))
    with pytest.raises(ValueError, match="sfx_01 is marked as heard until 5s into shot_01's clip, but the clip is 4s"):
        edit(effects_heard={"sfx_01": Heard(start_seconds=3, seconds=2)})
    with pytest.raises(ValueError, match=r"sfx_01 starts 0\.5s into shot_01's clip, in a part trimmed off it"):
        edit(trim_start_seconds=1, line_heard=Heard(start_seconds=1, seconds=1))


def test_an_effect_the_clip_doesnt_have_can_be_left_out_of_the_captions(pipeline, kit, kit_catalog):
    project_id, scene = spoken_in_the_video(pipeline, kit)
    take = pipeline.slot(project_id, scene, "video", shot="shot_01").selected
    # Marked past the clip's end and trimmed into: neither matters for an effect that isn't captioned.
    removed = ShotEdit(trim_start_seconds=1, line_heard=Heard(start_seconds=1, seconds=1),
                       effects_heard={"sfx_01": Heard(start_seconds=3, seconds=2)}, effects_removed=["sfx_01"])
    pipeline.edit_scene(project_id, scene, Editing(shots={"shot_01": {take: removed}}))

    stale = {key for key, state in states(pipeline, project_id, scene).items() if state == "stale"}
    assert stale == {("subtitles", None), ("assembly", None)}
    [thunder] = pipeline.timeline(project_id, scene).shots[0].effects
    # Its mark is kept, for when it's put back.
    assert (thunder.removed, thunder.start, thunder.seconds) == (True, 3, 2)

    pipeline.run_all(project_id, scene)
    cues = pipeline.take_file(project_id, scene, "subtitles").path.read_text()
    assert "sfx_01" not in cues and "shot_01\n" in cues


def test_marks_are_kept_but_unused_while_the_sounds_are_made_on_their_own(pipeline, kit, kit_catalog):
    project_id, scene = produced(pipeline, kit)
    take = pipeline.slot(project_id, scene, "video", shot="shot_01").selected
    marked = ShotEdit(line_heard=Heard(start_seconds=2, seconds=1), effects_heard={"sfx_01": Heard(start_seconds=3,
                                                                                                    seconds=1)},
                      effects_removed=["sfx_01"])
    pipeline.edit_scene(project_id, scene, Editing(shots={"shot_01": {take: marked}}))

    assert {key: state for key, state in states(pipeline, project_id, scene).items() if state == "stale"} == {}
    timeline = pipeline.timeline(project_id, scene)
    assert timeline.editing.shots["shot_01"][take] == marked
    [thunder] = timeline.shots[0].effects
    assert (timeline.shots[0].line.start, thunder.start, thunder.removed) == (0, 0.5, False)


def test_a_new_voice_puts_a_clip_that_speaks_out_of_date(pipeline, kit, kit_catalog):
    project_id = kit_project(pipeline, "Voices", workflow_choices={"lines": "video"})
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(SCENE)
    scene = pipeline.new_scene(project_id)
    pipeline.run_all(project_id, scene)

    pipeline.set_voice(project_id, "hero", "kit", "kit-bright")
    assert states(pipeline, project_id, scene, "video") == {("video", "shot_01"): "done", ("video", "shot_02"): "stale"}


def test_a_video_model_without_sound_is_refused(pipeline, kit, kit_catalog):
    project_id = kit_project(pipeline, "Mute", workflow_choices={"effects": "video"})
    pipeline.set_model(project_id, "video", "kit", "kit-video-basic")
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(SCENE)
    scene = pipeline.new_scene(project_id)

    with pytest.raises(StepFailedError, match="kit/kit-video-basic makes no sound, and this film makes its sound "
                                              "effects with the video; choose a video model that makes sound"):
        pipeline.run_all(project_id, scene)


def test_switching_effects_back_makes_them_on_their_own_again(pipeline, kit, kit_catalog):
    project_id, scene = produced(pipeline, kit, effects="video")

    pipeline.set_workflow(project_id, "film", {"effects": "separate"})
    current = states(pipeline, project_id, scene)
    assert current[("sound_effect", "sfx_01")] == "pending"
    # The clips are asked for silence again.
    assert current[("video", "shot_01")] == "stale"


def test_a_single_clip_can_make_its_whole_soundtrack(pipeline, kit, kit_catalog):
    project_id = kit_project(pipeline, "Bumper", workflow="clip", workflow_choices={"sound": "video"})
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(
        shots=[shot("The hero looks up", characters=["hero"], location="town", line="I'm home.", speaker="hero",
                    line_kind="dialogue", sounds=[effect("Footsteps on stone", 1.0, 1.5)])],
        ambience="Heavy rain on a stone square",
        music_needed=True,
    ))
    scene = pipeline.new_scene(project_id)
    pipeline.run_all(project_id, scene)

    assert made_steps(pipeline, project_id, scene) == {
        "script", "reference_image", "keyframe", "video", "subtitles", "assembly",
    }
    [request] = kit.calls_of(ModelType.VIDEO)
    assert request.sound == VideoSound(
        lines=(SpokenLine("Hero", "I'm home.", 0, on_screen=True, voice=None),),
        effects=(TimedSound("Footsteps on stone", 1.0, 1.5),),
        ambience="Heavy rain on a stone square",
        music="Soft strings",
    )
    assert set(states(pipeline, project_id, scene).values()) <= {"done", "skipped"}
    timeline = pipeline.timeline(project_id, scene)
    assert (timeline.music, timeline.ambience) == (None, None)
    assert timeline.shots[0].sound.kinds == ["line", "effect", "ambience", "music"]


def test_speakers_choose_from_the_voices_of_the_model_that_speaks_their_lines(pipeline, kit, kit_catalog):
    from conftest import KIT_VOICES, wav

    assert pipeline.voices("kit", "kit-video") == KIT_VOICES
    with pytest.raises(ValueError, match="speaks in no voices of its own"):
        pipeline.voices("kit", "kit-video-basic")

    voiced = kit_project(pipeline, "Voiced")
    spoken = kit_project(pipeline, "Spoken", workflow_choices={"lines": "video"})
    # The speech model clones voices; the kit video model doesn't.
    assert pipeline.clone_voice(voiced, None, wav(), consent_by="tester").platform == "kit"
    with pytest.raises(ValueError, match="kit/kit-video can't clone voices"):
        pipeline.clone_voice(spoken, None, wav(), consent_by="tester")
