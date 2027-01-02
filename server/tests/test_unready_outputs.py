"""Runs of a step where some outputs aren't ready and nothing is on its way to make them so: the job leaves those out,
makes the rest, then ends failed, naming them (server/production/worker.py)."""

import json

import pytest
from conftest import (
    DEFAULT_OUTPUTS,
    ClockedWorker,
    after_lead,
    make_references,
    produce,
    rate_limited,
    script_dict,
    shot,
)

from server.clients.errors import ProviderError
from server.constants.ai_platforms import ModelType

LEAD = "Everything else it could make is made, but "


def not_ready(number, state="not made yet"):
    """What a job says of a keyframe that waits for the hero's image."""
    return f"Keyframe can't run yet: scene 1, Shot {number} waits on reference images for character Hero ({state})"


def waits_on_the_hero(scene, number, **how):
    """A job's failure in parts for a keyframe that waits for the hero's image: the reason is the output's own, which
    doesn't name it."""
    return {"step": "keyframe", "scene": scene, "shot": f"shot_0{number}",
            "reason": "Waits on reference images for character Hero (not made yet)", **how}


def write_script(pipeline, project_id, kit, hero_in):
    """A scene of three shots in the town, of which those numbered in hero_in show the hero."""
    shots = [shot(visual, characters=["hero"] if number in hero_in else [], location="town")
             for number, visual in enumerate(("The empty square", "A door opens", "Dust settles"), start=1)]
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(shots=shots))
    number = pipeline.new_scene(project_id)
    pipeline.run(project_id, number, "script")
    return number


@pytest.fixture
def scene(pipeline, project_id, kit):
    """A scene whose second shot alone shows the hero, with the town's image made and the hero's not."""
    number = write_script(pipeline, project_id, kit, hero_in=[2])
    pipeline.generate_asset(project_id, "location", "town")
    kit.calls.clear()
    return number


def run_keyframes(queue, worker, project_id, scene, action="run", **only):
    """A job of the keyframes, or of one, run to its end."""
    queue.enqueue_run(project_id, scene, action, step="keyframe", **only)
    return worker.run_job()


def keyframe_takes(pipeline, project_id, scene):
    return [status.takes for status in pipeline.status(project_id, scene) if status.step == "keyframe"]


def shots_done(job):
    return [made["shot"] for made in job.progress]


def test_a_run_of_every_keyframe_makes_all_but_the_one_not_ready(pipeline, queue, unwaiting_worker, project_id, scene):
    job = run_keyframes(queue, unwaiting_worker, project_id, scene)

    assert (job.status, job.error, job.waiting) == ("failed", LEAD + after_lead(not_ready(2)), [])
    assert job.failure == waits_on_the_hero(scene, 2, more=0, rest_made=True)
    assert shots_done(job) == ["shot_01", "shot_03"]
    assert keyframe_takes(pipeline, project_id, scene) == [1, 0, 1]
    # Never tried, so it's as it was.
    [left_out] = [status for status in pipeline.status(project_id, scene)
                  if status.step == "keyframe" and status.target.shot == "shot_02"]
    assert left_out.state == "pending"
    assert pipeline.slot(project_id, scene, "keyframe", shot="shot_02").error is None


def test_a_run_with_nothing_ready_makes_nothing_and_says_why(pipeline, queue, unwaiting_worker, project_id, kit):
    scene = write_script(pipeline, project_id, kit, hero_in=[1, 2, 3])
    pipeline.generate_asset(project_id, "location", "town")
    kit.calls.clear()

    job = run_keyframes(queue, unwaiting_worker, project_id, scene)

    assert (job.status, job.error, job.progress) == ("failed", f"{not_ready(1)} (and 2 more failed)", [])
    assert job.failure == waits_on_the_hero(scene, 1, more=2, rest_made=False)
    assert kit.calls == []


def test_a_redo_of_every_keyframe_leaves_the_one_not_ready_its_take(pipeline, queue, unwaiting_worker, project_id,
                                                                    scene):
    produce(pipeline, project_id, scene)
    pipeline.update_character(project_id, "hero", description="A young traveller")

    job = run_keyframes(queue, unwaiting_worker, project_id, scene, "redo")

    assert (job.status, job.error) == ("failed", LEAD + after_lead(not_ready(2, "out of date")))
    assert keyframe_takes(pipeline, project_id, scene) == [2, 1, 2]


@pytest.mark.parametrize("action", ["run", "redo"])
def test_a_job_of_one_output_not_ready_fails_saying_only_why(queue, unwaiting_worker, project_id, scene, kit, action):
    job = run_keyframes(queue, unwaiting_worker, project_id, scene, action, shot="shot_02")

    assert (job.status, job.error, job.progress) == ("failed", not_ready(2), [])
    assert job.failure == waits_on_the_hero(scene, 2, more=0, rest_made=False)
    assert kit.calls == []


