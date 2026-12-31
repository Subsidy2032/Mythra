import json

import pydantic
import pytest
from conftest import (
    DEFAULT_OUTPUTS,
    ClockedWorker,
    after_lead,
    cancel_once_nothing_more_can_run,
    make_references,
    produce,
    rate_limited,
    script_dict,
    shot,
    states,
)

from server.clients.errors import ProviderError
from server.clients.mock_client.mock_mp4 import frame_size, mp4, panning
from server.clients.payloads import AudioOutput
from server.constants.ai_platforms import Model, ModelType
from server.production.models import Editing, EffectEdit, Script, ShotEdit
from server.production.pipeline import StepFailedError, StepNotReadyError
from server.production.target import Action, Target


def effect(description, start, duration):
    return {"description": description, "start_seconds": start, "duration_seconds": duration}


# Two shots with lines (3 s of voice each, so 4 s clips), with three effects between them.
SOUNDY = script_dict(
    shots=[
        shot("Rain hits the square", location="town", line="It never stops.",
             sounds=[effect("Thunder", 0.5, 2.0), effect("A shutter bangs", 2.0, 1.0)]),
        shot("The hero looks up", characters=["hero"], location="town", line="I'm home.", speaker="hero",
             line_kind="dialogue", sounds=[effect("Footsteps on stone", 1.0, 1.5)]),
    ],
    ambience="Heavy rain on a stone square",
)


@pytest.fixture
def scene(pipeline, project_id, kit):
    """A scene with SOUNDY as its script, and its voices done."""
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(SOUNDY)
    number = pipeline.new_scene(project_id)
    pipeline.run(project_id, number, "script")
    pipeline.run(project_id, number, "voice")
    return number


def sound_requests(kit):
    return {request.prompt.split(".")[0]: request for request in kit.calls_of(ModelType.SOUND)}


# Script


def test_effects_and_ambience_are_parsed_and_effects_get_ids(pipeline, project_id, scene):
    script = pipeline.script(project_id, scene)
    assert script.ambience.description == "Heavy rain on a stone square"
    assert [[e.id for e in s.sounds] for s in script.shots] == [["sfx_01", "sfx_02"], ["sfx_03"]]


def test_scripts_without_sound_stay_valid():
    script = Script.model_validate({"summary": "S", "music": {"needed": False}, "shots": [{"visual": "V"}]})
    assert (script.ambience.needed, script.shots[0].sounds) == (False, [])


@pytest.mark.parametrize("bad", [effect("Boom", -1, 1), effect("Boom", 0, 0)], ids=["negative-start", "no-duration"])
def test_invalid_effect_timing_is_rejected(bad):
    with pytest.raises(pydantic.ValidationError):
        Script.model_validate(script_dict(shots=[shot(sounds=[bad])]))


def test_edited_effects_keep_their_ids_and_new_ones_never_reuse_old_ids(pipeline, project_id, scene):
    script = pipeline.script(project_id, scene)
    script.shots[0].sounds = script.shots[0].sounds[:1]
    script.shots[1].sounds.append(Script.model_validate(script_dict(shots=[shot(sounds=[effect("Bell", 0, 1)])]))
                                  .shots[0].sounds[0])
    pipeline.edit_script(project_id, scene, script)

    ids = [[e.id for e in s.sounds] for s in pipeline.script(project_id, scene).shots]
    assert ids == [["sfx_01"], ["sfx_03", "sfx_04"]]


# Sound effects


def test_every_effect_is_made_with_its_own_duration(pipeline, project_id, scene, kit):
    assert len(pipeline.run(project_id, scene, "sound_effect")) == 3

    requests = sound_requests(kit)
    assert {name: request.duration_seconds for name, request in requests.items()} == {
        "Thunder": 2.0, "A shutter bangs": 1.0, "Footsteps on stone": 1.5,
    }
    assert "Setting: Town" in requests["Thunder"].prompt
    path = pipeline.take_path(project_id, scene, "sound_effect", shot="shot_01", effect="sfx_02")
    assert path.parts[-4:] == ("shot_01", "sound_effect", "sfx_02", "take_01.mp3")


def test_effects_wait_for_the_voice_of_their_shot(pipeline, project_id, kit):
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(SOUNDY)
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    with pytest.raises(StepNotReadyError, match="voice"):
        pipeline.run(project_id, scene, "sound_effect")


def test_effect_starting_after_its_shot_ends_fails_before_calling_the_provider(pipeline, project_id, scene, kit):
    script = pipeline.script(project_id, scene)
    script.shots[0].sounds[1].start_seconds = 5.0
    pipeline.edit_script(project_id, scene, script)

    # With no video yet, the effect is checked against the clip as it's planned.
    with pytest.raises(StepFailedError, match="Effect 2 starts at 5s but Shot 1's clip is 4s"):
        pipeline.run(project_id, scene, "sound_effect", shot="shot_01", effect="sfx_02")
    assert kit.calls_of(ModelType.SOUND) == []

    # The refused run left it as it was: its status says what keeps it from being made, and nothing is recorded.
    status = effect_statuses(pipeline, project_id, scene)["sfx_02"]
    assert (status.state, status.ready) == ("pending", True)
    assert status.message == "Effect 2 starts at 5s but Shot 1's clip is 4s; move it or lengthen the shot"
    assert shutter(pipeline, project_id, scene).error is None


