import json
import threading
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import get_args

import pytest
from conftest import (
    DEFAULT_OUTPUTS,
    UnwaitingWorker,
    cancel_once_nothing_more_can_run,
    images_to_make,
    kit_project,
    make_references,
    shot,
    states,
    stop_after_the_look,
)
from sqlalchemy import func, select, update
from test_staging import staged_project

from server.clients.errors import ProviderError
from server.constants.ai_platforms import ModelType
from server.db.tables import JOB_KINDS, JOB_STATUSES, JobRow, LimitUseRow
from server.production import failures, speaker_faces
from server.production import worker as worker_module
from server.production.jobs import JobFinishedError, JobKind, JobNotFoundError, JobStatus, _params
from server.production.models import OneOutput, Only, TakeInput
from server.production.steps import staging_step
from server.production.steps.staging_step import StagingStep
from server.production.store import ProjectNotFoundError, SceneNotFoundError
from server.production.target import Action, Target
from server.production.worker import Worker

LONG_AGO = datetime(2026, 1, 1, tzinfo=UTC)


def set_heartbeat(db_sessions, job_id, when):
    with db_sessions.begin() as session:
        session.execute(update(JobRow).where(JobRow.id == job_id).values(heartbeat_at=when))


def test_the_database_takes_every_job_kind_and_status():
    assert (JOB_KINDS, JOB_STATUSES) == (get_args(JobKind), get_args(JobStatus))


# Order and claiming


def test_jobs_are_claimed_oldest_first_in_one_project_too(pipeline, queue, project_id):
    other = kit_project(pipeline, "Other Movie")
    first = queue.enqueue_run(project_id, pipeline.new_scene(project_id), "run", step="script")
    second = queue.enqueue_run(project_id, 1, "run_all")
    elsewhere = queue.enqueue_run(other, pipeline.new_scene(other), "run_all")

    assert queue.claim("a").id == first.id
    # The second job doesn't wait for the first: which of its targets wait is up to the worker.
    claimed = queue.claim("b")
    assert (claimed.id, claimed.status, claimed.worker) == (second.id, "running", "b")
    assert claimed.started_at is not None and claimed.heartbeat_at is not None
    assert queue.claim("c").id == elsewhere.id
    assert queue.claim("d") is None


# Running


def test_worker_runs_a_scene_and_records_each_target(pipeline, queue, worker, project_id):
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    make_references(pipeline, project_id, scene)
    job = queue.enqueue_run(project_id, scene, "run_all")

    finished = worker.run_once()

    assert (finished.id, finished.status, finished.error, finished.failure) == (job.id, "succeeded", None, None)
    assert finished.finished_at is not None
    # Every slot of the scene that's needed ran once (the reference images were made before it, by their own runs).
    unfinished = {key for key, state in states(pipeline, project_id, scene).items() if state not in ("done", "skipped")}
    assert unfinished == set()
    needed = [status for status in pipeline.status(project_id, scene)
              if status.state != "skipped" and not status.target.is_asset and status.step != "script"]
    assert len(finished.progress) == len(needed)
    assert worker.run_once() is None


def test_a_scene_run_after_reference_image_jobs_makes_the_shots_from_their_images(pipeline, queue, worker,
                                                                                     project_id):
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    images = [queue.enqueue_asset(project_id, each.asset_kind, each.asset_id, each.image)
              for each in images_to_make(pipeline, project_id, scene)]
    job = queue.enqueue_run(project_id, scene, "run_all")

    finished = [worker.run_once() for _ in [*images, job]]

    assert [each.status for each in finished] == ["succeeded"] * (len(images) + 1)
    assert set(states(pipeline, project_id, scene).values()) <= {"done", "skipped"}
    # The scene run made none of them.
    assert not any("asset_kind" in each for each in finished[-1].progress)


def test_a_job_for_lipsync_whose_speaker_isnt_found_fails_saying_so(pipeline, queue, worker, project_id,
                                                                    found_speakers):
    scene = pipeline.new_scene(project_id)
    queue.enqueue_run(project_id, scene, "run_all")
    worker.run_once()
    make_references(pipeline, project_id, scene)
    queue.enqueue_run(project_id, scene, "run_all")
    worker.run_once()
    found_speakers.finding = lambda call: speaker_faces.Found([None, None], 64, 36)
    job = queue.enqueue_run(project_id, scene, "redo", step="lipsync", shot="shot_02")

    finished = worker.run_once()

    assert (finished.id, finished.status) == (job.id, "failed")
    assert finished.error == (
        "Lip sync failed for scene 1, Shot 2: Hero's face wasn't found in the video. Mark it on the keyframe, or turn "
        "lip sync off for this shot if their mouth isn't seen"
    )


