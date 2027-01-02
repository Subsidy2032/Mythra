"""Generations running side by side: saving one output, what the queue lets start, and workers running several.

Tests where a worker runs generations in threads use their own committed sessions (live_*): the usual test sessions
share one connection, which threads can't. Their handlers wait on events and barriers with timeouts, so a test
shows that generations overlap, or don't, without depending on timing.
"""

import itertools
import json
import threading
import time
from datetime import UTC, timedelta

import pytest
from conftest import (
    DEFAULT_OUTPUTS,
    UnwaitingWorker,
    kit_mp3,
    kit_png,
    kit_project,
    make_references,
    produce,
    script_dict,
    states,
    stop_after_the_look,
)
from sqlalchemy import func, select, update

from server.clients.errors import ProviderError
from server.clients.payloads import AudioOutput
from server.constants.ai_platforms import Model, ModelType
from server.db.tables import JobRow, LimitUseRow
from server.production import jobs as jobs_module
from server.production.context import StepContext
from server.production.jobs import (
    STALE_AFTER,
    CancelRequestedError,
    DailyLimitError,
    JobFinishedError,
    ProjectBusyError,
)
from server.production.limits import Limit, Limits
from server.production.models import Script, Slot
from server.production.pipeline import STEPS_BY_NAME
from server.production.store import ConcurrentEditError
from server.production.target import Action, Target
from server.production.worker import Worker

# How long a handler waits for another generation before the test counts it as not overlapping.
WAIT_SECONDS = 10

SHOT_1, SHOT_2 = Target.for_shot(1, "shot_01"), Target.for_shot(1, "shot_02")
VOICE_1, VOICE_2 = Action("voice", SHOT_1), Action("voice", SHOT_2)
SCRIPT = Action("script", Target.for_scene(1))


def scripted_scene(pipeline, project_id) -> int:
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    return scene


# Saving one output


def voice_take(store, project_id, scene_state, target):
    slot = scene_state.slots.setdefault(target.slot_key("voice"), Slot())
    store.add_take(project_id, "voice", target, slot, data=b"line", extension=".mp3", input_hash="hash")
    return slot


def test_saving_one_output_leaves_the_others_as_they_are(pipeline, store, project_id):
    scene = scripted_scene(pipeline, project_id)
    # Two copies loaded before either saves, as two runs on one scene load it.
    first, second = store.load_scene(project_id, scene), store.load_scene(project_id, scene)

    store.save_slot(project_id, "voice", SHOT_1, voice_take(store, project_id, first, SHOT_1))
    store.save_slot(project_id, "voice", SHOT_2, voice_take(store, project_id, second, SHOT_2))

    saved = store.load_scene(project_id, scene)
    assert [saved.slots[target.slot_key("voice")].selected for target in (SHOT_1, SHOT_2)] == [1, 1]
    assert saved.slots[SCRIPT.target.slot_key("script")].selected == 1
    assert saved.version == first.version + 2
    assert [take.created_at is not None for take in first.slots[SHOT_1.slot_key("voice")].takes] == [True]


def test_a_whole_save_of_a_copy_loaded_before_an_output_was_saved_conflicts(pipeline, store, project_id):
    scene = scripted_scene(pipeline, project_id)
    stale = store.load_scene(project_id, scene)
    fresh = store.load_scene(project_id, scene)
    store.save_slot(project_id, "voice", SHOT_1, voice_take(store, project_id, fresh, SHOT_1))

    stale.direction = "Slower"
    with pytest.raises(ConcurrentEditError):
        store.save_scene(project_id, stale)


def test_an_output_saves_beside_edits_made_since_its_run_loaded_the_scene(pipeline, store, project_id):
    scene = scripted_scene(pipeline, project_id)
    run = store.load_scene(project_id, scene)
    # Edits a person makes while the run generates: the scene's direction, another output's take, the library.
    pipeline.set_direction(project_id, scene, "Slower")
    pipeline.upload(project_id, scene, "voice", kit_mp3("line", 2.0), shot="shot_02", duration_seconds=2.0)
    pipeline.add_document(project_id, "Brief", "Keep it short")

    store.save_slot(project_id, "voice", SHOT_1, voice_take(store, project_id, run, SHOT_1))

    saved = store.load_scene(project_id, scene)
    assert saved.direction == "Slower"
    assert [saved.slots[target.slot_key("voice")].selected for target in (SHOT_1, SHOT_2)] == [1, 1]
    assert [document.name for document in store.load_project(project_id).documents] == ["Brief"]


def test_saving_a_reference_image_counts_as_a_change_to_the_project(pipeline, store, project_id):
    pipeline.add_character(project_id, "Hero", "A tired traveller")
    stale, fresh = store.load_project(project_id), store.load_project(project_id)
    target = Target.for_asset("character", "hero")
    slot = fresh.project_slots.setdefault(target.slot_key("reference_image"), Slot())
    store.add_take(project_id, "reference_image", target, slot, data=b"image", extension=".png", input_hash="hash")

    store.save_slot(project_id, "reference_image", target, slot)

    assert store.load_project(project_id).project_slots[target.slot_key("reference_image")].selected == 1
    with pytest.raises(ConcurrentEditError):
        store.save_project(stale)


def test_a_take_saved_since_its_slot_was_loaded_conflicts(pipeline, store, project_id):
    scene = scripted_scene(pipeline, project_id)
    first, second = store.load_scene(project_id, scene), store.load_scene(project_id, scene)
    store.save_slot(project_id, "voice", SHOT_1, voice_take(store, project_id, first, SHOT_1))

    with pytest.raises(ConcurrentEditError, match="Take 1 of voice was saved by someone else"):
        store.save_slot(project_id, "voice", SHOT_1, voice_take(store, project_id, second, SHOT_1))
    assert len(store.load_scene(project_id, scene).slots[SHOT_1.slot_key("voice")].takes) == 1


def test_a_step_that_isnt_exclusive_may_change_only_its_output(pipeline, store, project_id):
    scene = scripted_scene(pipeline, project_id)
    ctx = StepContext(store, store.load_project(project_id), store.load_scene(project_id, scene))
    ctx.project.title = "Changed"

    with pytest.raises(RuntimeError, match=r"voice changed more than its output .*; make it EXCLUSIVE"):
        ctx.save_output(STEPS_BY_NAME["voice"], SHOT_1)
    assert store.load_project(project_id).title == "Test Movie"


def test_an_exclusive_step_saves_the_project_and_scene_whole(pipeline, store, project_id):
    scene = scripted_scene(pipeline, project_id)
    ctx = StepContext(store, store.load_project(project_id), store.load_scene(project_id, scene))
    ctx.project.title = "Changed"
    ctx.current_scene.direction = "Slower"

    ctx.save_output(STEPS_BY_NAME["script"], SCRIPT.target)

    assert store.load_project(project_id).title == "Changed"
    assert store.load_scene(project_id, scene).direction == "Slower"


# What may start


def running_jobs(queue, pipeline, project_id, count=2):
    """count jobs of the project, claimed so they're running."""
    if not pipeline.store.scene_numbers(project_id):
        pipeline.new_scene(project_id)
    for _ in range(count):
        queue.enqueue_run(project_id, 1, "run_all")
    return [queue.claim("w") for _ in range(count)]


def test_an_output_is_generated_by_one_job_at_a_time(pipeline, queue, project_id):
    first, second = running_jobs(queue, pipeline, project_id)

    assert queue.start_generation(first, VOICE_1, None, exclusive=False) is None
    assert queue.start_generation(second, VOICE_1, None, exclusive=False) == "Another job is making it"
    assert queue.start_generation(second, VOICE_2, None, exclusive=False) is None
    assert queue.get(first.id).current == [{"step": "voice", "scene": 1, "shot": "shot_01"}]
    assert queue.generations(project_id) == [(first.id, VOICE_1), (second.id, VOICE_2)]

    queue.finish_generation(first, VOICE_1, done=True)

    assert queue.start_generation(second, VOICE_1, None, exclusive=False) is None
    finished = queue.get(first.id)
    assert (finished.current, finished.progress) == ([], [{"step": "voice", "scene": 1, "shot": "shot_01"}])


def test_a_limit_counts_generations_across_jobs_and_projects(pipeline, queue, project_id):
    first, second = running_jobs(queue, pipeline, project_id)
    (elsewhere,) = running_jobs(queue, pipeline, kit_project(pipeline, "Other Movie"), count=1)
    gpu = Limit("gpu", at_once=2)

    assert queue.start_generation(first, VOICE_1, gpu, exclusive=False) is None
    assert queue.start_generation(elsewhere, VOICE_1, gpu, exclusive=False) is None
    assert queue.start_generation(second, VOICE_2, gpu, exclusive=False) == "Waits for gpu, which runs 2 at a time"
    # Another limit, or none, isn't taken.
    assert queue.start_generation(second, VOICE_2, Limit("cpu"), exclusive=False) is None
    assert queue.start_generation(second, SCRIPT, None, exclusive=False) is None

    # A failed generation leaves its place too, and isn't progress.
    queue.finish_generation(elsewhere, VOICE_1, done=False)
    assert queue.start_generation(first, Action("keyframe", SHOT_1), gpu, exclusive=False) is None
    assert queue.get(elsewhere.id).progress == []