def move_effect(pipeline, project_id, scene, effect_id, start):
    """Plan an effect to start at start."""
    script = pipeline.script(project_id, scene)
    [moved] = [each for each_shot in script.shots for each in each_shot.sounds if each.id == effect_id]
    moved.start_seconds = start
    pipeline.edit_script(project_id, scene, script)


def move_shutter(pipeline, project_id, scene, start):
    """Plan the first shot's second effect (the shutter) to start at start."""
    move_effect(pipeline, project_id, scene, "sfx_02", start)


def upload_clip(pipeline, project_id, scene, shot_id, seconds):
    """Upload a video of seconds for the shot, after making the keyframe it's planned from."""
    make_references(pipeline, project_id, scene)
    pipeline.run(project_id, scene, "keyframe", shot=shot_id)
    width, height = frame_size("16:9")
    pipeline.upload(project_id, scene, "video", mp4(width, height, (40, 90, 160), panning(width, height, seconds)),
                    shot=shot_id)


def effect_statuses(pipeline, project_id, scene):
    return {status.target.effect: status for status in pipeline.status(project_id, scene)
            if status.step == "sound_effect"}


def shutter(pipeline, project_id, scene):
    """The slot of the first shot's second effect."""
    return pipeline.slot(project_id, scene, "sound_effect", shot="shot_01", effect="sfx_02")


def test_an_effect_past_the_planned_clip_fits_a_longer_uploaded_one(pipeline, project_id, scene, kit):
    move_shutter(pipeline, project_id, scene, 5.0)
    with pytest.raises(StepFailedError, match="Effect 2 starts at 5s but Shot 1's clip is 4s"):
        pipeline.run(project_id, scene, "sound_effect", shot="shot_01", effect="sfx_02")

    upload_clip(pipeline, project_id, scene, "shot_01", 6)
    pipeline.run(project_id, scene, "sound_effect", shot="shot_01", effect="sfx_02")

    assert {name: request.duration_seconds for name, request in sound_requests(kit).items()} == {
        "A shutter bangs": 1.0,
    }
    assert effect_statuses(pipeline, project_id, scene)["sfx_02"].state == "done"


def test_an_effect_past_a_shorter_uploaded_clip_fails_naming_its_length(pipeline, project_id, scene, kit):
    move_shutter(pipeline, project_id, scene, 3.8)
    upload_clip(pipeline, project_id, scene, "shot_01", 3.5)

    with pytest.raises(StepFailedError, match=r"Effect 2 starts at 3\.8s but Shot 1's clip is 3\.5s"):
        pipeline.run(project_id, scene, "sound_effect", shot="shot_01", effect="sfx_02")
    assert kit.calls_of(ModelType.SOUND) == []


def test_another_video_take_rechecks_an_effect_without_making_it_again(pipeline, project_id, scene, kit):
    move_shutter(pipeline, project_id, scene, 3.8)
    make_references(pipeline, project_id, scene)
    pipeline.run(project_id, scene, "keyframe", shot="shot_01")
    pipeline.run(project_id, scene, "video", shot="shot_01")
    pipeline.run(project_id, scene, "sound_effect")
    assert len(kit.calls_of(ModelType.SOUND)) == 3

    upload_clip(pipeline, project_id, scene, "shot_01", 3.5)
    effects = effect_statuses(pipeline, project_id, scene)
    assert {effect: status.state for effect, status in effects.items()} == {
        "sfx_01": "done", "sfx_02": "stale", "sfx_03": "done",
    }
    assert "Shot 1's clip is 3.5s" in effects["sfx_02"].message
    # The effects don't wait for the video, so another take of it doesn't warn that they need making again.
    assert "sound_effect" not in {each.step for each in pipeline.dependents(project_id, scene, "video", shot="shot_01")}

    pipeline.select_take(project_id, scene, "video", 1, shot="shot_01")
    assert effect_statuses(pipeline, project_id, scene)["sfx_02"].state == "done"
    assert len(kit.calls_of(ModelType.SOUND)) == 3
    assert pipeline.slot(project_id, scene, "sound_effect", shot="shot_01", effect="sfx_02").selected == 1


def test_an_effect_refused_for_a_shorter_clip_is_done_again_once_it_fits(pipeline, project_id, scene, kit):
    move_shutter(pipeline, project_id, scene, 3.8)
    make_references(pipeline, project_id, scene)
    pipeline.run(project_id, scene, "keyframe", shot="shot_01")
    pipeline.run(project_id, scene, "video", shot="shot_01")
    pipeline.run(project_id, scene, "sound_effect")
    upload_clip(pipeline, project_id, scene, "shot_01", 3.5)

    with pytest.raises(StepFailedError, match=r"Shot 1's clip is 3\.5s"):
        pipeline.run(project_id, scene, "sound_effect", shot="shot_01", effect="sfx_02")

    status = effect_statuses(pipeline, project_id, scene)["sfx_02"]
    assert status.state == "stale" and "Shot 1's clip is 3.5s" in status.message
    assert (len(shutter(pipeline, project_id, scene).takes), shutter(pipeline, project_id, scene).error) == (1, None)

    pipeline.select_take(project_id, scene, "video", 1, shot="shot_01")
    status = effect_statuses(pipeline, project_id, scene)["sfx_02"]
    assert (status.state, status.message) == ("done", None)
    assert "sound_effect" not in {action.step for action in pipeline.next_actions(project_id, scene)}
    assert len(kit.calls_of(ModelType.SOUND)) == 3