def test_a_running_job_shows_the_target_it_works_on(pipeline, queue, worker, project_id, kit):
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    job = queue.enqueue_run(project_id, scene, "run", step="voice")
    # What the job shows while each line is spoken, and what it had finished by then.
    seen = []

    def speak(request):
        running = queue.get(job.id)
        seen.append((running.current, len(running.progress)))
        return DEFAULT_OUTPUTS[ModelType.SPEECH](request)

    kit.handlers[ModelType.SPEECH] = speak
    finished = worker.run_once()

    assert seen == [
        ([{"step": "voice", "scene": scene, "shot": "shot_01"}], 0),
        ([{"step": "voice", "scene": scene, "shot": "shot_02"}], 1),
    ]
    assert (finished.status, finished.current) == ("succeeded", [])


def test_an_asset_job_shows_its_image_while_it_runs(pipeline, queue, worker, project_id, kit):
    pipeline.add_character(project_id, "Hero", "A tired traveller")
    job = queue.enqueue_asset(project_id, "character", "hero")
    seen = []
    kit.handlers[ModelType.IMAGE] = lambda request: seen.append(queue.get(job.id).current) or b"image"

    assert worker.run_once().current == []
    assert seen == [[{"step": "reference_image", "asset_kind": "character", "asset_id": "hero"}]]


def test_worker_runs_one_step_for_one_shot(pipeline, queue, worker, project_id, kit):
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    queue.enqueue_run(project_id, scene, "run", step="voice", shot="shot_02")

    finished = worker.run_once()

    assert finished.progress == [{"step": "voice", "scene": scene, "shot": "shot_02"}]
    assert [request.text for request in kit.calls_of(ModelType.SPEECH)] == ["I'm home."]


def test_redo_job_makes_a_new_take(pipeline, queue, worker, project_id):
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    queue.enqueue_run(project_id, scene, "redo", step="script")

    assert worker.run_once().status == "succeeded"
    assert pipeline.slot(project_id, scene, "script").selected == 2


def test_asset_job_makes_a_reference_image(pipeline, queue, worker, project_id):
    pipeline.add_character(project_id, "Hero", "A tired traveller")
    queue.enqueue_asset(project_id, "character", "hero")

    finished = worker.run_once()

    assert (finished.status, finished.scene) == ("succeeded", None)
    assert finished.progress == [{"step": "reference_image", "asset_kind": "character", "asset_id": "hero"}]
    assert pipeline.asset_status(project_id, "character", "hero").state == "done"


def test_failed_step_fails_the_job(pipeline, queue, worker, project_id, kit):
    kit.handlers[ModelType.TEXT] = lambda prompt: "not a script"
    queue.enqueue_run(project_id, pipeline.new_scene(project_id), "run_all")

    finished = worker.run_once()

    assert finished.status == "failed"
    assert finished.error.startswith("Script failed for scene 1")
    assert finished.progress == []
    # The scene's run says which of its outputs it failed at, apart from why.
    reason = "The model's script isn't JSON"
    assert finished.failure == {"step": "script", "scene": 1, "reason": reason, "more": 0, "rest_made": False}


def test_a_failed_job_of_one_output_tells_the_output_and_why_apart(pipeline, queue, worker, project_id, kit):
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    kit.handlers[ModelType.TEXT] = lambda prompt: "not a script"
    queue.enqueue_run(project_id, scene, "redo", step="script")

    finished = worker.run_once()

    # The error is the whole sentence; its parts are for whoever names the job in their own words. The reason is what
    # the output itself says.
    reason = pipeline.slot(project_id, scene, "script").error
    assert (finished.status, finished.error) == ("failed", "Script failed for scene 1: The model's script isn't JSON")
    assert finished.failure == {"step": "script", "scene": scene, "reason": reason, "more": 0, "rest_made": False}
    assert reason == "The model's script isn't JSON"


def test_a_failed_job_of_a_whole_step_tells_which_output_it_failed_at(pipeline, queue, worker, project_id, kit):
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    voiced = []

    def fail_the_second(request):
        voiced.append(request.text)
        if len(voiced) == 2:
            raise ProviderError("busy", "HTTP 503")
        return DEFAULT_OUTPUTS[ModelType.SPEECH](request)

    kit.handlers[ModelType.SPEECH] = fail_the_second
    queue.enqueue_run(project_id, scene, "run", step="voice")

    finished = worker.run_once()

    [second] = [status for status in pipeline.status(project_id, scene)
                if status.step == "voice" and status.target.shot == "shot_02"]
    assert (finished.status, finished.error) == ("failed", f"Voice failed for scene 1, Shot 2: {second.message}")
    assert finished.progress == [{"step": "voice", "scene": scene, "shot": "shot_01"}]
    assert finished.failure == {
        "step": "voice", "scene": scene, "shot": "shot_02", "reason": second.message, "more": 0, "rest_made": False,
    }


