"""What "Run scene" says it will make, against what the run then makes and pays for: every paid output is one it listed,
as what needs work or as what may be made again after it, and none is made twice."""

import json

import pytest
from conftest import kit_mp3, produce, script_dict, shot

from server.clients.mock_client.mock_mp4 import frame_size, mp4, panning
from server.clients.payloads import AudioOutput
from server.constants.ai_platforms import Model, ModelType
from server.production.models import Editing, EffectEdit, ShotEdit
from server.production.pipeline import StepFailedError
from server.production.target import Action, Target

FREE = ("subtitles", "assembly")
NEEDS_WORK = ("pending", "failed", "stale")


@pytest.fixture
def scene(pipeline, project_id, store, kit):
    """A finished scene: a shot with an effect, a dialogue shot that matches it, and one of its own. Its video model
    takes reference images with the first frame, so a matched shot's keyframe goes to its video too."""
    store.add_model(Model("kit", "kit-video-more", ModelType.VIDEO, max_reference_images=4, supports_first_frame=True,
                          supports_references_with_first_frame=True, clip_seconds=(4, 6, 8),
                          aspect_ratios=("16:9", "1:1")))
    pipeline.set_model(project_id, "video", "kit", "kit-video-more")
    bell = {"description": "A bell", "start_seconds": 3.0, "duration_seconds": 1.0}
    shots = [
        shot("The square", characters=["hero"], location="town", seconds=4, sounds=[bell]),
        shot("The hero looks up", characters=["hero"], location="town", line="I'm home.", speaker="hero",
             line_kind="dialogue", seconds=4, match_shot=1),
        shot("A crow", location="town", line="Nobody heard.", seconds=4),
    ]
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(shots, music_needed=True, ambience="Wind"))
    number = pipeline.new_scene(project_id)
    produce(pipeline, project_id, number)
    return number


def listed(pipeline, project_id, scene) -> tuple[set[Action], set[Action]]:
    """What the "Run scene" dialog lists, as scene-board.ts reads it from the status (runSummary and runMayMake): what
    needs work and nothing holds back, and what may be made again after it."""
    statuses = [each for each in pipeline.status(project_id, scene) if not each.target.is_asset]
    makes = {
        Action(each.step, each.target) for each in statuses
        if each.state in NEEDS_WORK and each.needs is None and each.refusal is None and not each.waits_for
    }
    again = {
        Action(each.step, each.target) for each in statuses
        if makes.intersection(each.remade_after)
    }
    return makes, again


def edited(**fields):
    """An edit of a shot of the script, named by its place."""
    place = fields.pop("place")

    def edit(pipeline, project_id, scene, kit):
        script = pipeline.script(project_id, scene)
        for name, value in fields.items():
            setattr(script.shots[place - 1], name, value)
        pipeline.edit_script(project_id, scene, script)

    return edit


def longer_line(pipeline, project_id, scene, kit):
    kit.handlers[ModelType.SPEECH] = lambda request: AudioOutput(kit_mp3(request.text, 5.0), 5.0)
    edited(place=2, line="I'm home, after all these years.")(pipeline, project_id, scene, kit)


def two_longer_lines(pipeline, project_id, scene, kit):
    edited(place=3, line="Nobody in the whole town heard a thing.")(pipeline, project_id, scene, kit)
    longer_line(pipeline, project_id, scene, kit)


def another_keyframe(pipeline, project_id, scene, kit):
    pipeline.redo(project_id, scene, "keyframe", shot="shot_01")


def failed_keyframe(pipeline, project_id, scene, kit):
    made = kit.handlers.get(ModelType.IMAGE)

    def fail(request):
        raise ValueError("no picture")

    kit.handlers[ModelType.IMAGE] = fail
    with pytest.raises(StepFailedError):
        pipeline.redo(project_id, scene, "keyframe", shot="shot_01")
    if made is None:
        del kit.handlers[ModelType.IMAGE]
    else:
        kit.handlers[ModelType.IMAGE] = made


def another_reference(pipeline, project_id, scene, kit):
    pipeline.generate_asset(project_id, "character", "hero")