def test_a_scene_run_makes_nothing_once_what_was_refused_fits_again(pipeline, queue, unwaiting_worker, project_id,
                                                                    scene, kit):
    move_shutter(pipeline, project_id, scene, 3.8)
    produce(pipeline, project_id, scene)
    upload_clip(pipeline, project_id, scene, "shot_01", 3.5)
    refused = queue.enqueue_run(project_id, scene, "run", step="sound_effect", shot="shot_01", effect="sfx_02")
    assert (unwaiting_worker.run_job().id, queue.get(refused.id).status) == (refused.id, "failed")
    assert "Shot 1's clip is 3.5s" in queue.get(refused.id).error
    pipeline.select_take(project_id, scene, "video", 1, shot="shot_01")
    calls = len(kit.calls)

    queue.enqueue_run(project_id, scene, "run_all")
    finished = unwaiting_worker.run_job()

    assert (finished.status, finished.progress, len(kit.calls)) == ("succeeded", [], calls)
    assert shutter(pipeline, project_id, scene).selected == 1


def test_a_refused_effect_thats_also_out_of_date_is_made_once_it_can_be(pipeline, project_id, scene, kit):
    pipeline.run(project_id, scene, "sound_effect")
    script = pipeline.script(project_id, scene)
    script.shots[0].sounds[1].description = "A shutter creaks"
    script.shots[0].sounds[1].start_seconds = 5.0
    pipeline.edit_script(project_id, scene, script)
    with pytest.raises(StepFailedError, match="Effect 2 starts at 5s"):
        pipeline.run(project_id, scene, "sound_effect")

    move_shutter(pipeline, project_id, scene, 2.0)
    status = effect_statuses(pipeline, project_id, scene)["sfx_02"]
    assert (status.state, status.message) == ("stale", None)
    assert [target.effect for target in pipeline.run(project_id, scene, "sound_effect")] == ["sfx_02"]
    assert len(kit.calls_of(ModelType.SOUND)) == 4
    assert effect_statuses(pipeline, project_id, scene)["sfx_02"].state == "done"


def plan_seconds(pipeline, project_id, scene, seconds, start):
    """Plan the first shot to last seconds, and its second effect (the shutter) to start at start."""
    script = pipeline.script(project_id, scene)
    script.shots[0].seconds = seconds
    script.shots[0].sounds[1].start_seconds = start
    pipeline.edit_script(project_id, scene, script)


def make_video(pipeline, project_id, scene):
    make_references(pipeline, project_id, scene)
    pipeline.run(project_id, scene, "keyframe", shot="shot_01")
    pipeline.run(project_id, scene, "video", shot="shot_01")


def test_an_effect_is_checked_against_the_longer_clip_its_shot_is_about_to_get(pipeline, project_id, scene, kit):
    make_video(pipeline, project_id, scene)
    pipeline.run(project_id, scene, "sound_effect")
    made = len(kit.calls_of(ModelType.SOUND))

    # The video in use, still 4 s, is out of date, and a run makes it again at 8 s, maybe beside its effects.
    plan_seconds(pipeline, project_id, scene, 8, 6.0)

    assert effect_statuses(pipeline, project_id, scene)["sfx_02"].state == "done"
    pipeline.run(project_id, scene, "sound_effect")
    assert len(kit.calls_of(ModelType.SOUND)) == made


def test_an_effect_past_the_shorter_clip_its_shot_is_about_to_get_isnt_paid_for(pipeline, project_id, scene, kit):
    plan_seconds(pipeline, project_id, scene, 8, 6.0)
    make_video(pipeline, project_id, scene)
    plan_seconds(pipeline, project_id, scene, 4, 6.0)

    with pytest.raises(StepFailedError, match="Effect 2 starts at 6s but Shot 1's clip is 4s"):
        pipeline.run(project_id, scene, "sound_effect", shot="shot_01", effect="sfx_02")
    assert kit.calls_of(ModelType.SOUND) == []


def edit_shutter(pipeline, project_id, scene, change):
    """Edit the shutter as the first shot's video take in use plays it."""
    take = pipeline.slot(project_id, scene, "video", shot="shot_01").selected
    pipeline.edit_scene(project_id, scene, Editing(shots={"shot_01": {take: ShotEdit(effects={"sfx_02": change})}}))


def test_an_effect_is_checked_where_the_video_takes_edit_moves_it(pipeline, project_id, scene, kit):
    move_shutter(pipeline, project_id, scene, 3.8)
    upload_clip(pipeline, project_id, scene, "shot_01", 3.5)
    assert "clip is 3.5s" in effect_statuses(pipeline, project_id, scene)["sfx_02"].message

    edit_shutter(pipeline, project_id, scene, EffectEdit(start_seconds=2))
    assert effect_statuses(pipeline, project_id, scene)["sfx_02"].message is None
    pipeline.run(project_id, scene, "sound_effect", shot="shot_01", effect="sfx_02")
    assert effect_statuses(pipeline, project_id, scene)["sfx_02"].state == "done"


