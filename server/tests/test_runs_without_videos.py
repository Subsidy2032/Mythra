"""A scene run that leaves out the shots' videos, and what's made from them: it makes the rest of the scene, which is
then watched without its videos before they're paid for, and a run after it makes only what's left."""

import json

import pytest
from conftest import DEFAULT_OUTPUTS, kit_video, make_references, produce, script_dict, shot, states
from test_concurrent_generations import make_worker, run_until_idle

from server.clients.payloads import VideoInput
from server.constants.ai_platforms import ModelType
from server.production.steps.registry import from_picture

FROM_PICTURE = ("assembly", "film", "film_subtitles", "lipsync", "subtitles", "video")
# What a scene has of those: the whole film's are the project's.
LATER = ("video", "lipsync", "subtitles", "assembly")
BEFORE = ("voice", "keyframe", "end_frame", "sound_effect", "ambience", "music")


def effect(start: float) -> dict:
    return {"description": "A bell", "start_seconds": start, "duration_seconds": 1.0}


def shots(bell: float = 1.0) -> list[dict]:
    return [
        shot("The square", characters=["hero"], location="town", seconds=4, sounds=[effect(bell)],
             last_frame="The square, empty"),
        shot("The hero looks up", characters=["hero"], location="town", line="I'm home.", speaker="hero",
             line_kind="dialogue", seconds=4),
    ]


def write(pipeline, project_id, kit, *each_shot, **script) -> int:
    """A scene whose script is written, and whose reference images are made."""
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(list(each_shot), **script))
    number = pipeline.new_scene(project_id)
    pipeline.run(project_id, number, "script")
    make_references(pipeline, project_id, number)
    kit.calls.clear()
    return number


def full_script(pipeline, project_id, kit, **options) -> int:
    return write(pipeline, project_id, kit, *shots(**options), music_needed=True, ambience="Wind")


@pytest.fixture
def scene(pipeline, project_id, kit):
    return full_script(pipeline, project_id, kit)


def run_without_videos(queue, worker, project_id, scene):
    queue.enqueue_run(project_id, scene, "run_all", without_picture=True)
    return worker.run_job()


def made(job) -> list[str]:
    """The steps of what a job made, each once, in the order it made them."""
    return list(dict.fromkeys(each["step"] for each in job.progress))


def takes(pipeline, project_id, scene) -> dict[str, list[int]]:
    """How many takes each of the scene's outputs has, by step."""
    found: dict[str, list[int]] = {}
    for status in pipeline.status(project_id, scene):
        found.setdefault(status.step, []).append(status.takes)
    return found


def no_videos(kit) -> bool:
    return not kit.calls_of(ModelType.VIDEO) and not kit.calls_of(ModelType.LIPSYNC)


def test_the_steps_left_out_are_the_videos_and_all_that_is_made_from_them():
    assert from_picture() == FROM_PICTURE


@pytest.mark.parametrize("options", [
    {}, {"staging": "three_d"}, {"lines": "video", "effects": "video", "ambience": "video"},
])
def test_nothing_else_a_scene_makes_is_made_from_a_video(pipeline, project_id, scene, options):
    """A step that's affected by a video, or by what's made from one, and doesn't say so in its REQUIRES, would be made
    by a run without the videos, and again after them."""
    pipeline.set_workflow(project_id, "film", options)
    ctx = pipeline._context(project_id, scene)

    others = [step for step in ctx.workflow.steps if step.NAME not in from_picture()]
    behind = {(step.NAME, name) for step in others for target in step.targets(ctx)
              for name, _ in step.affected_by(ctx, target)}

    assert {name for _, name in behind}.isdisjoint(from_picture())


def test_a_run_without_the_videos_makes_the_rest_of_the_scene(pipeline, queue, unwaiting_worker, project_id, scene,
                                                              kit):
    job = run_without_videos(queue, unwaiting_worker, project_id, scene)

    assert (job.status, job.error, job.waiting) == ("succeeded", None, [])
    assert made(job) == list(BEFORE)
    assert no_videos(kit)
    count = takes(pipeline, project_id, scene)
    assert {step: sum(count[step]) for step in LATER} == dict.fromkeys(LATER, 0)
    assert {state for (step, _), state in states(pipeline, project_id, scene).items() if step in BEFORE} <= {
        "done", "skipped",
    }