def test_an_exclusive_generation_runs_alone_in_its_project(pipeline, queue, project_id):
    first, second = running_jobs(queue, pipeline, project_id)
    (elsewhere,) = running_jobs(queue, pipeline, kit_project(pipeline, "Other Movie"), count=1)

    assert queue.start_generation(first, VOICE_1, None, exclusive=False) is None
    assert queue.start_generation(second, SCRIPT, None, exclusive=True) == (
        "The script runs alone in the film, so it waits for what's being made there"
    )

    queue.finish_generation(first, VOICE_1, done=True)
    assert queue.start_generation(second, SCRIPT, None, exclusive=True) is None
    assert queue.start_generation(first, VOICE_2, None, exclusive=False) == (
        "Waits while the script is made, since nothing else in the film runs beside it"
    )
    assert queue.start_generation(elsewhere, VOICE_1, None, exclusive=False) is None


def test_what_waits_for_a_generation_that_runs_alone_says_its_step_by_its_label(pipeline, queue, project_id):
    first, second = running_jobs(queue, pipeline, project_id)
    lip_sync = Action("lipsync", SHOT_1)

    assert queue.start_generation(first, VOICE_1, None, exclusive=False) is None
    assert queue.start_generation(second, lip_sync, None, exclusive=True) == (
        "The lip sync runs alone in the film, so it waits for what's being made there"
    )

    queue.finish_generation(first, VOICE_1, done=True)
    assert queue.start_generation(second, lip_sync, None, exclusive=True) is None
    assert queue.start_generation(first, VOICE_2, None, exclusive=False) == (
        "Waits while the lip sync is made, since nothing else in the film runs beside it"
    )


def test_edits_wait_only_for_the_script_or_an_output_they_change_being_made(pipeline, queue, project_id):
    (job,) = running_jobs(queue, pipeline, project_id, count=1)
    # Running, but generating nothing yet: it loads the project as it starts each target.
    queue.ensure_editable(project_id, lambda action: True)

    assert queue.start_generation(job, VOICE_1, None, exclusive=False) is None
    queue.ensure_editable(project_id)
    queue.ensure_editable(project_id, lambda action: action == VOICE_2)
    with pytest.raises(ProjectBusyError) as caught:
        queue.ensure_editable(project_id, lambda action: action == VOICE_1)
    assert str(caught.value) == f"Job {job.id} is making the voice this changes; try again once it's done"
    assert not queue.get(job.id).exclusive

    queue.finish_generation(job, VOICE_1, done=True)
    assert queue.start_generation(job, SCRIPT, None, exclusive=True) is None
    with pytest.raises(ProjectBusyError) as caught:
        queue.ensure_editable(project_id)
    assert str(caught.value) == f"Job {job.id} is making the script, and nothing else can be changed until it's done"
    assert queue.get(job.id).exclusive


def age_uses(db_sessions, key, age):
    """Make a limit's uses look age older, as if that much time had passed (the test's now() doesn't move)."""
    with db_sessions.begin() as session:
        session.execute(
            update(LimitUseRow).where(LimitUseRow.limit_key == key).values(used_at=LimitUseRow.used_at - age)
        )


def keyframe(shot):
    return Action("keyframe", Target.for_shot(1, shot))


def test_a_limit_per_minute_counts_generations_that_ended(pipeline, queue, db_sessions, project_id):
    (job,) = running_jobs(queue, pipeline, project_id, count=1)
    images = Limit("images", at_once=5, per_minute=2)
    for shot in ("shot_01", "shot_02"):
        assert queue.start_generation(job, keyframe(shot), images, exclusive=False) is None
        queue.finish_generation(job, keyframe(shot), done=True)

    assert queue.start_generation(job, keyframe("shot_03"), images, exclusive=False) == (
        "Waits for images, which starts 2 a minute"
    )

    age_uses(db_sessions, "images", timedelta(seconds=61))
    assert queue.start_generation(job, keyframe("shot_03"), images, exclusive=False) is None


def test_a_used_up_day_isnt_waited_for_and_says_when_it_frees_up(pipeline, queue, db_sessions, project_id):
    (job,) = running_jobs(queue, pipeline, project_id, count=1)
    videos = Limit("videos", at_once=5, per_day=2)
    for shot in ("shot_01", "shot_02"):
        assert queue.start_generation(job, keyframe(shot), videos, exclusive=False) is None
        queue.finish_generation(job, keyframe(shot), done=True)
    age_uses(db_sessions, "videos", timedelta(hours=1))
    with db_sessions() as session:
        now = session.scalar(select(func.now()))
    # The oldest use leaves the last 24 hours in 23 hours, rounded up to the minute.
    frees = (now + timedelta(hours=23, seconds=59)).astimezone(UTC).replace(second=0, microsecond=0)

    with pytest.raises(DailyLimitError) as raised:
        queue.start_generation(job, keyframe("shot_03"), videos, exclusive=False)
    assert str(raised.value) == (
        f"videos takes 2 a day, all used in the last 24 hours; more from {frees:%Y-%m-%d %H:%M} UTC"
    )
    assert queue.generations(project_id) == []

    # A day after they started, the uses count no more, and go.
    age_uses(db_sessions, "videos", timedelta(hours=23, seconds=1))
    assert queue.start_generation(job, keyframe("shot_03"), videos, exclusive=False) is None
    with db_sessions() as session:
        assert session.scalar(select(func.count()).select_from(LimitUseRow)) == 1


def test_only_limits_per_minute_or_day_record_uses(pipeline, queue, db_sessions, project_id):
    (job,) = running_jobs(queue, pipeline, project_id, count=1)
    queue.start_generation(job, VOICE_1, Limit("speech", at_once=2), exclusive=False)
    queue.start_generation(job, VOICE_2, None, exclusive=False)

    with db_sessions() as session:
        assert session.scalar(select(func.count()).select_from(LimitUseRow)) == 0


def test_a_used_up_day_fails_the_target_saying_when_it_frees_up(pipeline, queue, project_id, kit):
    scene = scripted_scene(pipeline, project_id)
    limits = Limits.parse({"models": {"kit/kit-speech": {"per_day": 1}}})
    worker = Worker(pipeline, queue, name="test-worker", threads=1, limits=limits)
    job = queue.enqueue_run(project_id, scene, "run", step="voice")

    worker.run_once()

    finished = queue.get(job.id)
    failure, reason = (finished.error or "").split(": ", 1)
    assert (finished.status, failure) == ("failed", "Voice failed for scene 1, Shot 2")
    assert reason.startswith("kit/kit-speech takes 1 a day, all used in the last 24 hours; more from ")
    assert finished.failure == {"step": "voice", "scene": scene, "shot": "shot_02", "reason": reason, "more": 0,
                                "rest_made": False}
    assert (finished.progress, finished.waiting) == ([{"step": "voice", "scene": scene, "shot": "shot_01"}], [])
    # It shows up as a failed output, which can be run again once the limit frees up.
    voice = {status.target.shot: status for status in pipeline.status(project_id, scene) if status.step == "voice"}
    assert (voice["shot_02"].state, voice["shot_02"].message) == ("failed", reason)
    assert len(kit.calls_of(ModelType.SPEECH)) == 1


def used_up_worker(pipeline, queue, db_sessions, model) -> UnwaitingWorker:
    """A worker whose limit of 1 a day for a model is used up."""
    with db_sessions.begin() as session:
        session.add(LimitUseRow(limit_key=model))
    return UnwaitingWorker(pipeline, queue, limits={"models": {model: {"per_day": 1}}})