@pytest.fixture
def silent_scene(pipeline, project_id, kit):
    """A scene with SOUNDY's effects whose first shot has no line, so its voice is never made."""
    script = json.loads(json.dumps(SOUNDY))
    script["shots"][0]["line"] = ""
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    number = pipeline.new_scene(project_id)
    pipeline.run(project_id, number, "script")
    return number


def test_an_effect_is_checked_against_the_clip_in_use_of_a_shot_without_a_line(pipeline, project_id, silent_scene, kit):
    move_shutter(pipeline, project_id, silent_scene, 3.8)
    upload_clip(pipeline, project_id, silent_scene, "shot_01", 3.5)
    with pytest.raises(StepFailedError, match=r"Effect 2 starts at 3\.8s but Shot 1's clip is 3\.5s"):
        pipeline.run(project_id, silent_scene, "sound_effect", shot="shot_01", effect="sfx_02")
    assert kit.calls_of(ModelType.SOUND) == []

    # Where the editor moves it, it fits.
    edit_shutter(pipeline, project_id, silent_scene, EffectEdit(start_seconds=2))
    pipeline.run(project_id, silent_scene, "sound_effect", shot="shot_01", effect="sfx_02")
    assert effect_statuses(pipeline, project_id, silent_scene)["sfx_02"].state == "done"


def test_an_effect_fits_a_longer_clip_of_a_shot_without_a_line(pipeline, project_id, silent_scene):
    move_shutter(pipeline, project_id, silent_scene, 5.0)
    upload_clip(pipeline, project_id, silent_scene, "shot_01", 6)
    pipeline.run(project_id, silent_scene, "sound_effect", shot="shot_01", effect="sfx_02")
    assert effect_statuses(pipeline, project_id, silent_scene)["sfx_02"].state == "done"


def test_a_scene_run_doesnt_make_an_effect_the_editor_removed_until_its_put_back(pipeline, project_id, scene, kit):
    make_video(pipeline, project_id, scene)
    edit_shutter(pipeline, project_id, scene, EffectEdit(removed=True))
    removed = effect_statuses(pipeline, project_id, scene)["sfx_02"]
    assert (removed.state, removed.message) == ("skipped", "Removed from the scene in the editor")

    pipeline.run_all(project_id, scene)
    assert "A shutter bangs" not in sound_requests(kit)
    assert pipeline.slot(project_id, scene, "assembly").selected is not None

    edit_shutter(pipeline, project_id, scene, EffectEdit())
    assert effect_statuses(pipeline, project_id, scene)["sfx_02"].state == "pending"


def test_a_removed_effect_that_was_made_stays_done_past_a_shorter_clip(pipeline, project_id, scene, kit):
    move_shutter(pipeline, project_id, scene, 3.8)
    pipeline.run(project_id, scene, "sound_effect", shot="shot_01", effect="sfx_02")
    upload_clip(pipeline, project_id, scene, "shot_01", 3.5)
    assert effect_statuses(pipeline, project_id, scene)["sfx_02"].state == "stale"

    edit_shutter(pipeline, project_id, scene, EffectEdit(removed=True))
    assert effect_statuses(pipeline, project_id, scene)["sfx_02"].state == "done"


@pytest.mark.parametrize(("step", "model_type"), [("video", ModelType.VIDEO), ("keyframe", ModelType.IMAGE)])
def test_an_effect_past_the_planned_clip_isnt_paid_for_when_a_run_would_replace_a_longer_one(
    pipeline, project_id, scene, kit, step, model_type
):
    move_shutter(pipeline, project_id, scene, 5.0)
    upload_clip(pipeline, project_id, scene, "shot_01", 6)
    assert effect_statuses(pipeline, project_id, scene)["sfx_02"].message is None

    def refuse(request):
        raise ProviderError("refused", "HTTP 400", "no")

    # The longer clip stays in use, but a scene run makes the shot's failed output, and so its video, again at 4 s.
    kit.handlers[model_type] = refuse
    with pytest.raises(StepFailedError):
        pipeline.redo(project_id, scene, step, shot="shot_01")

    with pytest.raises(StepFailedError, match="Effect 2 starts at 5s but Shot 1's clip is 4s"):
        pipeline.run(project_id, scene, "sound_effect", shot="shot_01", effect="sfx_02")
    assert kit.calls_of(ModelType.SOUND) == []


def test_effect_longer_than_the_model_allows_fails_before_calling_the_provider(pipeline, project_id, scene, kit):
    script = pipeline.script(project_id, scene)
    script.shots[1].sounds[0].duration_seconds = 12
    pipeline.edit_script(project_id, scene, script)

    with pytest.raises(StepFailedError, match="lasts 12s but kit/kit-sound makes at most 10s"):
        pipeline.run(project_id, scene, "sound_effect", shot="shot_02", effect="sfx_03")
    assert kit.calls_of(ModelType.SOUND) == []


def test_new_description_restales_only_that_effect_but_a_new_start_time_does_not(pipeline, project_id, scene, kit):
    pipeline.run(project_id, scene, "sound_effect")
    script = pipeline.script(project_id, scene)
    script.shots[0].sounds[0].description = "Close, loud thunder"
    script.shots[0].sounds[1].start_seconds = 3.0
    pipeline.edit_script(project_id, scene, script)

    effect_states = {s.target.effect: s.state for s in pipeline.status(project_id, scene) if s.step == "sound_effect"}
    assert effect_states == {"sfx_01": "stale", "sfx_02": "done", "sfx_03": "done"}