def test_the_run_after_it_makes_only_what_it_left_out(pipeline, queue, unwaiting_worker, project_id, scene, kit):
    run_without_videos(queue, unwaiting_worker, project_id, scene)
    kit.calls.clear()

    queue.enqueue_run(project_id, scene, "run_all")
    job = unwaiting_worker.run_job()

    assert (job.status, job.error) == ("succeeded", None)
    assert made(job) == list(LATER)
    # Nothing is paid for a second time.
    assert {model_type for model_type, _ in kit.calls} == {ModelType.VIDEO, ModelType.LIPSYNC}
    assert set(states(pipeline, project_id, scene).values()) <= {"done", "skipped"}


def test_it_leaves_out_the_videos_of_a_script_it_writes_itself(pipeline, queue, unwaiting_worker, project_id, scene,
                                                               kit):
    # Everything the script shows has its images already, so nothing else holds its videos back.
    script = script_dict(shots(), new_characters=[], new_locations=[])
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    unwritten = pipeline.new_scene(project_id)

    job = run_without_videos(queue, unwaiting_worker, project_id, unwritten)

    assert (job.status, job.error) == ("succeeded", None)
    assert made(job) == ["script", "voice", "keyframe", "end_frame", "sound_effect"]
    assert no_videos(kit)


def test_a_video_that_cant_be_made_doesnt_fail_it(pipeline, queue, unwaiting_worker, project_id, scene, kit):
    # That model makes only 16:9.
    pipeline.update_project(project_id, aspect_ratio="1:1")
    make_references(pipeline, project_id, scene)
    pipeline.set_model(project_id, "video", "kit", "kit-video-basic")

    job = run_without_videos(queue, unwaiting_worker, project_id, scene)
    assert (job.status, job.error, made(job)) == ("succeeded", None, list(BEFORE))

    queue.enqueue_run(project_id, scene, "run_all")
    plain = unwaiting_worker.run_job()
    assert (plain.status, plain.failure["step"]) == ("failed", "video")


def test_a_sound_effect_that_cant_be_made_still_fails_it(pipeline, queue, unwaiting_worker, project_id, kit):
    scene = full_script(pipeline, project_id, kit, bell=9.0)

    job = run_without_videos(queue, unwaiting_worker, project_id, scene)

    assert job.status == "failed"
    # Only the effect: not the captions, which it would hold back too.
    assert (job.failure["step"], job.failure["more"], job.failure["rest_made"]) == ("sound_effect", 0, True)
    assert made(job) == [step for step in BEFORE if step != "sound_effect"]
    assert no_videos(kit)


@pytest.mark.parametrize("then", [("run", "video"), ("run_all", None)])
def test_a_job_queued_behind_it_makes_the_videos(live_pipeline, live_queue, live_project, kit, then):
    scene = full_script(live_pipeline, live_project, kit)
    first = live_queue.enqueue_run(live_project, scene, "run_all", without_picture=True)
    kind, step = then
    second = live_queue.enqueue_run(live_project, scene, kind, step=step)

    run_until_idle(make_worker(live_pipeline, live_queue), live_queue, live_project)

    first, second = live_queue.get(first.id), live_queue.get(second.id)
    assert [(job.status, job.error) for job in (first, second)] == [("succeeded", None)] * 2
    assert set(made(first)).isdisjoint(LATER)
    assert len([each for each in second.progress if each["step"] == "video"]) == 2
    # Each output is made once, by one or the other.
    assert max(max(count) for count in takes(live_pipeline, live_project, scene).values()) == 1


def test_a_job_queued_before_it_makes_the_videos_it_was_asked_for(live_pipeline, live_queue, live_project, kit):
    scene = full_script(live_pipeline, live_project, kit)
    for step in ("voice", "keyframe", "end_frame"):
        live_pipeline.run(live_project, scene, step)
    videos = live_queue.enqueue_run(live_project, scene, "run", step="video")
    job = live_queue.enqueue_run(live_project, scene, "run_all", without_picture=True)

    run_until_idle(make_worker(live_pipeline, live_queue), live_queue, live_project)

    videos, job = live_queue.get(videos.id), live_queue.get(job.id)
    assert [(each.status, each.error) for each in (videos, job)] == [("succeeded", None)] * 2
    assert made(videos) == ["video"]
    assert sorted(made(job)) == ["ambience", "music", "sound_effect"]
    assert len(kit.calls_of(ModelType.VIDEO)) == 2