def keyframes_ahead(pipeline, project_id, scene, kit):
    """The matching shot's keyframe is made, its video isn't, and then the shot it matches is reworded."""
    edited(place=2, visual="The hero turns")(pipeline, project_id, scene, kit)
    pipeline.run(project_id, scene, "keyframe", shot="shot_02")
    edited(place=1, visual="The square at dusk")(pipeline, project_id, scene, kit)


def an_unmade_effect_removed(pipeline, project_id, scene, kit):
    """The editor takes out an effect that was never made, and its shot's next video take has no such edit."""
    script = pipeline.script(project_id, scene)
    first = script.shots[0]
    first.sounds.append(first.sounds[0].model_copy(update={"id": "sfx_09", "description": "A dog"}))
    pipeline.edit_script(project_id, scene, script)
    removed = Editing(shots={"shot_01": {1: ShotEdit(effects={"sfx_09": EffectEdit(removed=True)})}})
    pipeline.edit_scene(project_id, scene, removed)
    edited(place=1, visual="The square at dusk")(pipeline, project_id, scene, kit)


def an_effect_removed_from_a_lip_synced_shot(pipeline, project_id, scene, kit):
    """The removal goes with the video take its lip sync was made from, and another video take is in use already."""
    script = pipeline.script(project_id, scene)
    dog = script.shots[0].sounds[0].model_copy(update={"id": "sfx_09", "description": "A dog"})
    script.shots[1].sounds = [dog]
    pipeline.edit_script(project_id, scene, script)
    removed = Editing(shots={"shot_02": {1: ShotEdit(effects={"sfx_09": EffectEdit(removed=True)})}})
    pipeline.edit_scene(project_id, scene, removed)

    def another_clip(request):
        width, height = frame_size(request.aspect_ratio)
        return mp4(width, height, (32, 64, 96), panning(width, height, request.duration_seconds))

    kit.handlers[ModelType.VIDEO] = another_clip
    pipeline.redo(project_id, scene, "video", shot="shot_02")


CHANGES = {
    "an effect removed from a lip-synced shot": an_effect_removed_from_a_lip_synced_shot,
    "an unmade effect the editor removed": an_unmade_effect_removed,
    "nothing": lambda *_: None,
    "a shot reworded": edited(place=1, visual="The square at dusk"),
    "a dialogue shot reworded": edited(place=2, visual="The hero turns"),
    "the last shot reworded": edited(place=3, visual="Two crows"),
    "a shot longer": edited(place=1, seconds=8),
    "a dialogue shot longer": edited(place=2, seconds=8),
    "a line reworded": edited(place=2, line="I am home."),
    "a line longer than its clip": longer_line,
    "two lines longer than their clips": two_longer_lines,
    "another keyframe": another_keyframe,
    "a keyframe that failed": failed_keyframe,
    "another reference image": another_reference,
    "a keyframe matched to one that changes": keyframes_ahead,
}


@pytest.mark.parametrize("change", CHANGES.values(), ids=CHANGES.keys())
def test_a_scene_run_pays_only_for_what_it_listed_and_once(pipeline, queue, worker, project_id, scene, kit, change):
    change(pipeline, project_id, scene, kit)
    makes, again = listed(pipeline, project_id, scene)
    before = len(kit.calls)

    queue.enqueue_run(project_id, scene, "run_all")
    finished = worker.run_once()

    assert (finished.status, finished.error) == ("succeeded", None)
    made = [
        Action(each["step"], Target(scene=scene, shot=each.get("shot"), effect=each.get("effect")))
        for each in finished.progress
    ]
    assert len(made) == len(set(made))
    assert makes <= set(made) <= makes | again
    assert len(kit.calls) - before == len([each for each in made if each.step not in FREE])


def test_a_finished_output_names_what_would_put_it_out_of_date(pipeline, project_id, scene, kit):
    edited(place=2, visual="The hero turns")(pipeline, project_id, scene, kit)

    makes, again = listed(pipeline, project_id, scene)

    assert Action("video", Target.for_shot(scene, "shot_02")) in makes | again
    assert Action("lipsync", Target.for_shot(scene, "shot_02")) in again
    others = {each.target.shot for each in makes | again if each.target.shot}
    assert others == {"shot_02"}