def test_one_effect_can_be_redone_and_its_takes_selected(pipeline, project_id, scene, kit):
    pipeline.run(project_id, scene, "sound_effect")
    pipeline.redo(project_id, scene, "sound_effect", shot="shot_01", effect="sfx_01")

    assert pipeline.slot(project_id, scene, "sound_effect", shot="shot_01", effect="sfx_01").selected == 2
    assert pipeline.slot(project_id, scene, "sound_effect", shot="shot_01", effect="sfx_02").selected == 1

    pipeline.select_take(project_id, scene, "sound_effect", 1, shot="shot_01", effect="sfx_01")
    assert pipeline.slot(project_id, scene, "sound_effect", shot="shot_01", effect="sfx_01").selected == 1


def test_running_one_shot_runs_only_its_effects(pipeline, project_id, scene, kit):
    targets = pipeline.run(project_id, scene, "sound_effect", shot="shot_02")
    assert [target.effect for target in targets] == ["sfx_03"]


@pytest.mark.parametrize(
    "kwargs, message",
    [
        ({"shot": "shot_01"}, "a shot and an effect are needed"),
        ({"shot": "shot_01", "effect": "sfx_09"}, "That sound effect isn't in Shot 1 any more"),
    ],
    ids=["missing-effect", "unknown-effect"],
)
def test_effect_targets_are_validated(pipeline, project_id, scene, kwargs, message):
    with pytest.raises(ValueError, match=message):
        pipeline.slot(project_id, scene, "sound_effect", **kwargs)


def test_effect_is_rejected_for_steps_that_are_not_per_effect(pipeline, project_id, scene):
    with pytest.raises(ValueError, match="isn't per sound effect"):
        pipeline.slot(project_id, scene, "voice", shot="shot_01", effect="sfx_01")


# Scene runs past what a step refuses: the shutter planned after its shot's clip ends, which refuses the effect and the
# subtitles, which caption it.

TOO_LATE = "Effect 2 starts at 5s but Shot 1's clip is 4s; move it or lengthen the shot"
SHUTTER_FAILED = f"Sound effects failed for scene 1, Shot 1, Effect 2: {TOO_LATE}"


@pytest.fixture
def late(pipeline, project_id, scene):
    """The scene with its shutter too late, and its reference images made, so a run can make everything else."""
    move_shutter(pipeline, project_id, scene, 5.0)
    make_references(pipeline, project_id, scene)
    return scene


def run_scene(queue, worker, project_id, scene):
    job = queue.enqueue_run(project_id, scene, "run_all")
    worker.run_once()
    return queue.get(job.id)


def unfinished(pipeline, project_id, scene):
    return {output: state for output, state in states(pipeline, project_id, scene).items()
            if state not in ("done", "skipped")}


def test_status_says_what_a_step_refuses_and_what_waits_for_it(pipeline, project_id, kit):
    late_script = dict(SOUNDY, shots=[dict(SOUNDY["shots"][0], sounds=[effect("Thunder", 0.5, 2.0),
                                                                       effect("A shutter bangs", 5.0, 1.0)])])
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(late_script)
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")

    def refusals():
        return {(status.step, status.target.effect): status.refusal
                for status in pipeline.status(project_id, scene) if status.refusal is not None}

    # Until the voice is made, the effect waits for that, whatever its plan says.
    assert refusals() == {}

    pipeline.run(project_id, scene, "voice")
    assert refusals() == {("sound_effect", "sfx_02"): TOO_LATE, ("subtitles", None): TOO_LATE}
    assembly = next(status for status in pipeline.status(project_id, scene) if status.step == "assembly")
    assert {action for action in assembly.waits_for if not action.target.is_asset} == {
        Action("sound_effect", Target.for_effect(scene, "shot_01", "sfx_02")),
        Action("subtitles", Target.for_scene(scene)),
    }
    assert {action.step for action in pipeline.next_actions(project_id, scene)} == {"sound_effect", "ambience"}

    move_shutter(pipeline, project_id, scene, 2.0)
    assert refusals() == {}


def test_a_scene_run_makes_everything_but_what_a_step_refuses(pipeline, queue, worker, project_id, late, kit):
    job = run_scene(queue, worker, project_id, late)

    assert (job.status, job.waiting) == ("failed", [])
    assert job.error == f"Everything else it could make is made, but {after_lead(SHUTTER_FAILED)} (and 1 more failed)"
    # The same in parts: the effect it left out, why in the effect's own words, the captions left out with it, and that
    # the rest is made.
    assert job.failure == {"step": "sound_effect", "scene": late, "shot": "shot_01", "effect": "sfx_02",
                           "reason": TOO_LATE, "more": 1, "rest_made": True}
    assert unfinished(pipeline, project_id, late) == {
        ("sound_effect", "sfx_02"): "pending", ("subtitles", None): "pending", ("assembly", None): "pending",
    }
    assert len(kit.calls_of(ModelType.VIDEO)) == 2
    # Never tried, so nothing was asked for it, and it isn't marked failed or counted as made.
    assert "A shutter bangs" not in sound_requests(kit)
    assert shutter(pipeline, project_id, late).error is None
    assert not [made for made in job.progress if made.get("effect") == "sfx_02" or made["step"] == "subtitles"]