@pytest.mark.parametrize(("action", "model", "changed", "output"), [
    (Action("keyframe", SHOT_1), "kit/kit-image", "the keyframe for scene 1, Shot 1",
     {"step": "keyframe", "scene": 1, "shot": "shot_01"}),
    (SCRIPT, "kit/kit-text", "the script for scene 1", {"step": "script", "scene": 1}),
    (Action("reference_image", Target.for_asset("character", "hero")), "kit/kit-image",
     "the reference images for character Hero",
     {"step": "reference_image", "asset_kind": "character", "asset_id": "hero"}),
], ids=["keyframe", "script", "reference image"])
def test_a_change_refused_for_the_day_leaves_the_output_as_it_was(pipeline, queue, db_sessions, project_id, kit,
                                                                  action, model, changed, output):
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene)

    def slot():
        if action.target.is_asset:
            return pipeline.asset_slot(project_id, *action.target.asset_ref)
        return pipeline.slot(project_id, scene, action.step, shot=action.target.shot)

    before, calls = (slot(), states(pipeline, project_id, scene)), len(kit.calls)
    assert (before[0].selected, before[0].error) == (1, None)
    worker = used_up_worker(pipeline, queue, db_sessions, model)
    job = queue.enqueue_change(project_id, action, 1, "Make it brighter")

    worker.run_once()

    finished = queue.get(job.id)
    failure, reason = (finished.error or "").split(": ", 1)
    assert (finished.status, failure) == ("failed", f"Changing take 1 of {changed} failed")
    assert reason.startswith(f"{model} takes 1 a day, all used in the last 24 hours; more from ")
    # The output the change was of, with why alone.
    assert finished.failure == {**output, "reason": reason, "more": 0, "rest_made": False}
    assert len(kit.calls) == calls
    assert (slot(), states(pipeline, project_id, scene)) == before


def test_a_redo_refused_for_the_day_marks_the_output_failed(pipeline, queue, db_sessions, project_id, kit):
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene)
    calls = len(kit.calls)
    worker = used_up_worker(pipeline, queue, db_sessions, "kit/kit-image")
    job = queue.enqueue_run(project_id, scene, "redo", step="keyframe", shot="shot_01")

    worker.run_once()

    finished = queue.get(job.id)
    failure, reason = (finished.error or "").split(": ", 1)
    assert (finished.status, failure) == ("failed", "Keyframe failed for scene 1, Shot 1")
    assert reason.startswith("kit/kit-image takes 1 a day, all used in the last 24 hours; more from ")
    keyframe = {status.target.shot: status for status in pipeline.status(project_id, scene)
                if status.step == "keyframe"}["shot_01"]
    # Unlike a change, it asked for a new take in place of the one in use, which stays selected.
    assert (keyframe.state, keyframe.message, keyframe.selected) == ("failed", reason, 1)
    assert len(kit.calls) == calls


# A sound effect after its shot's clip ends, which its step refuses to make.
LATE_BELL = {"description": "A bell", "start_seconds": 5.0, "duration_seconds": 1.0}


def test_a_refused_output_says_so_rather_than_that_the_day_is_used_up(pipeline, queue, db_sessions, project_id, kit):
    tower = {"visual": "A bell tower", "seconds": 4, "sounds": [LATE_BELL]}
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(shots=[tower]))
    scene = scripted_scene(pipeline, project_id)
    pipeline.run(project_id, scene, "voice")
    worker = used_up_worker(pipeline, queue, db_sessions, "kit/kit-sound")
    queue.enqueue_run(project_id, scene, "run", step="sound_effect")

    finished = worker.run_job()

    assert (finished.status, finished.error) == (
        "failed", "Sound effects failed for scene 1, Shot 1, Effect 1: Effect 1 starts at 5s but Shot 1's clip is 4s; "
                  "move it or lengthen the shot"
    )
    slot = pipeline.slot(project_id, scene, "sound_effect", shot="shot_01", effect="sfx_01")
    assert (slot.error, slot.takes) == (None, [])


def test_a_job_records_what_it_waits_for(pipeline, queue, project_id):
    (job,) = running_jobs(queue, pipeline, project_id, count=1)

    queue.set_waiting(job, [(VOICE_2, "Waits for kit/kit-speech, which runs 1 at a time")])
    assert queue.get(job.id).waiting == [
        {"step": "voice", "scene": 1, "shot": "shot_02", "reason": "Waits for kit/kit-speech, which runs 1 at a time"}
    ]

    queue.finish(job.id, "succeeded")
    assert queue.get(job.id).waiting == []


def test_a_job_that_isnt_running_starts_nothing(pipeline, queue, project_id):
    (job,) = running_jobs(queue, pipeline, project_id, count=1)
    queue.finish(job.id, "cancelled")

    with pytest.raises(JobFinishedError, match=f"Job {job.id} isn't running"):
        queue.start_generation(job, VOICE_1, None, exclusive=False)


def test_a_job_asked_to_cancel_starts_nothing_more(pipeline, queue, db_sessions, project_id):
    (job,) = running_jobs(queue, pipeline, project_id, count=1)
    # Its day is used up by the first start, which a second start would fail for if the limit were looked at.
    speech = Limit("speech", at_once=5, per_day=1)
    assert queue.start_generation(job, VOICE_1, speech, exclusive=False) is None

    asked = queue.request_cancel(job.id)

    assert (asked.status, asked.cancel_requested) == ("running", True)
    assert asked.current == [{"step": "voice", "scene": 1, "shot": "shot_01"}]
    with pytest.raises(CancelRequestedError, match=f"Job {job.id} was asked to cancel"):
        queue.start_generation(job, VOICE_2, speech, exclusive=False)
    with pytest.raises(CancelRequestedError):
        queue.start_generation(job, SCRIPT, None, exclusive=True)
    # Nothing more is recorded as being generated, and the refused starts count toward no limit.
    assert queue.generations(project_id) == [(job.id, VOICE_1)]
    with db_sessions() as session:
        assert session.scalar(select(func.count()).select_from(LimitUseRow)) == 1
    queue.finish_generation(job, VOICE_1, done=True)
    assert queue.get(job.id).current == []


def test_a_jobs_row_cant_be_written_while_one_of_its_targets_starts(live_pipeline, live_queue, live_sessions,
                                                                    live_project, monkeypatch):
    (job,) = running_jobs(live_queue, live_pipeline, live_project, count=1)
    writable = []

    def as_the_limit_is_looked_at(session, limit):
        # From another connection, as a cancel comes: the job's row if it could be written now, without waiting (FOR
        # NO KEY UPDATE, the lock a change of the row takes, passing over a row that's locked against it).
        asked = select(JobRow.id).where(JobRow.id == job.id).with_for_update(key_share=True, skip_locked=True)
        with live_sessions() as other:
            writable.append(list(other.scalars(asked)))
        return None

    monkeypatch.setattr(jobs_module, "_limit_reason", as_the_limit_is_looked_at)
    assert live_queue.start_generation(job, VOICE_1, Limit("speech"), exclusive=False) is None

    # Not until the generation is recorded: a cancel that comes meanwhile waits, and then lists it.
    assert writable == [[]]
    assert live_queue.request_cancel(job.id).current == [{"step": "voice", "scene": 1, "shot": "shot_01"}]


def test_a_finished_or_stale_job_leaves_no_generations(pipeline, queue, project_id):
    first, second = running_jobs(queue, pipeline, project_id)
    queue.start_generation(first, VOICE_1, None, exclusive=False)
    queue.start_generation(second, VOICE_2, None, exclusive=False)

    queue.finish(first.id, "failed", "boom")
    assert queue.generations(project_id) == [(second.id, VOICE_2)]

    # A negative age makes every running job stale, however recent its heartbeat.
    assert queue.mark_stale(max_age=-timedelta(minutes=1)) == [second.id]
    assert queue.generations(project_id) == []


def test_what_an_unfinished_job_will_still_work_on(pipeline, queue, project_id):
    scene = pipeline.new_scene(project_id)
    pipeline.new_scene(project_id)
    pipeline.add_character(project_id, "Hero", "A tired traveller")
    run_all = queue.enqueue_run(project_id, scene, "run_all")
    redo = queue.enqueue_run(project_id, scene, "redo", step="voice")
    one_shot = queue.enqueue_run(project_id, scene, "run", step="voice", shot="shot_02")
    asset = queue.enqueue_asset(project_id, "character", "hero")
    keyframe = Action("keyframe", SHOT_1)
    hero = Action("reference_image", Target.for_asset("character", "hero"))

    # A scene run: whatever in its scene needs work.
    assert run_all.covers(keyframe, needs_work=True)
    assert not run_all.covers(keyframe, needs_work=False)
    assert not run_all.covers(Action("keyframe", Target.for_shot(2, "shot_01")), needs_work=True)
    # One that leaves out the videos: none of those, nor what's made from them, so a job behind it waits for neither.
    no_videos = queue.enqueue_run(project_id, scene, "run_all", without_picture=True)
    assert no_videos.covers(VOICE_1, needs_work=True) and no_videos.covers(keyframe, needs_work=True)
    for later in (Action("video", SHOT_1), Action("lipsync", SHOT_1), Action("subtitles", Target.for_scene(scene)),
                  Action("assembly", Target.for_scene(scene))):
        assert run_all.covers(later, needs_work=True) and not no_videos.covers(later, needs_work=True)
    # A redo: its step's outputs, even done ones.
    assert redo.covers(VOICE_1, needs_work=False)
    assert not redo.covers(keyframe, needs_work=True)
    # A run of one shot: that shot, if it needs work.
    assert one_shot.covers(VOICE_2, needs_work=True)
    assert not one_shot.covers(VOICE_1, needs_work=True)
    assert not one_shot.covers(VOICE_2, needs_work=False)
    # An asset job: its image.
    assert asset.covers(hero, needs_work=False)
    assert not asset.covers(Action("reference_image", Target.for_asset("character", "hero", "side")), True)
    # Nothing it already finished.
    finished = redo.model_copy(update={"progress": [{"step": "voice", "scene": scene, "shot": "shot_01"}]})
    assert not finished.covers(VOICE_1, needs_work=True)
    assert finished.covers(VOICE_2, needs_work=True)