def test_a_run_makes_an_output_that_becomes_ready_meanwhile(pipeline, queue, unwaiting_worker, project_id, scene, kit):
    seen = []

    def make_the_heros_image_first(request):
        # Only during the first keyframe, since this makes an image itself.
        del kit.handlers[ModelType.IMAGE]
        [job] = queue.for_project(project_id, ["running"])
        seen.extend(job.waiting)
        pipeline.generate_asset(project_id, "character", "hero")
        return DEFAULT_OUTPUTS[ModelType.IMAGE](request)

    kit.handlers[ModelType.IMAGE] = make_the_heros_image_first
    job = run_keyframes(queue, unwaiting_worker, project_id, scene)

    # What it can't make comes first, so it can be put right while the others are made.
    assert seen == [
        {"step": "keyframe", "scene": scene, "shot": "shot_02",
         "reason": "Waits on reference images for character Hero (not made yet)"},
        {"step": "keyframe", "scene": scene, "shot": "shot_03",
         "reason": "Waits for this worker, which runs 1 at a time"},
    ]
    assert (job.status, job.error) == ("succeeded", None)
    assert keyframe_takes(pipeline, project_id, scene) == [1, 1, 1]


def test_a_redo_of_every_lip_sync_leaves_out_one_whose_speaker_is_to_be_marked_again(pipeline, queue, unwaiting_worker,
                                                                                     project_id, kit):
    shots = [shot(visual, characters=["hero"], location="town", line=line, speaker="hero", line_kind="dialogue")
             for visual, line in (("The hero looks up", "I'm home."), ("The hero sits", "At last."))]
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(shots=shots))
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene, marked=True)
    pipeline.redo(project_id, scene, "keyframe", shot="shot_02")
    pipeline.run(project_id, scene, "video", shot="shot_02")
    queue.enqueue_run(project_id, scene, "redo", step="lipsync")

    job = unwaiting_worker.run_job()

    assert (job.status, job.error) == (
        "failed",
        f"{LEAD}lip sync can't run yet: scene 1, Shot 2: The speaker's face was marked on keyframe take 1, and take 2 "
        "is in use; mark it again, or clear the mark to have lip sync find them",
    )
    takes = [len(pipeline.slot(project_id, scene, "lipsync", shot=each).takes) for each in ("shot_01", "shot_02")]
    assert takes == [2, 1]


def test_a_run_with_an_output_not_ready_still_waits_out_a_rate_limit(queue, pipeline, clock, project_id, scene, kit):
    refusals = [rate_limited()]

    def refuse_the_first(request):
        if refusals:
            raise refusals.pop()
        return DEFAULT_OUTPUTS[ModelType.IMAGE](request)

    kit.handlers[ModelType.IMAGE] = refuse_the_first
    worker = ClockedWorker(pipeline, queue, clock)

    def for_10_seconds():
        assert clock.now < 10, "The job still waits once the rate limit is over"

    worker.while_waiting = for_10_seconds
    job = run_keyframes(queue, worker, project_id, scene)

    assert clock.now == 10
    assert (job.status, job.error) == ("failed", LEAD + after_lead(not_ready(2)))
    assert shots_done(job) == ["shot_01", "shot_03"]


def test_a_providers_failure_stops_the_run_and_is_all_it_tells(queue, unwaiting_worker, project_id, scene, kit):
    def busy(request):
        raise ProviderError("busy", "HTTP 503", provider="Kit")

    kit.handlers[ModelType.IMAGE] = busy
    job = run_keyframes(queue, unwaiting_worker, project_id, scene)

    assert (job.status, job.progress) == ("failed", [])
    assert job.error == ("Keyframe failed for scene 1, Shot 1: Kit is busy or can't be reached right now. Try again in "
                         "a few minutes.")
    assert len(kit.calls_of(ModelType.IMAGE)) == 1


def test_a_scene_run_leaves_out_what_an_edit_makes_unready_as_its_about_to_start(pipeline, queue, unwaiting_worker,
                                                                                 project_id, scene, monkeypatch):
    make_references(pipeline, project_id, scene)
    readiness = pipeline.readiness

    def after_an_edit(*args, **kwargs):
        monkeypatch.setattr(pipeline, "readiness", readiness)
        pipeline.update_character(project_id, "hero", description="A young traveller")
        return readiness(*args, **kwargs)

    monkeypatch.setattr(pipeline, "readiness", after_an_edit)
    queue.enqueue_run(project_id, scene, "run_all")

    job = unwaiting_worker.run_job()

    # It's to make what can run, so it doesn't say what it left.
    assert (job.status, job.error) == ("succeeded", None)
    assert keyframe_takes(pipeline, project_id, scene) == [1, 0, 1]