def test_an_output_isnt_listed_after_one_the_run_cant_make(pipeline, project_id, scene, kit):
    """Shot 2's keyframe waits for a reference image, which a run doesn't make, so its lip sync isn't made again."""
    script = pipeline.script(project_id, scene)
    script.shots[1].visual = "The hero turns"
    pipeline.edit_script(project_id, scene, script)
    pipeline.update_character(project_id, "hero", description="A young traveller")

    makes, again = listed(pipeline, project_id, scene)

    assert not {each for each in makes | again if each.step in ("keyframe", "video", "lipsync")}


@pytest.mark.parametrize("seconds, start, late", [(8, 6.0, False), (4, 5.0, True)], ids=["fits", "too late"])
def test_an_effect_is_listed_and_paid_for_when_the_remade_clip_has_room(
    pipeline, queue, worker, project_id, scene, kit, seconds, start, late
):
    script = pipeline.script(project_id, scene)
    script.shots[0].seconds = seconds
    script.shots[0].sounds[0].start_seconds = start
    script.shots[0].sounds[0].description = "A cracked bell"
    script.shots[0].visual = "The square at dusk"
    pipeline.edit_script(project_id, scene, script)
    effect = Action("sound_effect", Target.for_effect(scene, "shot_01", "sfx_01"))
    makes, _ = listed(pipeline, project_id, scene)
    assert (effect in makes) != late

    queue.enqueue_run(project_id, scene, "run_all")
    finished = worker.run_once()

    assert ("sound_effect" in {each["step"] for each in finished.progress}) != late
    assert (finished.status, "Effect 1 starts at 5s" in (finished.error or "")) == (
        ("failed", True) if late else ("succeeded", False)
    )


def test_the_subtitles_of_a_lengthened_lip_synced_shot_wait_for_its_new_clip(
    pipeline, queue, worker, project_id, scene, kit
):
    script = pipeline.script(project_id, scene)
    script.shots[1].seconds = 8
    script.shots[1].sounds = [script.shots[0].sounds[0].model_copy(update={"id": "sfx_09", "start_seconds": 6.0})]
    pipeline.edit_script(project_id, scene, script)

    def subtitles():
        return next(each for each in pipeline.status(project_id, scene) if each.step == "subtitles")

    assert (subtitles().refusal, subtitles().ready) == (None, False)
    # The video is long enough, but the scene still plays the lip-synced clip made from the last one.
    pipeline.run(project_id, scene, "video", shot="shot_02")
    assert (subtitles().refusal, subtitles().ready) == (None, False)

    queue.enqueue_run(project_id, scene, "run_all")
    finished = worker.run_once()

    assert (finished.status, finished.error) == ("succeeded", None)
    assert [each["step"] for each in finished.progress].count("subtitles") == 1


def test_an_output_waits_for_what_its_sources_are_to_be_made_again_from(pipeline, project_id, scene, kit):
    """Shot 2's video could be made of its keyframe at once, by a worker with threads to spare, and then again of the
    keyframe that's drawn anew with Shot 1's. Its model has no room for Shot 1's keyframe too, so the video isn't made
    from that directly."""
    pipeline.set_model(project_id, "video", "kit", "kit-video")
    keyframes_ahead(pipeline, project_id, scene, kit)
    video = Action("video", Target.for_shot(scene, "shot_02"))
    status = next(each for each in pipeline.status(project_id, scene) if Action(each.step, each.target) == video)
    assert (status.state, status.ready) == ("stale", True)

    assert video not in pipeline.next_actions(project_id, scene)
    assert Action("keyframe", Target.for_shot(scene, "shot_01")) in pipeline.next_actions(project_id, scene)

    for shot_id in ("shot_01", "shot_02"):
        pipeline.run(project_id, scene, "keyframe", shot=shot_id)
    assert video in pipeline.next_actions(project_id, scene)