# Workers running generations side by side


def make_worker(pipeline, queue, limits=None, threads=4):
    return Worker(pipeline, queue, name="live-worker", threads=threads, limits=Limits.parse(limits or {}))


def run_until_idle(worker, queue, project_id):
    """Run jobs until none of the project's is queued or running."""
    for _ in range(1000):
        worker.schedule()
        if not queue.for_project(project_id, ["queued", "running"]):
            return
        worker.wait(0.1)
    pytest.fail("The project's jobs didn't finish")


def together(kit, model_type: ModelType, count: int) -> None:
    """Have each call of a model type wait until count of them are running at once; one that waits alone fails."""
    barrier = threading.Barrier(count, timeout=WAIT_SECONDS)

    def handler(request):
        barrier.wait()
        return DEFAULT_OUTPUTS[model_type](request)

    kit.handlers[model_type] = handler


class Gate:
    """A handler that lets each call through once the gate opens, saying when the first call arrives."""

    def __init__(self, model_type: ModelType) -> None:
        self.model_type = model_type
        self.entered = threading.Event()
        self.opened = threading.Event()

    def __call__(self, request):
        self.entered.set()
        assert self.opened.wait(WAIT_SECONDS), "The gate never opened"
        return DEFAULT_OUTPUTS[self.model_type](request)


def meeting(kit, *model_types: ModelType) -> threading.Barrier:
    """Have the first call of each model type wait until the first calls of all of them are running together; later
    calls go straight through. A call that waits alone fails its step."""
    barrier = threading.Barrier(len(model_types), timeout=WAIT_SECONDS)
    for model_type in model_types:
        waited = []

        def handler(request, model_type=model_type, waited=waited):
            if not waited:
                waited.append(True)
                barrier.wait()
            return DEFAULT_OUTPUTS[model_type](request)

        kit.handlers[model_type] = handler
    return barrier


def test_a_job_generates_its_targets_side_by_side(live_pipeline, live_queue, live_project, kit):
    scene = scripted_scene(live_pipeline, live_project)
    # Both lines must be spoken at once for either to finish.
    together(kit, ModelType.SPEECH, 2)
    job = live_queue.enqueue_run(live_project, scene, "run", step="voice")

    run_until_idle(make_worker(live_pipeline, live_queue, {"models": {"kit/kit-speech": 2}}), live_queue, live_project)

    finished = live_queue.get(job.id)
    assert (finished.status, finished.error, len(finished.progress)) == ("succeeded", None, 2)


def test_jobs_on_different_outputs_of_one_scene_run_side_by_side(live_pipeline, live_queue, live_project, kit):
    scene = scripted_scene(live_pipeline, live_project)
    together(kit, ModelType.SPEECH, 2)
    jobs = [
        live_queue.enqueue_run(live_project, scene, "run", step="voice", shot=shot) for shot in ("shot_01", "shot_02")
    ]

    run_until_idle(make_worker(live_pipeline, live_queue, {"models": {"kit/kit-speech": 2}}), live_queue, live_project)

    assert [live_queue.get(job.id).status for job in jobs] == ["succeeded", "succeeded"]
    voices = [live_pipeline.slot(live_project, scene, "voice", shot=shot).selected for shot in ("shot_01", "shot_02")]
    assert voices == [1, 1]


def test_a_model_runs_no_more_than_its_limit(live_pipeline, live_queue, live_project, kit):
    scene = scripted_scene(live_pipeline, live_project)
    gate = kit.handlers[ModelType.SPEECH] = Gate(ModelType.SPEECH)
    job = live_queue.enqueue_run(live_project, scene, "run", step="voice")
    worker = make_worker(live_pipeline, live_queue)
    try:
        worker.schedule()
        assert gate.entered.wait(WAIT_SECONDS)
        worker.schedule()
        running = live_queue.get(job.id)
        assert running.current == [{"step": "voice", "scene": scene, "shot": "shot_01"}]
        reason = "Waits for kit/kit-speech, which runs 1 at a time"
        assert running.waiting == [{"step": "voice", "scene": scene, "shot": "shot_02", "reason": reason}]
    finally:
        gate.opened.set()

    run_until_idle(worker, live_queue, live_project)
    finished = live_queue.get(job.id)
    assert (finished.status, finished.waiting) == ("succeeded", [])
    assert len(kit.calls_of(ModelType.SPEECH)) == 2


def test_a_limit_per_minute_makes_targets_wait_and_says_so(live_pipeline, live_queue, live_sessions, live_project, kit):
    scene = scripted_scene(live_pipeline, live_project)
    job = live_queue.enqueue_run(live_project, scene, "run", step="voice")
    worker = make_worker(live_pipeline, live_queue, {"models": {"kit/kit-speech": {"at_once": 2, "per_minute": 1}}})

    worker.schedule()

    reason = "Waits for kit/kit-speech, which starts 1 a minute"
    assert live_queue.get(job.id).waiting == [{"step": "voice", "scene": scene, "shot": "shot_02", "reason": reason}]
    # A minute later, the second line can start.
    age_uses(live_sessions, "kit/kit-speech", timedelta(seconds=61))
    run_until_idle(worker, live_queue, live_project)
    finished = live_queue.get(job.id)
    assert (finished.status, len(finished.progress), finished.waiting) == ("succeeded", 2, [])


def test_models_in_a_group_share_its_limit(live_pipeline, live_queue, live_project, kit):
    scene = scripted_scene(live_pipeline, live_project)
    gate = kit.handlers[ModelType.IMAGE] = Gate(ModelType.IMAGE)
    image = live_queue.enqueue_asset(live_project, "character", "hero")
    voice = live_queue.enqueue_run(live_project, scene, "run", step="voice", shot="shot_01")
    gpu = {"groups": {"gpu": {"at_once": 1, "models": ["kit/kit-image", "kit/kit-speech"]}}}
    worker = make_worker(live_pipeline, live_queue, gpu)
    try:
        worker.schedule()
        assert gate.entered.wait(WAIT_SECONDS)
        worker.schedule()
        assert live_queue.get(voice.id).current == []
        assert kit.calls_of(ModelType.SPEECH) == []
    finally:
        gate.opened.set()

    run_until_idle(worker, live_queue, live_project)
    assert [live_queue.get(job.id).status for job in (image, voice)] == ["succeeded", "succeeded"]


def test_a_scene_run_makes_outputs_of_different_models_side_by_side(live_pipeline, live_queue, live_project, kit):
    scene = scripted_scene(live_pipeline, live_project)
    make_references(live_pipeline, live_project, scene)
    # With the script and the reference images made, the lines (speech) and the keyframes (image) can all be made.
    meeting(kit, ModelType.SPEECH, ModelType.IMAGE)
    job = live_queue.enqueue_run(live_project, scene, "run_all")

    run_until_idle(make_worker(live_pipeline, live_queue), live_queue, live_project)

    finished = live_queue.get(job.id)
    assert (finished.status, finished.error) == ("succeeded", None)
    # Everything, the dialogue shot's lip sync too, which finds its speaker by their reference image.
    unfinished = {(status.step, status.target.shot) for status in live_pipeline.status(live_project, scene)
                  if status.state not in ("done", "skipped")}
    assert unfinished == set()


def video_ready(pipeline, project_id) -> int:
    """A scene whose first shot has everything its video needs."""
    scene = scripted_scene(pipeline, project_id)
    pipeline.run(project_id, scene, "voice", "shot_01")
    for kind, asset_id in (("character", "hero"), ("location", "town")):
        pipeline.generate_asset(project_id, kind, asset_id)
    pipeline.run(project_id, scene, "keyframe", "shot_01")
    return scene