def test_options_picked_while_its_queued_dont_change_what_it_leaves_out(pipeline, queue, unwaiting_worker, project_id,
                                                                        kit):
    """Its project's videos speak the lines as it's queued, so it has no lip sync, and its lines are voiced as it runs:
    then a video the user uploaded could be lip-synced at once."""
    pipeline.set_workflow(project_id, "film", {"lines": "video"})
    scene = full_script(pipeline, project_id, kit)
    pipeline.run(project_id, scene, "keyframe")
    clip = kit_video(VideoInput(prompt="The hero", aspect_ratio="16:9", duration_seconds=4))
    pipeline.upload(project_id, scene, "video", clip, shot="shot_02")
    queue.enqueue_run(project_id, scene, "run_all", without_picture=True)
    pipeline.set_workflow(project_id, "film", {})

    job = unwaiting_worker.run_job()

    assert (job.status, job.error) == ("succeeded", None)
    assert made(job) == [step for step in BEFORE if step != "keyframe"]
    assert no_videos(kit)
    queue.enqueue_run(project_id, scene, "run_all")
    assert "lipsync" in made(unwaiting_worker.run_job())


@pytest.mark.parametrize(("workflow", "options", "keyframe", "steps"), [
    # A shot without a keyframe goes straight to its video once its line is voiced.
    ("film", {"keyframes": "optional"}, False, ["voice"]),
    ("film", {"lines": "video", "effects": "video", "ambience": "video"}, True, ["keyframe"]),
    ("clip", {"sound": "video", "keyframes": "optional"}, False, []),
])
def test_it_leaves_out_the_videos_whatever_the_workflow(pipeline, queue, unwaiting_worker, project_id, kit, workflow,
                                                        options, keyframe, steps):
    pipeline.set_workflow(project_id, workflow, options)
    scene = write(pipeline, project_id, kit, shot("The hero runs", characters=["hero"], location="town",
                                                  line="I'm home.", speaker="hero", line_kind="dialogue",
                                                  keyframe=keyframe))

    job = run_without_videos(queue, unwaiting_worker, project_id, scene)

    assert (job.status, job.error, made(job)) == ("succeeded", None, steps)
    assert no_videos(kit)


def test_asked_to_stop_while_it_makes_its_last_output_it_succeeds(pipeline, queue, unwaiting_worker, project_id,
                                                                  scene, kit):
    """What it was told to leave out isn't something the cancel left unmade."""
    job = queue.enqueue_run(project_id, scene, "run_all", without_picture=True)

    def stop_during_the_music(request):
        queue.request_cancel(job.id)
        return DEFAULT_OUTPUTS[ModelType.MUSIC](request)

    kit.handlers[ModelType.MUSIC] = stop_during_the_music

    finished = unwaiting_worker.run_job()

    assert (finished.status, finished.cancel_requested) == ("succeeded", True)
    assert made(finished) == list(BEFORE)


def test_out_of_date_videos_are_left_as_they_are(pipeline, queue, unwaiting_worker, project_id, scene, kit):
    """The scene is finished, and then a line and a keyframe's picture change: a run without the videos makes the voice
    and the keyframe again, and touches neither the clips nor the captions and the scene made from them."""
    produce(pipeline, project_id, scene)
    before = {step: takes(pipeline, project_id, scene)[step] for step in LATER}
    script = pipeline.script(project_id, scene)
    script.shots[0].visual = "The square at dusk"
    script.shots[1].line = "I'm home at last."
    pipeline.edit_script(project_id, scene, script)
    kit.calls.clear()

    job = run_without_videos(queue, unwaiting_worker, project_id, scene)

    assert (job.status, job.error) == ("succeeded", None)
    assert made(job)[:2] == ["voice", "keyframe"]
    assert set(made(job)).isdisjoint(LATER)
    assert no_videos(kit)
    assert {step: takes(pipeline, project_id, scene)[step] for step in LATER} == before
