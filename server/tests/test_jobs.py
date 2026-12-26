import threading
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import get_args

import pytest
from conftest import DEFAULT_OUTPUTS, images_to_make, kit_project, make_references, states
from sqlalchemy import func, select, update

from server.constants.ai_platforms import ModelType
from server.db.tables import JOB_KINDS, JOB_STATUSES, JobRow
from server.production import failures, speaker_faces
from server.production import worker as worker_module
from server.production.jobs import JobFinishedError, JobKind, JobNotFoundError, JobStatus, _params
from server.production.models import TakeInput
from server.production.store import ProjectNotFoundError, SceneNotFoundError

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

    assert (finished.id, finished.status, finished.error) == (job.id, "succeeded", None)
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
        "lipsync failed for scene 1, Shot 2: Hero's face wasn't found in the video. Mark it on the keyframe, or turn "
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
    assert finished.error.startswith("script failed for scene 1")
    assert finished.progress == []


def test_job_that_cant_run_yet_fails(pipeline, queue, worker, project_id):
    queue.enqueue_run(project_id, pipeline.new_scene(project_id), "run", step="lipsync", shot="shot_01")

    finished = worker.run_once()

    assert (finished.status, finished.error) == ("failed", "That shot isn't in scene 1's script any more")


def test_unexpected_errors_fail_the_job(pipeline, queue, worker, project_id, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(pipeline, "run_target", broken)
    queue.enqueue_run(project_id, pipeline.new_scene(project_id), "run_all")

    monkeypatch.setattr(failures, "new_reference", lambda: "ab12cd")

    failed = worker.run_once()
    assert (failed.status, failed.error) == ("failed", "Something went wrong in Mythra. It's been logged. (ref ab12cd)")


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

    assert (finished.status, finished.cancel_requested) == ("cancelled", True)
    assert finished.progress == [{"step": "script", "scene": scene}]
    assert states(pipeline, project_id, scene)[("script", None)] == "done"
    assert kit.calls_of(ModelType.IMAGE) == []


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
        ("run_all", {"step": "script"}, "takes no step"),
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


def test_deleting_a_scene_or_project_deletes_its_jobs(pipeline, queue, db_sessions, project_id):
    queue.enqueue_run(project_id, pipeline.new_scene(project_id), "run_all")
    queue.enqueue_run(project_id, pipeline.new_scene(project_id), "run_all")
    pipeline.add_character(project_id, "Hero", "A tired traveller")
    queue.enqueue_asset(project_id, "character", "hero")

    pipeline.delete_scene(project_id, 1)
    jobs = [(job.scene, job.kind) for job in queue.for_project(project_id)]
    assert jobs == [(2, "run_all"), (None, "generate_asset")]

    pipeline.delete_project(project_id)
    with db_sessions() as session:
        assert session.scalar(select(func.count()).select_from(JobRow)) == 0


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