def test_a_target_waits_for_a_dependency_an_earlier_job_redoes(live_pipeline, live_queue, live_project, kit):
    scene = video_ready(live_pipeline, live_project)
    gate = kit.handlers[ModelType.IMAGE] = Gate(ModelType.IMAGE)
    redo = live_queue.enqueue_run(live_project, scene, "redo", step="keyframe", shot="shot_01")
    video = live_queue.enqueue_run(live_project, scene, "run", step="video", shot="shot_01")
    worker = make_worker(live_pipeline, live_queue)
    try:
        worker.schedule()
        assert gate.entered.wait(WAIT_SECONDS)
        worker.schedule()
        # The keyframe it would use is being remade, so it waits for the new one.
        assert live_queue.get(video.id).current == []
        assert kit.calls_of(ModelType.VIDEO) == []
    finally:
        gate.opened.set()

    run_until_idle(worker, live_queue, live_project)
    assert [live_queue.get(job.id).status for job in (redo, video)] == ["succeeded", "succeeded"]
    take = live_pipeline.slot(live_project, scene, "video", shot="shot_01").selected_take()
    keyframe = SHOT_1.slot_key("keyframe")
    assert [each.take for each in take.inputs if each.output == keyframe] == [2]


def used_up_day(pipeline, queue, sessions, kit):
    """Another worker fails the change: its model's limit for the day is used up."""
    used_up_worker(pipeline, queue, sessions, "kit/kit-image").run_once()


def provider_error(pipeline, queue, sessions, kit):
    """The worker that holds the later job too is to fail the change."""
    def refuse(request):
        raise ProviderError("failed", "HTTP 500", provider="Kit")

    kit.handlers[ModelType.IMAGE] = refuse


def killed_worker(pipeline, queue, sessions, kit):
    """The change's worker is gone, so the next one that looks for a job marks the change failed."""
    change = queue.claim("killed-worker")
    with sessions.begin() as session:
        old = func.now() - 2 * STALE_AFTER
        session.execute(update(JobRow).where(JobRow.id == change.id).values(heartbeat_at=old))


def why_not_made(output, changed):
    """What the person is told of an output that isn't made from the take a failed change was to replace."""
    return (
        f"The change of the {changed} failed, so the {output} wasn't made from the take before it. Run it again to use "
        "that take."
    )


def why_it_wasnt_made(changed):
    """The same where the output is named already, as the job's failure in parts has it."""
    return (
        f"The change of the {changed} failed, so this wasn't made from the take before it. Run this again to use "
        "that take."
    )


def keyframes_used(pipeline, project_id):
    """The takes of Shot 1's keyframe that its video in use was made from."""
    take = pipeline.slot(project_id, 1, "video", shot="shot_01").selected_take()
    return [each.take for each in take.inputs if each.output == SHOT_1.slot_key("keyframe")]


@pytest.mark.parametrize("fail", [used_up_day, provider_error, killed_worker])
def test_a_target_isnt_made_from_the_take_a_failed_change_was_to_replace(live_pipeline, live_queue, live_sessions,
                                                                         live_project, kit, fail):
    scene = video_ready(live_pipeline, live_project)
    change = live_queue.enqueue_change(live_project, keyframe("shot_01"), 1, "Make it brighter")
    video = live_queue.enqueue_run(live_project, scene, "run", step="video", shot="shot_01")
    fail(live_pipeline, live_queue, live_sessions, kit)
    worker = make_worker(live_pipeline, live_queue)

    run_until_idle(worker, live_queue, live_project)

    assert live_queue.get(change.id).status == "failed"
    finished = live_queue.get(video.id)
    assert (finished.status, finished.error) == (
        "failed", why_not_made("video of scene 1, Shot 1", "keyframe of scene 1, Shot 1")
    )
    assert finished.failure == {"step": "video", "scene": scene, "shot": "shot_01", "more": 0, "rest_made": False,
                                "reason": why_it_wasnt_made("keyframe of scene 1, Shot 1")}
    assert kit.calls_of(ModelType.VIDEO) == []

    # Queued since the change failed, it's made from the take there is.
    again = live_queue.enqueue_run(live_project, scene, "run", step="video", shot="shot_01")
    run_until_idle(worker, live_queue, live_project)
    finished = live_queue.get(again.id)
    assert (finished.status, finished.error) == ("succeeded", None)
    assert keyframes_used(live_pipeline, live_project) == [1]


@pytest.mark.parametrize(("made", "first"), [((), "keyframe"), (("voice", "keyframe"), "video")],
                         ids=["keyframes to make", "videos to make"])
def test_a_scene_run_stops_at_what_a_failed_change_of_an_image_is_behind(live_pipeline, live_queue, live_sessions,
                                                                         live_project, kit, made, first):
    # A video model that isn't sent the reference images, so a video is made from the hero's only through its keyframe.
    live_pipeline.store.add_model(Model("kit", "kit-video-plain", ModelType.VIDEO, supports_first_frame=True,
                                        clip_seconds=(4, 8), aspect_ratios=("16:9", "1:1")))
    live_pipeline.set_model(live_project, "video", "kit", "kit-video-plain")
    scene = scripted_scene(live_pipeline, live_project)
    make_references(live_pipeline, live_project, scene)
    for step in made:
        live_pipeline.run(live_project, scene, step)
    hero = Action("reference_image", Target.for_asset("character", "hero"))
    live_queue.enqueue_change(live_project, hero, 1, "Give him a hat")
    run = live_queue.enqueue_run(live_project, scene, "run_all")
    used_up_day(live_pipeline, live_queue, live_sessions, kit)
    calls = len(kit.calls)

    run_until_idle(make_worker(live_pipeline, live_queue), live_queue, live_project)

    finished = live_queue.get(run.id)
    assert (finished.status, finished.error) == (
        "failed", why_not_made(f"{first} of scene 1, Shot 2", "reference images of character Hero")
    )
    # The scene's run says which of its outputs it stopped at.
    assert finished.failure == {"step": first, "scene": scene, "shot": "shot_02", "more": 0, "rest_made": False,
                                "reason": why_it_wasnt_made("reference images of character Hero")}
    assert len(kit.calls) == calls


def test_what_a_scene_made_from_an_image_leaves_out_what_its_workflow_doesnt_have(pipeline, project_id):
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene)

    assert Action("keyframe", Target.for_shot(scene, "shot_02")) in pipeline.made_from(
        project_id, scene, Action("reference_image", Target.for_asset("character", "hero"))
    )
    # The project isn't staged in 3D (any more): a set's failed change stops nothing.
    assert pipeline.made_from(project_id, scene, Action("set", Target.for_asset("location", "town"))) == []


@pytest.mark.parametrize("shots", [["shot_01"], None], ids=["another shot", "every shot"])
def test_a_failed_change_of_a_script_stops_what_was_to_be_made_from_it(live_pipeline, live_queue, live_sessions,
                                                                       live_project, kit, shots):
    # Of another shot too: what a shot is made from can come from the others' words (a staging, say).
    scene = video_ready(live_pipeline, live_project)
    live_queue.enqueue_change(live_project, SCRIPT, 1, "Make it funnier", shots=shots)
    job = live_queue.enqueue_run(live_project, scene, "run", step="keyframe", shot="shot_02")
    used_up_worker(live_pipeline, live_queue, live_sessions, "kit/kit-text").run_once()
    images = len(kit.calls_of(ModelType.IMAGE))

    run_until_idle(make_worker(live_pipeline, live_queue), live_queue, live_project)

    finished = live_queue.get(job.id)
    assert (finished.status, finished.error) == (
        "failed", why_not_made("keyframe of scene 1, Shot 2", "script of scene 1")
    )
    assert len(kit.calls_of(ModelType.IMAGE)) == images


def test_a_script_edited_while_its_change_waits_is_what_its_shots_are_made_from(live_pipeline, live_queue,
                                                                                live_project, kit):
    scene = scripted_scene(live_pipeline, live_project)
    live_pipeline.set_rules(live_project, ["Nobody smiles."])
    gate = kit.handlers[ModelType.SPEECH] = Gate(ModelType.SPEECH)
    live_queue.enqueue_run(live_project, scene, "run", step="voice", shot="shot_01")
    change = live_queue.enqueue_change(live_project, SCRIPT, 1, "", if_current=True)
    worker = make_worker(live_pipeline, live_queue)
    texts = len(kit.calls_of(ModelType.TEXT))
    try:
        worker.schedule()
        assert gate.entered.wait(WAIT_SECONDS)
        # The change is under way, and waits for the voice, since a script is made alone.
        worker.schedule()
        assert live_queue.get(change.id).status == "running"
        edited = live_pipeline.slot(live_project, scene, "script").take(1).content
        edited["shots"][1]["line"] = "I'm home at last."
        live_pipeline.edit_script(live_project, scene, Script.model_validate(edited))
        voice = live_queue.enqueue_run(live_project, scene, "run", step="voice", shot="shot_02")
    finally:
        gate.opened.set()

    run_until_idle(worker, live_queue, live_project)

    refused = live_queue.get(change.id)
    assert (refused.status, refused.failure["reason"]) == ("failed", "take 2 is in use now")
    assert len(kit.calls_of(ModelType.TEXT)) == texts
    # The voice was asked for with the edited script in use, so the change's failure doesn't stop it.
    assert live_queue.get(voice.id).status == "succeeded"