def test_a_scene_run_makes_what_was_refused_once_it_fits(pipeline, queue, worker, project_id, late, kit):
    seen = []

    def move_it_during_the_first_video(request):
        if not seen:
            [job] = queue.for_project(project_id, ["running"])
            seen.append(job.waiting)
            move_shutter(pipeline, project_id, late, 2.0)
        return DEFAULT_OUTPUTS[ModelType.VIDEO](request)

    kit.handlers[ModelType.VIDEO] = move_it_during_the_first_video
    job = run_scene(queue, worker, project_id, late)

    # What's refused comes first, so it can be put right while the run goes on.
    assert seen[0][0] == {"step": "sound_effect", "scene": late, "shot": "shot_01", "effect": "sfx_02",
                          "reason": TOO_LATE}
    assert (job.status, job.error) == ("succeeded", None)
    assert unfinished(pipeline, project_id, late) == {}
    assert len(shutter(pipeline, project_id, late).takes) == 1


def test_a_scene_run_with_only_refused_outputs_left_fails_saying_why(pipeline, queue, worker, project_id, late, kit):
    run_scene(queue, worker, project_id, late)
    calls = len(kit.calls)

    job = run_scene(queue, worker, project_id, late)

    assert (job.status, job.error, job.progress) == ("failed", f"{SHUTTER_FAILED} (and 1 more failed)", [])
    assert len(kit.calls) == calls


def test_a_providers_failure_still_stops_a_scene_run(pipeline, queue, worker, project_id, late, kit):
    def busy(request):
        raise ProviderError("busy", "HTTP 503")

    kit.handlers[ModelType.IMAGE] = busy
    job = run_scene(queue, worker, project_id, late)

    assert job.status == "failed"
    # The failure's own error: what's refused isn't among what failed.
    assert job.error.startswith("Keyframe failed for scene 1, Shot 1: ")
    assert "more failed" not in job.error and TOO_LATE not in job.error
    assert (job.progress, kit.calls_of(ModelType.VIDEO), kit.calls_of(ModelType.SOUND)) == ([], [], [])


def test_a_cancelled_scene_run_with_a_refused_output_is_cancelled(pipeline, queue, worker, project_id, late, kit):
    def cancel(request):
        [job] = queue.for_project(project_id, ["running"])
        queue.request_cancel(job.id)
        return DEFAULT_OUTPUTS[ModelType.IMAGE](request)

    kit.handlers[ModelType.IMAGE] = cancel
    job = run_scene(queue, worker, project_id, late)

    assert (job.status, job.error, len(job.progress)) == ("cancelled", None, 1)


def test_a_scene_run_cancelled_with_only_refused_outputs_left_is_cancelled(pipeline, queue, unwaiting_worker,
                                                                           project_id, late, monkeypatch):
    job = queue.enqueue_run(project_id, late, "run_all")
    cancel_once_nothing_more_can_run(monkeypatch, pipeline, queue, job)

    finished = unwaiting_worker.run_job()

    # Not succeeded, since the shutter is left, and not failed naming it, since it was asked to stop.
    assert (finished.status, finished.cancel_requested, finished.error) == ("cancelled", True, None)
    assert unfinished(pipeline, project_id, late) == {
        ("sound_effect", "sfx_02"): "pending", ("subtitles", None): "pending", ("assembly", None): "pending",
    }


def test_running_a_scene_directly_makes_the_rest_then_says_what_is_refused(pipeline, project_id, late, kit):
    with pytest.raises(StepFailedError) as failed:
        pipeline.run_all(project_id, late)

    assert str(failed.value) == SHUTTER_FAILED
    assert set(states(pipeline, project_id, late, "video").values()) == {"done"}
    assert pipeline.next_actions(project_id, late) == []
    assert [refused.action.step for refused in pipeline.scene_work(project_id, late).refused] == [
        "sound_effect", "subtitles",
    ]


def test_a_scene_run_leaves_out_what_an_edit_makes_refused_as_its_about_to_start(pipeline, queue, unwaiting_worker,
                                                                                 project_id, scene, kit, monkeypatch):
    produce(pipeline, project_id, scene)
    script = pipeline.script(project_id, scene)
    for each_shot in script.shots:
        for each in each_shot.sounds:
            each.description += ", far away"
    pipeline.edit_script(project_id, scene, script)
    takes = {name: status.takes for name, status in effect_statuses(pipeline, project_id, scene).items()}
    readiness = pipeline.readiness

    def after_an_edit(*args, **kwargs):
        monkeypatch.setattr(pipeline, "readiness", readiness)
        move_effect(pipeline, project_id, scene, "sfx_01", 5.0)
        return readiness(*args, **kwargs)

    monkeypatch.setattr(pipeline, "readiness", after_an_edit)
    queue.enqueue_run(project_id, scene, "run_all")

    finished = unwaiting_worker.run_job()

    assert finished.status == "failed"
    assert finished.error.startswith(f"Everything else it could make is made, but {after_lead(late_error(1, 1))}")
    assert {name: status.takes - takes[name] for name, status in effect_statuses(pipeline, project_id, scene).items()} \
        == {"sfx_01": 0, "sfx_02": 1, "sfx_03": 1}