def test_job_that_cant_run_yet_fails(pipeline, queue, worker, project_id):
    queue.enqueue_run(project_id, pipeline.new_scene(project_id), "run", step="lipsync", shot="shot_01")

    finished = worker.run_once()

    assert (finished.status, finished.error) == ("failed", "That shot isn't in scene 1's script any more")
    # It couldn't be started, so its error is about no output of it: there are no parts to tell.
    assert finished.failure is None


def test_unexpected_errors_fail_the_job(pipeline, queue, worker, project_id, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(pipeline, "run_target", broken)
    queue.enqueue_run(project_id, pipeline.new_scene(project_id), "run_all")

    monkeypatch.setattr(failures, "new_reference", lambda: "ab12cd")

    failed = worker.run_once()
    assert (failed.status, failed.error) == ("failed", "Something went wrong in Mythra. It's been logged. (ref ab12cd)")
    assert failed.failure is None


# Cancelling


def test_cancelling_a_queued_job(pipeline, queue, worker, project_id):
    job = queue.enqueue_run(project_id, pipeline.new_scene(project_id), "run_all")

    cancelled = queue.request_cancel(job.id)

    assert (cancelled.status, cancelled.finished_at is not None) == ("cancelled", True)
    assert worker.run_once() is None


def test_cancelling_a_running_job_stops_it_after_the_current_target(pipeline, queue, worker, project_id, kit):
    scene = pipeline.new_scene(project_id)
    job = queue.enqueue_run(project_id, scene, "run_all")

    def write_script_then_cancel(prompt):
        queue.request_cancel(job.id)
        return DEFAULT_OUTPUTS[ModelType.TEXT](prompt)

    kit.handlers[ModelType.TEXT] = write_script_then_cancel

    finished = worker.run_once()

    assert (finished.status, finished.cancel_requested, finished.failure) == ("cancelled", True, None)
    assert finished.progress == [{"step": "script", "scene": scene}]
    assert states(pipeline, project_id, scene)[("script", None)] == "done"
    assert kit.calls_of(ModelType.IMAGE) == []


@pytest.mark.parametrize(("during", "status", "made"), [
    (1, "cancelled", ["shot_01"]), (2, "succeeded", ["shot_01", "shot_02"]),
], ids=["the first", "the last"])
def test_a_job_cancelled_during_a_target_is_cancelled_only_when_another_is_left(pipeline, queue, worker, project_id,
                                                                                kit, during, status, made):
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    job = queue.enqueue_run(project_id, scene, "run", step="voice")

    def speak_then_cancel(request):
        if len(kit.calls_of(ModelType.SPEECH)) == during:
            queue.request_cancel(job.id)
        return DEFAULT_OUTPUTS[ModelType.SPEECH](request)

    kit.handlers[ModelType.SPEECH] = speak_then_cancel

    finished = worker.run_once()

    assert (finished.status, finished.cancel_requested, finished.error) == (status, True, None)
    assert [each["shot"] for each in finished.progress] == made
    assert len(kit.calls_of(ModelType.SPEECH)) == len(made)


def test_a_job_of_one_output_cancelled_while_its_being_made_succeeds(pipeline, queue, worker, project_id, kit,
                                                                     caplog):
    pipeline.add_character(project_id, "Hero", "A tired traveller")
    job = queue.enqueue_asset(project_id, "character", "hero")

    def draw_then_cancel(request):
        queue.request_cancel(job.id)
        return b"image"

    kit.handlers[ModelType.IMAGE] = draw_then_cancel

    with caplog.at_level("INFO", logger="server"):
        finished = worker.run_once()

    assert (finished.status, finished.cancel_requested) == ("succeeded", True)
    assert pipeline.asset_status(project_id, "character", "hero").state == "done"
    # The log says how it ended too, as for a job nobody asked to stop.
    last = [record for record in caplog.records if record.name.endswith("worker")][-1]
    assert (last.getMessage(), last.fields["done"]) == ("job finished", 1)


def test_a_cancelled_job_whose_target_fails_is_failed(pipeline, queue, worker, project_id, kit):
    pipeline.add_character(project_id, "Hero", "A tired traveller")
    job = queue.enqueue_asset(project_id, "character", "hero")

    def cancel_then_fail(request):
        queue.request_cancel(job.id)
        raise ProviderError("busy", "HTTP 503")

    kit.handlers[ModelType.IMAGE] = cancel_then_fail

    finished = worker.run_once()

    assert (finished.status, finished.cancel_requested) == ("failed", True)
    reason = pipeline.asset_status(project_id, "character", "hero").message
    assert finished.error == f"Reference images failed for character Hero: {reason}"
    assert finished.failure == {
        "step": "reference_image", "asset_kind": "character", "asset_id": "hero", "reason": reason, "more": 0,
        "rest_made": False,
    }


def a_steps_run(pipeline, queue, project_id):
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    return queue.enqueue_run(project_id, scene, "run", step="voice")


def a_scene_run(pipeline, queue, project_id):
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    return queue.enqueue_run(project_id, scene, "run_all")


def a_job_of_one_output(pipeline, queue, project_id):
    pipeline.add_character(project_id, "Hero", "A tired traveller")
    return queue.enqueue_asset(project_id, "character", "hero")


# Each start of these models counts toward a limit, so one would show.
COUNTED = {"models": {model: {"per_minute": 50} for model in ("kit/kit-speech", "kit/kit-image")}}


@pytest.mark.parametrize("queued", [a_steps_run, a_scene_run, a_job_of_one_output],
                         ids=["a step's run", "a scene run", "a job of one output"])
def test_a_job_asked_to_cancel_after_the_workers_look_starts_nothing(pipeline, queue, db_sessions, project_id, kit,
                                                                     monkeypatch, queued):
    job = queued(pipeline, queue, project_id)
    calls = len(kit.calls)
    worker = UnwaitingWorker(pipeline, queue, limits=COUNTED)
    stop_after_the_look(monkeypatch, queue, [job])

    finished = worker.run_job()

    assert (finished.status, finished.cancel_requested, finished.error) == ("cancelled", True, None)
    assert (finished.progress, finished.current, finished.waiting) == ([], [], [])
    assert len(kit.calls) == calls
    assert queue.generations(project_id) == []
    with db_sessions() as session:
        assert session.scalar(select(func.count()).select_from(LimitUseRow)) == 0


def test_a_job_asked_to_cancel_as_its_claimed_starts_nothing(pipeline, queue, project_id, kit, monkeypatch):
    job = a_job_of_one_output(pipeline, queue, project_id)
    worker = UnwaitingWorker(pipeline, queue, limits=COUNTED)
    claim = queue.claim

    def claim_then_stop(name):
        """Asked to cancel just after the worker claimed it, in a pass that doesn't read its jobs again."""
        claimed = claim(name)
        if claimed is not None:
            queue.request_cancel(claimed.id)
        return claimed

    monkeypatch.setattr(queue, "claim", claim_then_stop)
    worker.schedule()
    # Only for a worker that started the image all the same: it's let finish, so the test fails for what it asserts.
    while worker._free_threads() < worker.threads:
        worker.wait(None)
        worker.schedule(claim=False)

    finished = queue.get(job.id)
    assert (finished.status, finished.cancel_requested, finished.error) == ("cancelled", True, None)
    assert (finished.progress, finished.current) == ([], [])
    assert kit.calls_of(ModelType.IMAGE) == []


@pytest.mark.parametrize(("elsewhere", "status"), [
    (None, "succeeded"), ("image", "cancelled"), ("earlier", "cancelled"), ("later", "cancelled"),
], ids=["nothing else unfinished", "an image's job queued before it", "another scene's job queued before it",
        "a later job making something"])
def test_a_scene_run_cancelled_during_its_last_target_is_cancelled_only_when_it_would_have_waited(
    pipeline, queue, unwaiting_worker, project_id, kit, monkeypatch, elsewhere, status
):
    pipeline.add_character(project_id, "Stranger", "Someone the script has no part for")
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    make_references(pipeline, project_id, scene)
    # Each is held by another worker that doesn't finish it, and nothing in the scene is made from it: the run makes
    # everything beside it, but would then wait for it before it looked at its scene a last time.
    making_elsewhere = []
    if elsewhere == "image":
        queue.enqueue_asset(project_id, "character", "stranger")
        queue.claim("elsewhere")
    elif elsewhere == "earlier":
        # Not an image's, and it's making nothing, so all that tells is that it's unfinished.
        queue.enqueue_run(project_id, pipeline.new_scene(project_id), "run", step="voice")
        queue.claim("elsewhere")
    job = queue.enqueue_run(project_id, scene, "run_all")
    if elsewhere == "later":
        # Queued after the run, so all that tells is what it's making: a line of another scene, which the other worker
        # starts while the run makes its own first line.
        other = pipeline.new_scene(project_id)
        queue.enqueue_run(project_id, other, "run", step="voice")
        making_elsewhere.append(Action("voice", Target.for_shot(other, "shot_01")))

        def speak_while_the_later_job_starts(request):
            if len(kit.calls_of(ModelType.SPEECH)) == 1:
                queue.start_generation(queue.claim("elsewhere"), making_elsewhere[0], None, exclusive=False)
            return DEFAULT_OUTPUTS[ModelType.SPEECH](request)

        kit.handlers[ModelType.SPEECH] = speak_while_the_later_job_starts
    cancel_once_nothing_more_can_run(monkeypatch, pipeline, queue, job)

    finished = unwaiting_worker.run_job()

    assert (finished.id, finished.status, finished.cancel_requested, finished.error) == (job.id, status, True, None)
    # Either way it made all of its scene.
    assert set(states(pipeline, project_id, scene).values()) <= {"done", "skipped"}
    assert finished.progress[-1] == {"step": "assembly", "scene": scene}
    # Nothing but the later job's line is being made in the project as the run ends.
    assert [action for _, action in queue.generations(project_id)] == making_elsewhere


def test_a_scene_run_cancelled_with_only_outputs_that_arent_ready_left_succeeds(pipeline, queue, unwaiting_worker,
                                                                                project_id, monkeypatch):
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    job = queue.enqueue_run(project_id, scene, "run_all")
    cancel_once_nothing_more_can_run(monkeypatch, pipeline, queue, job)

    finished = unwaiting_worker.run_job()

    # As without the cancel: a scene run makes what can run, and leaves what waits for a reference image that nobody
    # makes without a word.
    assert (finished.status, finished.cancel_requested, finished.error) == ("succeeded", True, None)
    assert [each["step"] for each in finished.progress] == ["voice", "voice", "subtitles"]
    assert states(pipeline, project_id, scene, "keyframe") == {("keyframe", "shot_01"): "pending",
                                                               ("keyframe", "shot_02"): "pending"}


def test_a_cancelled_scene_run_whose_scene_cant_be_looked_at_is_cancelled(pipeline, queue, worker, project_id, kit,
                                                                          monkeypatch, caplog):
    job = queue.enqueue_run(project_id, pipeline.new_scene(project_id), "run_all")

    def broken(*args, **kwargs):
        raise RuntimeError("boom")

    def write_script_then_cancel(prompt):
        queue.request_cancel(job.id)
        # For the look the worker takes at the scene once the script is written, to see what the cancel left.
        monkeypatch.setattr(pipeline, "scene_work", broken)
        return DEFAULT_OUTPUTS[ModelType.TEXT](prompt)

    kit.handlers[ModelType.TEXT] = write_script_then_cancel
    with caplog.at_level("INFO", logger="server"):
        finished = worker.run_once()

    assert (finished.status, finished.error, len(finished.progress)) == ("cancelled", None, 1)
    events = [record.getMessage() for record in caplog.records if record.name.endswith("worker")]
    assert events[-2:] == ["looking at a cancelled job's scene failed", "job cancelled"]
    # The worker goes on to its next job.
    assert worker.run_once() is None


def test_finished_and_missing_jobs_cant_be_cancelled(pipeline, queue, worker, project_id):
    job = queue.enqueue_run(project_id, pipeline.new_scene(project_id), "run_all")
    worker.run_once()

    with pytest.raises(JobFinishedError, match="already finished"):
        queue.request_cancel(job.id)
    with pytest.raises(JobNotFoundError):
        queue.request_cancel(job.id + 1000)


# Workers that stopped


def test_running_job_with_an_old_heartbeat_is_failed(pipeline, queue, db_sessions, project_id):
    job = queue.enqueue_run(project_id, pipeline.new_scene(project_id), "run_all")
    queue.claim("gone")
    set_heartbeat(db_sessions, job.id, LONG_AGO)

    assert queue.mark_stale(now=LONG_AGO + timedelta(minutes=4)) == []
    assert queue.mark_stale(now=LONG_AGO + timedelta(minutes=6)) == [job.id]
    stale = queue.get(job.id)
    assert (stale.status, stale.error) == ("failed", "The worker running this job stopped")


def test_claiming_fails_stale_jobs_so_the_project_can_go_on(pipeline, queue, db_sessions, project_id):
    first = queue.enqueue_run(project_id, pipeline.new_scene(project_id), "run_all")
    second = queue.enqueue_run(project_id, 1, "run_all")
    queue.claim("gone")
    set_heartbeat(db_sessions, first.id, LONG_AGO)

    assert queue.claim("new").id == second.id
    assert queue.get(first.id).status == "failed"


def test_a_stopping_worker_keeps_its_jobs_heartbeats_going_until_they_finish(worker, monkeypatch):
    beats = []
    # The jobs it holds finish by the third time it looks.
    looks = iter([False, False, True])
    monkeypatch.setattr(worker, "_finished", SimpleNamespace(wait=lambda seconds: next(looks)))
    monkeypatch.setattr(worker.queue, "heartbeat", beats.append)
    worker._held = frozenset([7])

    worker.stop()
    worker._beat()

    assert beats == [{7}, {7}]


def test_a_worker_told_to_stop_ends_its_heartbeats_too(worker, monkeypatch):
    # Without taking over the process's signals.
    monkeypatch.setattr(worker_module.signal, "signal", lambda *args: None)
    worker.stop()
    worker.run_forever()
    assert worker._finished.is_set()


@pytest.mark.parametrize("demo", [False, True])
def test_every_worker_sweeps_as_it_starts_and_every_few_minutes(pipeline, queue, monkeypatch, demo):
    monkeypatch.setattr(worker_module.signal, "signal", lambda *args: None)
    clock = [0.0]
    monkeypatch.setattr(worker_module, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    swept = []
    monkeypatch.setattr(pipeline, "purge_trash", lambda: swept.append((clock[0], "trash")), raising=False)
    monkeypatch.setattr(worker_module, "sweep_guests", lambda *args: swept.append((clock[0], "guests")))
    worker = Worker(pipeline, queue, name="w", threads=1, demo=demo)

    def wait(timeout):
        clock[0] += 200
        if clock[0] > 700:
            worker.stop()

    monkeypatch.setattr(worker, "wait", wait)
    worker.run_forever()

    # As it starts, and at the first look ten minutes later; only a demo has guests to sweep.
    each = ["trash", "guests"] if demo else ["trash"]
    assert swept == [(at, what) for at in (0, 600) for what in each]


def test_a_sweep_that_fails_is_logged_and_keeps_no_other_from_running(pipeline, queue, monkeypatch, caplog):
    swept = []

    def fail():
        raise RuntimeError("no disk")

    monkeypatch.setattr(pipeline, "purge_trash", fail, raising=False)
    monkeypatch.setattr(worker_module, "sweep_guests", lambda *args: swept.append("guests"))

    with caplog.at_level("INFO", logger="server"):
        Worker(pipeline, queue, name="w", threads=1, demo=True).sweep()

    assert swept == ["guests"]
    [record] = [record for record in caplog.records if "failed" in record.getMessage()]
    assert (record.getMessage(), record.levelname) == ("purging the trash failed", "ERROR")
    assert "no disk" in str(record.fields["error"])


def test_a_worker_is_woken_only_once_a_generation_counts_as_done(pipeline, queue, worker, project_id):
    # Woken before, it could find nothing done and wait for a generation that has already ended.
    done = []

    class Wake(threading.Event):
        def set(self):
            done.extend(future.done() for run in worker._runs.values() for future in run.running.values())
            super().set()

    worker._wake = Wake()
    scene = pipeline.new_scene(project_id)
    queue.enqueue_run(project_id, scene, "run", step="script")

    assert worker.run_once().status == "succeeded"
    assert done == [True]


def test_heartbeat_updates_only_running_jobs(pipeline, queue, db_sessions, project_id):
    job = queue.enqueue_run(project_id, pipeline.new_scene(project_id), "run_all")
    queue.heartbeat([job.id])
    assert queue.get(job.id).heartbeat_at is None

    queue.claim("w")
    set_heartbeat(db_sessions, job.id, LONG_AGO)
    queue.heartbeat([job.id])
    assert queue.get(job.id).heartbeat_at > LONG_AGO


# Queuing


@pytest.mark.parametrize(
    "kind, args, message",
    [
        ("run", {}, "A step is needed"),
        ("run", {"step": "nope"}, "Unknown step 'nope'"),
        ("run", {"step": "reference_image"}, "for bible assets"),
        ("run", {"step": "voice", "shot": "shot_01", "effect": "sfx_01"}, "isn't per sound effect"),
        ("run", {"step": "sound_effect", "effect": "sfx_01"}, "needs its shot"),
        ("run", {"step": "script", "shot": "shot_01"}, "isn't per shot"),
        ("run", {"step": "voice", "location": "town"}, "isn't per place"),
        ("run", {"step": "staging", "shot": "shot_01"}, "isn't per shot"),
        ("run_all", {"step": "script"}, "takes no step"),
        ("run_all", {"location": "town"}, "takes no step, shot, effect or location"),
        ("run", {"step": "voice", "without_picture": True}, "Only a run of everything"),
        ("redo", {"step": "video", "without_picture": True}, "Only a run of everything"),
    ],
)
def test_queuing_checks_the_target_arguments(pipeline, queue, project_id, kind, args, message):
    pipeline.new_scene(project_id)
    with pytest.raises(ValueError, match=message):
        queue.enqueue_run(project_id, 1, kind, **args)


def test_queuing_needs_the_project_scene_and_asset_to_exist(queue, project_id):
    with pytest.raises(ProjectNotFoundError):
        queue.enqueue_run("nope", 1, "run_all")
    with pytest.raises(SceneNotFoundError):
        queue.enqueue_run(project_id, 1, "run_all")
    with pytest.raises(ValueError, match="No character 'nobody' in the bible"):
        queue.enqueue_asset(project_id, "character", "nobody")
    with pytest.raises(ValueError, match="Unknown asset kind"):
        queue.enqueue_asset(project_id, "vehicle", "lamp")


def test_jobs_are_listed_per_project_and_status(pipeline, queue, project_id):
    other = kit_project(pipeline, "Other Movie")
    first = queue.enqueue_run(project_id, pipeline.new_scene(project_id), "run_all")
    second = queue.enqueue_run(project_id, 1, "run", step="script")
    queue.enqueue_run(other, pipeline.new_scene(other), "run_all")
    queue.request_cancel(second.id)

    assert [job.id for job in queue.for_project(project_id)] == [first.id, second.id]
    assert [job.id for job in queue.for_project(project_id, ["cancelled"])] == [second.id]
    assert [job.id for job in queue.for_project(project_id, ["queued", "running"])] == [first.id]


def test_a_projects_jobs_go_with_a_deleted_scene_and_with_it(pipeline, queue, db_sessions, project_id):
    queue.enqueue_run(project_id, pipeline.new_scene(project_id), "run_all")
    queue.enqueue_run(project_id, pipeline.new_scene(project_id), "run_all")
    pipeline.add_character(project_id, "Hero", "A tired traveller")
    queue.enqueue_asset(project_id, "character", "hero")

    pipeline.delete_scene(project_id, 1)
    jobs = [(job.scene, job.kind) for job in queue.for_project(project_id)]
    assert jobs == [(2, "run_all"), (None, "generate_asset")]

    pipeline.delete_project(project_id)
    pipeline.delete_project_for_good(project_id)
    with db_sessions() as session:
        assert session.scalar(select(func.count()).select_from(JobRow)) == 0


@pytest.mark.parametrize("deleted", ["scene", "project"])
@pytest.mark.parametrize("look", ["targets", "readiness", "scene_work"])
def test_a_job_whose_scene_or_project_is_deleted_as_the_worker_looks_at_it_is_cancelled(
    pipeline, queue, unwaiting_worker, project_id, kit, monkeypatch, caplog, look, deleted
):
    # As it's claimed, as what it could start is looked at, and as a scene run looks for what's left.
    scene = pipeline.new_scene(project_id)
    if look == "scene_work":
        job = queue.enqueue_run(project_id, scene, "run_all")
    else:
        job = queue.enqueue_run(project_id, scene, "run", step="script")
    looks = getattr(pipeline, look)

    def delete_first(*args, **kwargs):
        monkeypatch.setattr(pipeline, look, looks)
        if deleted == "scene":
            pipeline.delete_scene(project_id, scene)
        else:
            pipeline.delete_project(project_id)
        return looks(*args, **kwargs)

    monkeypatch.setattr(pipeline, look, delete_first)

    with caplog.at_level("INFO", logger="server"):
        finished = unwaiting_worker.run_once()

    assert (finished.id, finished.status, finished.error, finished.failure) == (job.id, "cancelled", None, None)
    told = [(record.levelname, record.getMessage()) for record in caplog.records if record.name.endswith("worker")]
    assert told == [("INFO", "job started"), ("INFO", "job cancelled")]
    assert kit.calls == []


def test_a_job_whose_look_meets_another_deleted_scene_fails(pipeline, queue, worker, project_id, monkeypatch):
    # Nobody asked it to stop, so it isn't cancelled.
    queue.enqueue_run(project_id, pipeline.new_scene(project_id), "run", step="script")

    def gone(*args, **kwargs):
        raise SceneNotFoundError("Project 'test-movie' has no scene 7")

    monkeypatch.setattr(pipeline, "readiness", gone)

    finished = worker.run_once()
    assert (finished.status, finished.error) == ("failed", "Project 'test-movie' has no scene 7")


def test_jobs_are_logged(pipeline, queue, worker, project_id, caplog):
    job = queue.enqueue_run(project_id, pipeline.new_scene(project_id), "run_all")
    with caplog.at_level("INFO", logger="server"):
        worker.run_once()

    events = [(record.getMessage(), record.fields) for record in caplog.records if record.name.endswith("worker")]
    assert events[0] == ("job started", {"job": job.id, "project": project_id, "scene": 1, "kind": "run_all"})
    done = len(queue.get(job.id).progress)
    assert events[-1] == ("job finished", {"job": job.id, "project": project_id, "scene": 1, "done": done})


def test_a_jobs_params_are_kept_as_json_and_must_be_fields_of_job():
    assert _params(take=2, references=[TakeInput(output="keyframe/shot_01", take=1)]) == {
        "take": 2, "references": [{"output": "keyframe/shot_01", "take": 1}],
    }
    with pytest.raises(TypeError, match="Job has no field strength"):
        _params(strength=0.5)


# One of a scene's places


@pytest.fixture
def at_two_places(pipeline, project_id, kit, monkeypatch):
    """A scene whose staging is made at two places, the town and the inn, each with its set and nothing made yet."""
    scene = staged_project(pipeline, project_id, kit, more=[shot("Ada comes in", characters=["ada"], location="inn")])
    pipeline.add_location(project_id, "Inn", "A low room", location_id="inn")
    pipeline.run(project_id, scene, "script")
    make_references(pipeline, project_id, scene)
    for place in ("town", "inn"):
        pipeline.generate_asset(project_id, "location", place)
        pipeline.generate_asset(project_id, "location", place, step="set")
    places = [Target.for_place(scene, place) for place in ("town", "inn")]
    monkeypatch.setattr(StagingStep, "targets", lambda self, ctx: places)
    monkeypatch.setattr(staging_step, "why_unstaged", lambda ctx, location: None)
    return scene


@pytest.mark.parametrize(("args", "made"), [
    ({}, ["town", "inn"]),
    ({"location": "inn"}, ["inn"]),
    ({"only": Only(model="kit/kit-text", outputs=[OneOutput(location="inn")])}, ["inn"]),
    # One queued before a staging was a place's.
    ({"only": Only(model="kit/kit-text", outputs=[OneOutput()])}, ["town", "inn"]),
], ids=["every place's", "one", "one it names", "one it names without a place"])
def test_a_job_stages_a_scene_at_the_places_its_for(pipeline, queue, worker, project_id, at_two_places, args, made):
    scene = at_two_places
    job = queue.enqueue_run(project_id, scene, "run", step="staging", **args)
    covered = [place for place in ("town", "inn")
               if job.covers(Action("staging", Target.for_place(scene, place)), needs_work=True)]
    assert covered == made

    finished = worker.run_once()

    assert (finished.status, finished.error) == ("succeeded", None)
    assert finished.progress == [
        {"step": "staging", "scene": scene, "asset_kind": "location", "asset_id": place} for place in made]
    assert [len(pipeline.slot(project_id, scene, "staging", location=place).takes) for place in ("town", "inn")] == [
        int(place in made) for place in ("town", "inn")]


def test_a_redo_and_a_change_are_of_the_place_they_name(pipeline, queue, worker, project_id, kit, at_two_places):
    scene = at_two_places
    pipeline.run(project_id, scene, "staging")

    def taken():
        return [len(pipeline.slot(project_id, scene, "staging", location=place).takes) for place in ("town", "inn")]

    queue.enqueue_run(project_id, scene, "redo", step="staging", location="inn")
    assert (worker.run_once().status, taken()) == ("succeeded", [1, 2])

    there = pipeline.staging_of(project_id, scene, "inn").model_dump(mode="json")
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(there)
    action = pipeline.change_action(project_id, scene, "staging", 1, location="inn", change="Ada sits")
    job = queue.enqueue_change(project_id, action, 1, "Ada sits")
    assert action == job.change_action() == Action("staging", Target.for_place(scene, "inn"))
    assert (worker.run_once().status, taken()) == ("succeeded", [1, 3])


def test_a_scene_run_doesnt_take_a_staging_for_an_image_thats_coming(pipeline, queue, worker, project_id, monkeypatch):
    """A job of a scene at one of its places has a location, as one of the bible's has. Counted as one that makes an
    image, a scene run would go on waiting for it once nothing else in the project is left."""
    scene = pipeline.new_scene(project_id)
    queue.enqueue_run(project_id, scene, "redo", step="staging", location="town")
    queue.enqueue_run(project_id, scene, "run_all")
    queue.claim("elsewhere")
    run = worker._hold(queue.claim(worker.name))

    worker._candidates(run)

    assert run.images_coming is False