def test_a_target_uses_the_take_another_change_made_after_one_failed(live_pipeline, live_queue, live_sessions,
                                                                     live_project, kit):
    scene = video_ready(live_pipeline, live_project)
    failed = live_queue.enqueue_change(live_project, keyframe("shot_01"), 1, "Make it brighter")
    change = live_queue.enqueue_change(live_project, keyframe("shot_01"), 1, "Make it darker")
    video = live_queue.enqueue_run(live_project, scene, "run", step="video", shot="shot_01")
    used_up_day(live_pipeline, live_queue, live_sessions, kit)
    gate = kit.handlers[ModelType.IMAGE] = Gate(ModelType.IMAGE)
    worker = make_worker(live_pipeline, live_queue)
    try:
        worker.schedule()
        assert gate.entered.wait(WAIT_SECONDS)
        worker.schedule()
        # The second change is still being made, so it waits for that rather than fail for the first.
        assert live_queue.get(video.id).status == "running"
        assert kit.calls_of(ModelType.VIDEO) == []
    finally:
        gate.opened.set()

    run_until_idle(worker, live_queue, live_project)
    assert [live_queue.get(job.id).status for job in (failed, change, video)] == ["failed", "succeeded", "succeeded"]
    assert keyframes_used(live_pipeline, live_project) == [2]


@pytest.mark.parametrize("later", ["another shot's keyframe", "a change of the video"])
def test_what_isnt_made_from_a_failed_changes_output_goes_on(live_pipeline, live_queue, live_sessions, live_project,
                                                             kit, later):
    scene = video_ready(live_pipeline, live_project)
    if later == "a change of the video":
        live_pipeline.run(live_project, scene, "video", "shot_01")
    live_queue.enqueue_change(live_project, keyframe("shot_01"), 1, "Make it brighter")
    if later == "a change of the video":
        # It's made from the video's own take, not from the keyframe.
        job = live_queue.enqueue_change(live_project, Action("video", SHOT_1), 1, "Remove the water")
    else:
        job = live_queue.enqueue_run(live_project, scene, "run", step="keyframe", shot="shot_02")
    used_up_day(live_pipeline, live_queue, live_sessions, kit)

    run_until_idle(make_worker(live_pipeline, live_queue), live_queue, live_project)

    finished = live_queue.get(job.id)
    assert (finished.status, finished.error) == ("succeeded", None)


def test_a_target_queued_behind_a_cancelled_change_uses_the_take_there_is(live_pipeline, live_queue, live_project,
                                                                          kit):
    scene = video_ready(live_pipeline, live_project)
    change = live_queue.enqueue_change(live_project, keyframe("shot_01"), 1, "Make it brighter")
    video = live_queue.enqueue_run(live_project, scene, "run", step="video", shot="shot_01")
    live_queue.request_cancel(change.id)

    run_until_idle(make_worker(live_pipeline, live_queue), live_queue, live_project)

    assert [live_queue.get(job.id).status for job in (change, video)] == ["cancelled", "succeeded"]
    assert keyframes_used(live_pipeline, live_project) == [1]


def test_only_a_change_that_failed_since_a_job_was_queued_and_made_nothing_counts(pipeline, queue, db_sessions,
                                                                                 project_id):
    scene = video_ready(pipeline, project_id)
    change = queue.enqueue_change(project_id, keyframe("shot_01"), 1, "Make it brighter")
    video = queue.enqueue_run(project_id, scene, "run", step="video", shot="shot_01")
    queue.finish(change.id, "failed", "It failed")

    def counted(**values):
        with db_sessions.begin() as session:
            session.execute(update(JobRow).where(JobRow.id == change.id).values(**values))
        return [job.id for job in queue.failed_changes(video)]

    second = timedelta(seconds=1)
    # At the very moment the job was queued (the test's now() doesn't move), before it, and since.
    assert counted(finished_at=video.created_at) == []
    assert counted(finished_at=video.created_at - second) == []
    assert counted(finished_at=video.created_at + second) == [change.id]
    # Its worker stopped once the new take was made, before it could finish the job.
    assert counted(progress=[{"step": "keyframe", "scene": scene, "shot": "shot_01"}]) == []


def test_a_refused_target_waits_for_an_earlier_job_that_may_change_that(live_pipeline, live_queue, live_project, kit):
    tower = {"visual": "A bell tower", "line": "It never stops.", "sounds": [LATE_BELL]}
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(shots=[tower]))
    scene = scripted_scene(live_pipeline, live_project)
    live_pipeline.run(live_project, scene, "voice")
    [effect] = [each for each in live_pipeline.status(live_project, scene) if each.step == "sound_effect"]
    assert "Shot 1's clip is 4s" in effect.refusal
    gate = Gate(ModelType.SPEECH)

    def slower(request):
        # 5 s rather than 3, so the clip has to be longer than the 5 s the effect starts at.
        gate(request)
        return AudioOutput(kit_mp3("slower", 5.0), 5.0)

    kit.handlers[ModelType.SPEECH] = slower
    redo = live_queue.enqueue_run(live_project, scene, "redo", step="voice", shot="shot_01")
    effects = live_queue.enqueue_run(live_project, scene, "run", step="sound_effect")
    worker = make_worker(live_pipeline, live_queue)
    try:
        worker.schedule()
        assert gate.entered.wait(WAIT_SECONDS)
        worker.schedule()
        waiting = live_queue.get(effects.id)
        assert (waiting.status, [each["reason"] for each in waiting.waiting]) == (
            "running", ["Waits for the voice of scene 1, Shot 1, being made now"]
        )
    finally:
        gate.opened.set()

    run_until_idle(worker, live_queue, live_project)
    finished = [live_queue.get(job.id) for job in (redo, effects)]
    assert [(job.status, job.error) for job in finished] == [("succeeded", None)] * 2
    assert len(kit.calls_of(ModelType.SOUND)) == 1


@pytest.mark.parametrize("voiced", [True, False], ids=["refused before", "not ready before"])
def test_what_finishes_as_a_job_looks_for_what_to_start_counts_as_made(live_pipeline, live_queue, live_project, kit,
                                                                       monkeypatch, voiced):
    tower = {"visual": "A bell tower", "line": "It never stops.", "sounds": [LATE_BELL]}
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(shots=[tower]))
    scene = scripted_scene(live_pipeline, live_project)
    if voiced:
        # In 3 s, so the bell starts after its clip ends.
        live_pipeline.run(live_project, scene, "voice")
    gate = Gate(ModelType.SPEECH)

    def slower(request):
        gate(request)
        return AudioOutput(kit_mp3("slower", 5.0), 5.0)

    kit.handlers[ModelType.SPEECH] = slower
    live_queue.enqueue_run(live_project, scene, "redo", step="voice", shot="shot_01")
    effects = live_queue.enqueue_run(live_project, scene, "run", step="sound_effect")
    worker = make_worker(live_pipeline, live_queue)
    worker.schedule()
    assert gate.entered.wait(WAIT_SECONDS)
    generations = live_queue.generations

    def once_the_voice_is_made(project_id):
        """What's being made, read just after the voice was finished."""
        monkeypatch.setattr(live_queue, "generations", generations)
        gate.opened.set()
        end = time.monotonic() + WAIT_SECONDS
        while generations(project_id):
            assert time.monotonic() < end, "The voice never finished"
            time.sleep(0.01)
        return []

    monkeypatch.setattr(live_queue, "generations", once_the_voice_is_made)
    run_until_idle(worker, live_queue, live_project)

    finished = live_queue.get(effects.id)
    assert (finished.status, finished.error) == ("succeeded", None)
    assert len(kit.calls_of(ModelType.SOUND)) == 1


def test_what_another_worker_starts_as_a_job_looks_for_what_to_start_is_waited_for(live_pipeline, live_queue,
                                                                                   live_project, kit, monkeypatch):
    scene = video_ready(live_pipeline, live_project)
    video = live_queue.enqueue_run(live_project, scene, "run", step="video", shot="shot_01")
    readiness = live_pipeline.readiness
    started = []

    def as_the_keyframe_is_started(*args, **kwargs):
        """What's ready, read just before another worker starts on a job queued since."""
        monkeypatch.setattr(live_pipeline, "readiness", readiness)
        ready = readiness(*args, **kwargs)
        live_queue.enqueue_run(live_project, scene, "redo", step="keyframe", shot="shot_01")
        started.append(live_queue.claim("other-worker"))
        assert live_queue.start_generation(started[0], keyframe("shot_01"), None, False) is None
        return ready

    monkeypatch.setattr(live_pipeline, "readiness", as_the_keyframe_is_started)
    worker = make_worker(live_pipeline, live_queue)
    worker.schedule()

    waiting = live_queue.get(video.id).waiting
    assert [each["reason"] for each in waiting] == ["Waits for the keyframe of scene 1, Shot 1, being made now"]
    assert kit.calls_of(ModelType.VIDEO) == []

    live_queue.finish_generation(started[0], keyframe("shot_01"), False)
    live_queue.finish(started[0].id, "cancelled")
    run_until_idle(worker, live_queue, live_project)
    assert live_queue.get(video.id).status == "succeeded"