# Runs of the sound effects alone past what the step refuses, which wait for nothing else.


def late_error(shot_number, effect_number):
    return (f"Sound effects failed for scene 1, Shot {shot_number}, Effect {effect_number}: Effect {effect_number} "
            f"starts at 5s but Shot {shot_number}'s clip is 4s; move it or lengthen the shot")


def run_effects(queue, worker, project_id, scene, action="run", **only):
    """A job of the sound effects, or of one, run to its end."""
    queue.enqueue_run(project_id, scene, action, step="sound_effect", **only)
    return worker.run_job()


def effects_done(job):
    return [made["effect"] for made in job.progress]


@pytest.mark.parametrize(("late_effect", "error"), [
    ("sfx_01", late_error(1, 1)), ("sfx_02", late_error(1, 2)), ("sfx_03", late_error(2, 1)),
], ids=["first", "middle", "last"])
def test_a_run_of_every_effect_makes_all_but_the_refused_one(pipeline, queue, unwaiting_worker, project_id, scene, kit,
                                                             late_effect, error):
    move_effect(pipeline, project_id, scene, late_effect, 5.0)

    job = run_effects(queue, unwaiting_worker, project_id, scene)

    assert (job.status, job.waiting) == ("failed", [])
    assert job.error == f"Everything else it could make is made, but {after_lead(error)}"
    others = [each for each in ("sfx_01", "sfx_02", "sfx_03") if each != late_effect]
    assert effects_done(job) == others
    assert len(kit.calls_of(ModelType.SOUND)) == 2
    # Never tried, so it's as it was.
    status = effect_statuses(pipeline, project_id, scene)[late_effect]
    assert (status.state, status.takes) == ("pending", 0)


def test_a_run_of_effects_that_are_all_refused_makes_nothing_and_says_why(pipeline, queue, unwaiting_worker,
                                                                          project_id, scene, kit):
    for each in ("sfx_01", "sfx_02", "sfx_03"):
        move_effect(pipeline, project_id, scene, each, 5.0)

    job = run_effects(queue, unwaiting_worker, project_id, scene)

    assert (job.status, job.error, job.progress) == ("failed", f"{late_error(1, 1)} (and 2 more failed)", [])
    assert kit.calls_of(ModelType.SOUND) == []


def test_a_run_of_every_effect_leaves_out_a_refused_one_and_one_whose_voice_isnt_made(
    pipeline, queue, unwaiting_worker, project_id, kit
):
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(SOUNDY)
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    pipeline.run(project_id, scene, "voice", shot="shot_01")
    move_effect(pipeline, project_id, scene, "sfx_01", 5.0)

    job = run_effects(queue, unwaiting_worker, project_id, scene)

    assert (job.status, job.error) == (
        "failed", f"Everything else it could make is made, but {after_lead(late_error(1, 1))} (and 1 more failed)"
    )
    assert effects_done(job) == ["sfx_02"]
    assert len(kit.calls_of(ModelType.SOUND)) == 1


def test_a_redo_of_every_effect_leaves_the_refused_one_its_take(pipeline, queue, unwaiting_worker, project_id, scene):
    pipeline.run(project_id, scene, "sound_effect")
    move_shutter(pipeline, project_id, scene, 5.0)

    job = run_effects(queue, unwaiting_worker, project_id, scene, "redo")

    assert (job.status, job.error) == (
        "failed", f"Everything else it could make is made, but {after_lead(SHUTTER_FAILED)}"
    )
    assert {name: (status.takes, status.selected)
            for name, status in effect_statuses(pipeline, project_id, scene).items()} == {
        "sfx_01": (2, 2), "sfx_02": (1, 1), "sfx_03": (2, 2),
    }


def test_a_run_of_every_effect_makes_a_refused_one_once_it_fits(pipeline, queue, unwaiting_worker, project_id, scene,
                                                                kit):
    move_effect(pipeline, project_id, scene, "sfx_01", 5.0)
    seen = []

    def move_it_during_the_first_call(request):
        if not seen:
            [job] = queue.for_project(project_id, ["running"])
            seen.append(job.waiting)
            move_effect(pipeline, project_id, scene, "sfx_01", 0.5)
        return DEFAULT_OUTPUTS[ModelType.SOUND](request)

    kit.handlers[ModelType.SOUND] = move_it_during_the_first_call
    job = run_effects(queue, unwaiting_worker, project_id, scene)

    # What's refused comes first, so it can be put right while the others are made.
    [refused, other] = seen[0]
    assert refused == {"step": "sound_effect", "scene": scene, "shot": "shot_01", "effect": "sfx_01",
                       "reason": "Effect 1 starts at 5s but Shot 1's clip is 4s; move it or lengthen the shot"}
    assert (other["effect"], other["reason"]) == ("sfx_03", "Waits for this worker, which runs 1 at a time")
    assert (job.status, job.error, sorted(effects_done(job))) == ("succeeded", None, ["sfx_01", "sfx_02", "sfx_03"])