def test_a_target_that_waits_for_an_image_being_made_says_it_by_its_steps_label(live_pipeline, live_queue,
                                                                                live_project, kit):
    scene = scripted_scene(live_pipeline, live_project)
    live_pipeline.generate_asset(live_project, "location", "town")
    hero = Action("reference_image", Target.for_asset("character", "hero"))
    # Another worker is making the hero's image, which the second shot's keyframe is drawn with.
    live_queue.enqueue_asset(live_project, "character", "hero")
    image = live_queue.claim("other-worker")
    assert live_queue.start_generation(image, hero, None, False) is None
    job = live_queue.enqueue_run(live_project, scene, "run", step="keyframe", shot="shot_02")
    images = len(kit.calls_of(ModelType.IMAGE))
    worker = make_worker(live_pipeline, live_queue)

    worker.schedule()

    waiting = live_queue.get(job.id).waiting
    assert [each["reason"] for each in waiting] == ["Waits for the reference images of character Hero, being made now"]
    assert len(kit.calls_of(ModelType.IMAGE)) == images

    # The other worker gives up, so nothing will make the image, and the job says what its keyframe lacks.
    live_queue.finish_generation(image, hero, False)
    live_queue.finish(image.id, "cancelled")
    run_until_idle(worker, live_queue, live_project)
    finished = live_queue.get(job.id)
    assert (finished.status, finished.error) == (
        "failed", "Keyframe can't run yet: scene 1, Shot 2 waits on reference images for character Hero (not made yet)"
    )
    assert len(kit.calls_of(ModelType.IMAGE)) == images


def test_a_target_whose_dependencies_nothing_will_make_fails(live_pipeline, live_queue, live_project, kit):
    scene = scripted_scene(live_pipeline, live_project)
    job = live_queue.enqueue_run(live_project, scene, "run", step="video", shot="shot_01")

    run_until_idle(make_worker(live_pipeline, live_queue), live_queue, live_project)

    finished = live_queue.get(job.id)
    assert finished.status == "failed"
    assert finished.error.startswith(
        "Video can't run yet: scene 1, Shot 1 waits on voice for scene 1, Shot 1 (not made yet)"
    )
    assert kit.calls_of(ModelType.VIDEO) == []


def test_what_isnt_ready_is_told_in_its_own_projects_words(live_pipeline, live_queue, live_project, kit):
    # The worker looks at the film's job before it ends the series', whose scenes are called clips.
    series = kit_project(live_pipeline, "Other Movie", workflow="clip")
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(shots=script_dict()["shots"][:1]))
    clip, scene = scripted_scene(live_pipeline, series), scripted_scene(live_pipeline, live_project)
    left_out = live_queue.enqueue_run(series, clip, "run", step="video", shot="shot_01")
    voice = live_queue.enqueue_run(live_project, scene, "run", step="voice", shot="shot_01")

    worker = make_worker(live_pipeline, live_queue)
    run_until_idle(worker, live_queue, series)
    run_until_idle(worker, live_queue, live_project)

    failed = live_queue.get(left_out.id)
    assert failed.status == "failed"
    assert failed.error.startswith("Video can't run yet: clip 1, Shot 1 waits on ")
    assert live_queue.get(voice.id).status == "succeeded"


def lacking_a_line(pipeline, project_id) -> int:
    """A scene whose videos only lack the second shot's voice."""
    scene = video_ready(pipeline, project_id)
    pipeline.run(project_id, scene, "keyframe", "shot_02")
    return scene


def second_line_then_videos(pipeline, queue, project_id, scene, worker, gate):
    """A job of the second shot's voice, then one of every video, looked at while the voice waits at its gate."""
    voice = queue.enqueue_run(project_id, scene, "run", step="voice", shot="shot_02")
    videos = queue.enqueue_run(project_id, scene, "run", step="video")
    try:
        worker.schedule()
        assert gate.entered.wait(WAIT_SECONDS)
        waiting = queue.get(videos.id).waiting
        assert [(each["shot"], each["reason"]) for each in waiting] == [
            ("shot_02", "Waits for the voice of scene 1, Shot 2, being made now")
        ]
    finally:
        gate.opened.set()
    run_until_idle(worker, queue, project_id)
    return queue.get(voice.id), queue.get(videos.id)


def test_a_run_of_every_video_waits_for_a_line_an_earlier_job_makes(live_pipeline, live_queue, live_project, kit):
    scene = lacking_a_line(live_pipeline, live_project)
    gate = kit.handlers[ModelType.SPEECH] = Gate(ModelType.SPEECH)

    jobs = second_line_then_videos(live_pipeline, live_queue, live_project, scene,
                                   make_worker(live_pipeline, live_queue), gate)

    assert [(job.status, job.error) for job in jobs] == [("succeeded", None)] * 2
    assert len(kit.calls_of(ModelType.VIDEO)) == 2


def test_a_run_of_every_video_leaves_out_one_whose_line_an_earlier_job_failed_to_make(live_pipeline, live_queue,
                                                                                      live_project, kit):
    scene = lacking_a_line(live_pipeline, live_project)
    gate = Gate(ModelType.SPEECH)

    def fail(request):
        gate(request)
        raise ProviderError("failed", "HTTP 500", provider="Kit")

    kit.handlers[ModelType.SPEECH] = fail
    voice, videos = second_line_then_videos(live_pipeline, live_queue, live_project, scene,
                                            make_worker(live_pipeline, live_queue), gate)

    assert (voice.status, videos.status) == ("failed", "failed")
    assert videos.error == ("Everything else it could make is made, but video can't run yet: scene 1, Shot 2 waits on "
                            "voice for scene 1, Shot 2 (failed)")
    assert [made["shot"] for made in videos.progress] == ["shot_01"]
    assert len(kit.calls_of(ModelType.VIDEO)) == 1


def test_an_output_a_run_left_out_is_made_once_when_a_later_job_is_to_make_it_too(live_pipeline, live_queue,
                                                                                  live_project, kit):
    scene = scripted_scene(live_pipeline, live_project)
    live_pipeline.generate_asset(live_project, "location", "town")
    gate = Gate(ModelType.IMAGE)
    # Only the first shot's keyframe is held; the hero's image and the second shot's keyframe go through.
    kit.handlers[ModelType.IMAGE] = lambda request: (
        gate(request) if request.prompt.startswith("The town at dawn") else DEFAULT_OUTPUTS[ModelType.IMAGE](request)
    )
    worker = make_worker(live_pipeline, live_queue, {"models": {"kit/kit-image": 4}})
    every = live_queue.enqueue_run(live_project, scene, "run", step="keyframe")
    try:
        worker.schedule()
        assert gate.entered.wait(WAIT_SECONDS)
        assert [(each["shot"], each["reason"]) for each in live_queue.get(every.id).waiting] == [
            ("shot_02", "Waits on reference images for character Hero (not made yet)")
        ]
        image = live_queue.enqueue_asset(live_project, "character", "hero")
        second = live_queue.enqueue_run(live_project, scene, "run", step="keyframe", shot="shot_02")
        # From here the image is being made, or is made, so the first job doesn't end without the second shot.
        worker.schedule()
    finally:
        gate.opened.set()

    run_until_idle(worker, live_queue, live_project)

    finished = [live_queue.get(job.id) for job in (every, image, second)]
    assert [(job.status, job.error) for job in finished] == [("succeeded", None)] * 3
    takes = [len(live_pipeline.slot(live_project, scene, "keyframe", shot=each).takes)
             for each in ("shot_01", "shot_02")]
    assert takes == [1, 1]
    assert len([request for request in kit.calls_of(ModelType.IMAGE)
                if request.prompt.startswith("The hero looks up")]) == 1


def test_a_scene_run_makes_an_effect_once_its_lengthened_shots_video_is_made(live_pipeline, live_queue, live_project,
                                                                             kit):
    tower = {"visual": "A bell tower", "seconds": 4, "sounds": [LATE_BELL]}
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(shots=[tower]))
    scene = scripted_scene(live_pipeline, live_project)
    worker = make_worker(live_pipeline, live_queue)
    first = live_queue.enqueue_run(live_project, scene, "run_all")
    run_until_idle(worker, live_queue, live_project)
    refused = live_queue.get(first.id)
    assert refused.status == "failed"
    assert "Effect 1 starts at 5s but Shot 1's clip is 4s" in refused.error

    # Longer now, but the clip in use is the old one until the video is made again.
    script = live_pipeline.script(live_project, scene)
    script.shots[0].seconds = 6
    live_pipeline.edit_script(live_project, scene, script)
    subtitles = next(each for each in live_pipeline.status(live_project, scene) if each.step == "subtitles")
    assert (subtitles.ready, subtitles.refusal, subtitles.waits_for) == (False, None, [])
    assert "Shot 1's clip is 4s" in subtitles.message
    second = live_queue.enqueue_run(live_project, scene, "run_all")

    run_until_idle(worker, live_queue, live_project)
    finished = live_queue.get(second.id)
    assert (finished.status, finished.error) == ("succeeded", None)
    effect = live_pipeline.slot(live_project, scene, "sound_effect", shot="shot_01", effect="sfx_01")
    assert (len(effect.takes), effect.selected) == (1, 1)


def test_the_script_waits_until_nothing_else_in_the_project_runs(live_pipeline, live_queue, live_project, kit):
    scene = scripted_scene(live_pipeline, live_project)
    gate = kit.handlers[ModelType.IMAGE] = Gate(ModelType.IMAGE)
    image = live_queue.enqueue_asset(live_project, "character", "hero")
    script = live_queue.enqueue_run(live_project, scene, "redo", step="script")
    worker = make_worker(live_pipeline, live_queue)
    calls = len(kit.calls_of(ModelType.TEXT))
    try:
        worker.schedule()
        assert gate.entered.wait(WAIT_SECONDS)
        worker.schedule()
        assert live_queue.get(script.id).current == []
        assert len(kit.calls_of(ModelType.TEXT)) == calls
    finally:
        gate.opened.set()

    run_until_idle(worker, live_queue, live_project)
    assert [live_queue.get(job.id).status for job in (image, script)] == ["succeeded", "succeeded"]
    assert live_pipeline.slot(live_project, scene, "script").selected == 2


def test_a_cancelled_job_finishes_what_it_started_and_starts_nothing_more(live_pipeline, live_queue, live_project, kit):
    scene = scripted_scene(live_pipeline, live_project)
    job = live_queue.enqueue_run(live_project, scene, "run_all")
    barrier = threading.Barrier(2, timeout=WAIT_SECONDS)

    def speak_together_then_cancel(request):
        barrier.wait()
        live_queue.request_cancel(job.id)
        return DEFAULT_OUTPUTS[ModelType.SPEECH](request)

    kit.handlers[ModelType.SPEECH] = speak_together_then_cancel

    run_until_idle(make_worker(live_pipeline, live_queue, {"models": {"kit/kit-speech": 2}}), live_queue, live_project)

    finished = live_queue.get(job.id)
    assert (finished.status, finished.error) == ("cancelled", None)
    voices = [{"step": "voice", "scene": scene, "shot": shot} for shot in ("shot_01", "shot_02")]
    assert all(voice in finished.progress for voice in voices)
    assert kit.calls_of(ModelType.VIDEO) == []
    assert kit.calls_of(ModelType.LIPSYNC) == []


def test_what_a_job_started_before_it_was_asked_to_cancel_is_made_and_the_rest_never_starts(
    live_pipeline, live_queue, live_project, kit, monkeypatch
):
    scene = scripted_scene(live_pipeline, live_project)
    job = live_queue.enqueue_run(live_project, scene, "run", step="voice")
    start, answers = live_queue.start_generation, []

    def start_then_stop(*args):
        """Asked to cancel between the starts of its two lines, in one look of the worker."""
        reason = start(*args)
        if reason is None and not answers:
            answers.append(live_queue.request_cancel(job.id))
        return reason

    monkeypatch.setattr(live_queue, "start_generation", start_then_stop)
    run_until_idle(make_worker(live_pipeline, live_queue, {"models": {"kit/kit-speech": 2}}), live_queue, live_project)

    first = {"step": "voice", "scene": scene, "shot": "shot_01"}
    assert answers[0].current == [first]
    finished = live_queue.get(job.id)
    assert (finished.status, finished.error, finished.progress) == ("cancelled", None, [first])
    assert [request.text for request in kit.calls_of(ModelType.SPEECH)] == ["Nobody expected him back."]


def test_an_image_whose_stopped_job_hadnt_started_it_is_made_once_when_queued_again(live_pipeline, live_queue,
                                                                                    live_project, kit, monkeypatch):
    for name in ("Mara", "Tom"):
        live_pipeline.add_character(live_project, name, "A lighthouse keeper")
    gate = Gate(ModelType.IMAGE)
    # Only Mara's image is held.
    kit.handlers[ModelType.IMAGE] = lambda request: (
        gate(request) if request.prompt.startswith("Character reference of Mara")
        else DEFAULT_OUTPUTS[ModelType.IMAGE](request)
    )
    mara = live_queue.enqueue_asset(live_project, "character", "mara")
    tom = live_queue.enqueue_asset(live_project, "character", "tom")
    worker = make_worker(live_pipeline, live_queue)
    again = []

    def make_the_reference_images():
        # What the page reads once "Stop" has answered: Tom's image isn't being made, so it offers to make it.
        stopped = live_queue.get(tom.id)
        assert (stopped.status, stopped.cancel_requested, stopped.current) == ("running", True, [])
        again.append(live_queue.enqueue_asset(live_project, "character", "tom"))

    try:
        worker.schedule()
        assert gate.entered.wait(WAIT_SECONDS)
        waiting = live_queue.get(tom.id).waiting
        assert [each["reason"] for each in waiting] == ["Waits for kit/kit-image, which runs 1 at a time"]
    finally:
        gate.opened.set()
    # Mara's image is made, which wakes the worker; "Stop" comes just after its next pass has read its jobs, so
    # nothing but the queue keeps that pass from starting Tom's image, which the job queued again then makes too.
    worker.wait(None)
    stop_after_the_look(monkeypatch, live_queue, [mara, tom], then=make_the_reference_images)
    run_until_idle(worker, live_queue, live_project)

    # Tom's image is drawn, and paid for, once: by the job queued again.
    drawn = [request.prompt.split(":")[0] for request in kit.calls_of(ModelType.IMAGE)]
    assert drawn == ["Character reference of Mara", "Character reference of Tom"]
    assert [live_queue.get(job.id).status for job in (mara, tom, *again)] == ["succeeded", "cancelled", "succeeded"]
    assert len(live_pipeline.asset_slot(live_project, "character", "tom").takes) == 1


def test_a_scene_run_waits_to_make_what_an_image_being_made_will_change(live_pipeline, live_queue, live_project, kit):
    """Shot 2's keyframe is done, but matched to Shot 1's, which waits for the hero's image. Its video isn't made of
    that keyframe while the image is being made, and then again of the next one."""
    shots = [
        {"visual": "The hero walks in", "characters": ["hero"], "location": "town"},
        {"visual": "The empty square", "location": "town", "match_shot": 1},
    ]
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(shots=shots))
    # A video model with no room for the matched shot's keyframe, which the video would otherwise wait for itself.
    live_pipeline.store.add_model(Model("kit", "kit-video-plain", ModelType.VIDEO, supports_first_frame=True,
                                        clip_seconds=(4, 8), aspect_ratios=("16:9", "1:1")))
    live_pipeline.set_model(live_project, "video", "kit", "kit-video-plain")
    scene = scripted_scene(live_pipeline, live_project)
    make_references(live_pipeline, live_project, scene)
    for shot_id in ("shot_01", "shot_02"):
        live_pipeline.run(live_project, scene, "keyframe", shot=shot_id)
    live_pipeline.update_character(live_project, "hero", description="A young traveller")
    videos = len(kit.calls_of(ModelType.VIDEO))

    gate, drawn = Gate(ModelType.IMAGE), itertools.count()

    def another_picture(request):
        gate(request)
        return kit_png(f"picture {next(drawn)}")

    kit.handlers[ModelType.IMAGE] = another_picture
    worker = make_worker(live_pipeline, live_queue)
    live_queue.enqueue_asset(live_project, "character", "hero")
    run = live_queue.enqueue_run(live_project, scene, "run_all")
    try:
        worker.schedule()
        assert gate.entered.wait(WAIT_SECONDS)
        worker.schedule()
        assert len(kit.calls_of(ModelType.VIDEO)) == videos
    finally:
        gate.opened.set()

    run_until_idle(worker, live_queue, live_project)
    finished = live_queue.get(run.id)
    assert (finished.status, finished.error) == ("succeeded", None)
    assert len(kit.calls_of(ModelType.VIDEO)) - videos == 2