def test_a_providers_failure_stops_a_run_of_every_effect_and_is_all_it_tells(pipeline, queue, unwaiting_worker,
                                                                             project_id, scene, kit):
    move_effect(pipeline, project_id, scene, "sfx_01", 5.0)

    def busy(request):
        raise ProviderError("busy", "HTTP 503")

    kit.handlers[ModelType.SOUND] = busy
    job = run_effects(queue, unwaiting_worker, project_id, scene)

    assert (job.status, job.progress) == ("failed", [])
    assert job.error.startswith("Sound effects failed for scene 1, Shot 1, Effect 2: ")
    assert "more failed" not in job.error and "starts at" not in job.error
    assert len(kit.calls_of(ModelType.SOUND)) == 1


@pytest.mark.parametrize("action", ["run", "redo"])
def test_a_job_of_one_refused_effect_fails_saying_only_why(pipeline, queue, unwaiting_worker, project_id, scene, kit,
                                                           action):
    move_shutter(pipeline, project_id, scene, 5.0)

    job = run_effects(queue, unwaiting_worker, project_id, scene, action, shot="shot_01", effect="sfx_02")

    assert (job.status, job.error, job.progress) == ("failed", SHUTTER_FAILED, [])
    assert (kit.calls_of(ModelType.SOUND), shutter(pipeline, project_id, scene).error) == ([], None)


@pytest.mark.parametrize(("during", "made"), [(1, ["sfx_01"]), (2, ["sfx_01", "sfx_03"])],
                         ids=["the first", "the last it can make"])
def test_a_cancelled_run_of_every_effect_with_a_refused_one_is_cancelled(pipeline, queue, unwaiting_worker, project_id,
                                                                         scene, kit, during, made):
    move_shutter(pipeline, project_id, scene, 5.0)

    def cancel(request):
        if len(kit.calls_of(ModelType.SOUND)) == during:
            [job] = queue.for_project(project_id, ["running"])
            queue.request_cancel(job.id)
        return DEFAULT_OUTPUTS[ModelType.SOUND](request)

    kit.handlers[ModelType.SOUND] = cancel
    job = run_effects(queue, unwaiting_worker, project_id, scene)

    # The refused shutter is left either way, so it's never succeeded, nor failed naming it.
    assert (job.status, job.error, effects_done(job)) == ("cancelled", None, made)


def test_a_run_with_a_refused_effect_still_waits_out_a_rate_limit(pipeline, queue, clock, project_id, scene, kit):
    move_shutter(pipeline, project_id, scene, 5.0)
    refusals = [rate_limited()]

    def refuse_the_first(request):
        if refusals:
            raise refusals.pop()
        return DEFAULT_OUTPUTS[ModelType.SOUND](request)

    kit.handlers[ModelType.SOUND] = refuse_the_first
    worker = ClockedWorker(pipeline, queue, clock, limits={"models": {"kit/kit-sound": 1}})

    def for_10_seconds():
        assert clock.now < 10, "The job still waits once the rate limit is over"

    worker.while_waiting = for_10_seconds
    job = run_effects(queue, worker, project_id, scene)

    assert clock.now == 10
    assert (job.status, effects_done(job)) == ("failed", ["sfx_01", "sfx_03"])
    assert job.error == f"Everything else it could make is made, but {after_lead(SHUTTER_FAILED)}"


# Ambience


def test_ambience_is_a_loop_as_long_as_the_scene(pipeline, project_id, scene, kit):
    pipeline.run(project_id, scene, "ambience")

    [request] = kit.calls_of(ModelType.SOUND)
    assert (request.duration_seconds, request.loop) == (8, True)
    assert request.prompt.startswith("Heavy rain on a stone square")


def test_ambience_is_capped_at_the_models_longest_clip(pipeline, project_id, kit):
    three_shots = dict(SOUNDY, shots=SOUNDY["shots"] + [shot("Lightning", line="Run.")])
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(three_shots)
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    pipeline.run(project_id, scene, "voice")

    pipeline.run(project_id, scene, "ambience")

    [request] = kit.calls_of(ModelType.SOUND)
    assert request.duration_seconds == 10


def test_ambience_is_skipped_when_the_script_has_none(pipeline, project_id, kit):
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    pipeline.run(project_id, scene, "voice")
    pipeline.run(project_id, scene, "ambience")

    assert states(pipeline, project_id, scene, "ambience") == {("ambience", None): "skipped"}
    assert kit.calls_of(ModelType.SOUND) == []


def test_ambience_waits_for_every_voice(pipeline, project_id, kit):
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(SOUNDY)
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    pipeline.run(project_id, scene, "voice", shot="shot_01")
    with pytest.raises(StepNotReadyError):
        pipeline.run(project_id, scene, "ambience")


# Music length


def test_music_longer_than_the_model_allows_fails_clearly(pipeline, project_id, store, kit):
    store.add_model(Model("kit", "kit-music-short", ModelType.MUSIC, max_seconds=5))
    pipeline.set_model(project_id, "music", "kit", "kit-music-short")
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(music_needed=True))
    kit.handlers[ModelType.SPEECH] = lambda request: AudioOutput(b"speech", 3.0)
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    pipeline.run(project_id, scene, "voice")

    with pytest.raises(StepFailedError, match="The scene is 8s but kit/kit-music-short makes at most 5s"):
        pipeline.run(project_id, scene, "music")
    assert kit.calls_of(ModelType.MUSIC) == []
