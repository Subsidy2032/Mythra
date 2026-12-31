"""Jobs whose provider refuses a request for a rate limit: what waits and starts again, and what fails instead, since
nothing that's paid for may be made twice (server/production/worker.py, backoff.py and Pipeline.run_target)."""

import json
import threading
import urllib.error
import urllib.request
from email.message import Message
from io import BytesIO

import pytest
from conftest import (
    DEFAULT_OUTPUTS,
    PASSING,
    Answer,
    ClockedWorker,
    make_references,
    met,
    produce,
    rate_limited,
    states,
    use_api_keys,
)
from sqlalchemy import func, select

from server.clients.errors import ProviderError, RateLimit
from server.clients.kling_client import kling_api
from server.clients.mock_client.mock_mp4 import mp4, panning
from server.constants.ai_platforms import ModelType
from server.db.tables import ChargeRow, LimitUseRow
from server.production.target import Action, Target
from server.production.worker import STOPPED_WAITING

BUSY = "Kit is busy or can't be reached right now. Try again in a few minutes."


@pytest.fixture
def worker(pipeline, queue, clock):
    return ClockedWorker(pipeline, queue, clock)


def refuse_first(kit, model_type: ModelType, *errors: ProviderError) -> None:
    """Have the first calls of a model type fail with errors, one each, and later ones go through."""
    left = list(errors)

    def handler(request):
        if left:
            raise left.pop(0)
        return DEFAULT_OUTPUTS[model_type](request)

    kit.handlers[model_type] = handler


def scripted_scene(pipeline, project_id) -> int:
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    return scene


def test_a_refused_line_waits_and_is_then_made(pipeline, queue, clock, project_id, kit, db_sessions):
    worker = ClockedWorker(pipeline, queue, clock, limits={"models": {"kit/kit-speech": {"per_minute": 9}}})
    scene = scripted_scene(pipeline, project_id)
    # The line failed before, which its slot goes on saying until it's made.
    refuse_first(kit, ModelType.SPEECH, ProviderError("failed", "HTTP 500", provider="Kit"), rate_limited(25))
    queue.enqueue_run(project_id, scene, "run", step="voice", shot="shot_01")
    failed = worker.run_job()
    before = pipeline.slot(project_id, scene, "voice", shot="shot_01")
    assert (failed.status, before.error) == ("failed", "Kit couldn't make it this time. Try again.")
    job = queue.enqueue_run(project_id, scene, "run", step="voice", shot="shot_01")
    seen = []

    def look():
        running = queue.get(job.id)
        seen.append((running.status, running.current, running.waiting))
        assert queue.generations(project_id) == []
        assert pipeline.slot(project_id, scene, "voice", shot="shot_01") == before

    worker.while_waiting = look
    finished = worker.run_job()

    assert (finished.status, finished.error, finished.waiting) == ("succeeded", None, [])
    # It says why it waits, in the same words for the whole wait.
    waiting = {"step": "voice", "scene": scene, "shot": "shot_01",
               "reason": "Waits for kit/kit-speech: Kit takes no more requests for now, so it's asked again within "
                         "25 seconds"}
    assert seen == [("running", [], [waiting])] * 25
    slot = pipeline.slot(project_id, scene, "voice", shot="shot_01")
    assert (len(slot.takes), slot.error) == (1, None)
    with db_sessions() as session:
        charges = session.execute(
            select(ChargeRow.succeeded, ChargeRow.take, ChargeRow.usage).where(ChargeRow.step == "voice")
            .order_by(ChargeRow.id)
        ).all()
        uses = session.scalar(select(func.count()).select_from(LimitUseRow))
    # The refused call is recorded, and counts toward the limits, as one that failed does.
    assert [(succeeded, take) for succeeded, take, _ in charges] == [(False, None), (False, None), (True, 1)]
    assert charges[1].usage == {}
    assert uses == 3


def test_a_line_always_refused_fails_after_five_waits(pipeline, queue, worker, clock, project_id, kit):
    scene = scripted_scene(pipeline, project_id)
    asked = []

    def refuse(request):
        asked.append(clock.now)
        raise rate_limited()

    kit.handlers[ModelType.SPEECH] = refuse
    queue.enqueue_run(project_id, scene, "run", step="voice", shot="shot_01")

    finished = worker.run_job()

    assert asked == [0, 10, 30, 70, 150, 310]
    assert (finished.status, finished.error) == ("failed", f"Voice failed for scene 1, Shot 1: {BUSY}")
    assert pipeline.slot(project_id, scene, "voice", shot="shot_01").error == BUSY


def test_a_wait_longer_than_5_minutes_fails_at_once_saying_when_to_try_again(pipeline, queue, worker, clock,
                                                                             project_id, kit):
    scene = scripted_scene(pipeline, project_id)
    refuse_first(kit, ModelType.SPEECH, rate_limited(3600))
    queue.enqueue_run(project_id, scene, "run", step="voice", shot="shot_01")

    finished = worker.run_job()

    assert (finished.status, finished.error) == (
        "failed",
        "Voice failed for scene 1, Shot 1: Kit takes no more requests from Mythra's account for now. Try again in "
        "about 60 minutes.",
    )
    assert (len(kit.calls_of(ModelType.SPEECH)), clock.now) == (1, 0)


@pytest.mark.parametrize("error", [
    # The account is out of credit, which some providers say with a 429.
    ProviderError("setup", "HTTP 429", provider="Kit", out_of_credit=True, rate_limit=RateLimit(5, nothing_made=True)),
    # The request refused was about something already submitted.
    rate_limited(5, nothing_made=False),
    ProviderError("busy", "HTTP 503", provider="Kit"),
    # It may have been taken all the same, though the failure passes.
    ProviderError("busy", "HTTP 503", provider="Kit", passing=True),
])
def test_what_waiting_wont_help_or_would_pay_for_twice_fails_at_once(pipeline, queue, worker, clock, project_id, kit,
                                                                     error):
    scene = scripted_scene(pipeline, project_id)
    refuse_first(kit, ModelType.SPEECH, error)
    queue.enqueue_run(project_id, scene, "run", step="voice", shot="shot_01")

    finished = worker.run_job()

    assert finished.status == "failed"
    assert (len(kit.calls_of(ModelType.SPEECH)), clock.now) == (1, 0)
    assert worker.backoff.reason("kit/kit-speech") is None


def test_the_other_targets_of_a_job_follow_the_one_that_waited(pipeline, queue, worker, project_id, kit):
    scene = scripted_scene(pipeline, project_id)
    refuse_first(kit, ModelType.SPEECH, rate_limited())
    queue.enqueue_run(project_id, scene, "run", step="voice")

    finished = worker.run_job()

    assert (finished.status, [each["shot"] for each in finished.progress]) == ("succeeded", ["shot_01", "shot_02"])
    # The line refused goes first again.
    asked = [request.text for request in kit.calls_of(ModelType.SPEECH)]
    assert asked == ["Nobody expected him back.", "Nobody expected him back.", "I'm home."]


def test_a_job_is_cancelled_while_it_waits(pipeline, queue, worker, clock, project_id, kit):
    scene = scripted_scene(pipeline, project_id)
    refuse_first(kit, ModelType.SPEECH, rate_limited(200))
    job = queue.enqueue_run(project_id, scene, "run", step="voice", shot="shot_01")
    worker.while_waiting = lambda: queue.request_cancel(job.id)

    finished = worker.run_job()

    assert (finished.status, finished.error, finished.waiting) == ("cancelled", None, [])
    # At the next look, not once the wait ends.
    assert (len(kit.calls_of(ModelType.SPEECH)), clock.now) == (1, 1)
    slot = pipeline.slot(project_id, scene, "voice", shot="shot_01")
    assert (slot.takes, slot.error) == ([], None)


@pytest.mark.parametrize("restored", [False, True])
@pytest.mark.parametrize("deleted", ["scene", "project"])
@pytest.mark.parametrize("kind", ["step", "scene"])
def test_deleting_the_scene_or_project_of_a_job_that_waits_ends_it(pipeline, queue, worker, clock, project_id, kit,
                                                                   caplog, kind, deleted, restored):
    scene = scripted_scene(pipeline, project_id)
    make_references(pipeline, project_id, scene)
    refuse_first(kit, ModelType.SPEECH, rate_limited(200))
    asked = {"kind": "run", "step": "voice", "shot": "shot_01"} if kind == "step" else {"kind": "run_all"}
    queue.enqueue_run(project_id, scene, **asked)
    calls = []

    def delete():
        calls.append(len(kit.calls))
        if deleted == "scene":
            pipeline.delete_scene(project_id, scene)
        else:
            pipeline.delete_project(project_id)
        if restored and deleted == "scene":
            pipeline.restore_scene(project_id, scene)
        elif restored:
            pipeline.restore_project(project_id)

    worker.while_waiting = delete

    with caplog.at_level("INFO", logger="server"):
        finished = worker.run_job()

    # It ends at the next look, asks no model for anything more, restored meanwhile or not, and it's no problem.
    assert (finished.status, finished.error, finished.waiting) == ("cancelled", None, [])
    assert (calls, clock.now) == ([len(kit.calls)], 1)
    told = [record for record in caplog.records if record.name.endswith("worker")]
    assert [record.getMessage() for record in told if record.levelname != "INFO"] == []
    assert told[-1].getMessage() == "job cancelled"


def test_a_job_cancelled_during_a_request_thats_put_off_for_a_rate_limit_is_cancelled(pipeline, queue, worker, clock,
                                                                                      project_id, kit):
    scene = scripted_scene(pipeline, project_id)
    job = queue.enqueue_run(project_id, scene, "run", step="voice", shot="shot_01")

    def cancel_then_refuse(request):
        queue.request_cancel(job.id)
        raise rate_limited(200)

    kit.handlers[ModelType.SPEECH] = cancel_then_refuse

    finished = worker.run_job()

    # Not succeeded, though it was the job's one target: the line was put off, not made, so the cancel left it unmade.
    assert (finished.status, finished.cancel_requested, finished.error) == ("cancelled", True, None)
    assert (finished.progress, finished.waiting) == ([], [])
    # Asked once, and it ends at the next look rather than wait.
    assert (len(kit.calls_of(ModelType.SPEECH)), clock.now) == (1, 0)
    slot = pipeline.slot(project_id, scene, "voice", shot="shot_01")
    assert (slot.takes, slot.error) == ([], None)


@pytest.mark.parametrize("waited", [0, 200], ids=["in the wait", "as it ends"])
@pytest.mark.parametrize("queued", ["step", "scene"])
def test_a_worker_told_to_stop_submits_nothing_after_a_wait(pipeline, queue, worker, clock, project_id, kit, queued,
                                                            waited):
    scene = scripted_scene(pipeline, project_id)
    refuse_first(kit, ModelType.SPEECH, rate_limited(200))
    if queued == "step":
        queue.enqueue_run(project_id, scene, "run", step="voice", shot="shot_01")
    else:
        queue.enqueue_run(project_id, scene, "run_all")

    def stop():
        clock.now += waited
        worker.stop()

    worker.while_waiting = stop

    finished = worker.run_job()

    assert (finished.status, finished.error, finished.waiting) == ("failed", STOPPED_WAITING, [])
    asked = [request.text for request in kit.calls_of(ModelType.SPEECH)]
    assert asked.count("Nobody expected him back.") == 1
    slot = pipeline.slot(project_id, scene, "voice", shot="shot_01")
    assert (slot.takes, slot.error) == ([], None)


def test_a_later_job_doesnt_use_what_a_job_stopped_in_a_wait_was_to_replace(
    live_pipeline, live_queue, live_project, kit, clock
):
    scene = scripted_scene(live_pipeline, live_project)
    worker = ClockedWorker(live_pipeline, live_queue, clock)
    make_references(live_pipeline, live_project, scene)
    live_pipeline.run(live_project, scene, "voice", shot="shot_01")
    live_pipeline.run(live_project, scene, "keyframe", shot="shot_01")
    refuse_first(kit, ModelType.IMAGE, rate_limited(200))
    keyframe = live_queue.enqueue_run(live_project, scene, "redo", step="keyframe", shot="shot_01")
    video = live_queue.enqueue_run(live_project, scene, "run", step="video", shot="shot_01")
    settle(worker)
    assert [live_queue.get(job.id).status for job in (keyframe, video)] == ["running", "running"]

    worker.stop()
    settle(worker)
    # The video is looked at again once the keyframe's job has failed.
    settle(worker)

    assert [(live_queue.get(job.id).status, live_queue.get(job.id).error) for job in (keyframe, video)] == [
        ("failed", STOPPED_WAITING), ("failed", STOPPED_WAITING),
    ]
    assert kit.calls_of(ModelType.VIDEO) == []


def test_a_job_that_only_waited_for_the_refused_model_submits_nothing_after_the_stop(
    live_pipeline, live_queue, live_project, kit, clock
):
    scene = scripted_scene(live_pipeline, live_project)
    worker = ClockedWorker(live_pipeline, live_queue, clock)
    refuse_first(kit, ModelType.SPEECH, rate_limited(200))
    jobs = [
        live_queue.enqueue_run(live_project, scene, "run", step="voice", shot=shot) for shot in ("shot_01", "shot_02")
    ]
    settle(worker)

    # Neither job has looked since the wait ended.
    clock.sleep(200)
    worker.stop()
    settle(worker)

    assert [live_queue.get(job.id).error for job in jobs] == [STOPPED_WAITING, STOPPED_WAITING]
    assert len(kit.calls_of(ModelType.SPEECH)) == 1


def test_a_job_stopped_in_a_wait_leaves_unrelated_later_jobs_alone(
    live_pipeline, live_queue, live_project, kit, clock
):
    scene = scripted_scene(live_pipeline, live_project)
    worker = ClockedWorker(live_pipeline, live_queue, clock)
    make_references(live_pipeline, live_project, scene)
    refuse_first(kit, ModelType.SPEECH, rate_limited(200))
    voice = live_queue.enqueue_run(live_project, scene, "run", step="voice", shot="shot_01")
    settle(worker)
    keyframe = live_queue.enqueue_run(live_project, scene, "run", step="keyframe", shot="shot_01")

    worker.stop()
    settle(worker)

    assert [live_queue.get(job.id).status for job in (voice, keyframe)] == ["failed", "succeeded"]


def test_a_job_stopped_in_a_wait_stops_what_waits_for_a_job_that_waited_for_it(
    live_pipeline, live_queue, live_project, kit, clock
):
    scene = scripted_scene(live_pipeline, live_project)
    worker = ClockedWorker(live_pipeline, live_queue, clock)
    make_references(live_pipeline, live_project, scene)
    for step in ("voice", "keyframe", "video"):
        live_pipeline.run(live_project, scene, step, shot="shot_02")
    made = len(kit.calls_of(ModelType.VIDEO))
    refuse_first(kit, ModelType.IMAGE, rate_limited(200))
    jobs = [
        live_queue.enqueue_run(live_project, scene, "redo", step="keyframe", shot="shot_02"),
        live_queue.enqueue_run(live_project, scene, "redo", step="video", shot="shot_02"),
        live_queue.enqueue_run(live_project, scene, "run", step="lipsync", shot="shot_02"),
    ]
    settle(worker)

    worker.stop()
    for _ in jobs:
        settle(worker)

    assert [live_queue.get(job.id).error for job in jobs] == [STOPPED_WAITING] * 3
    assert (len(kit.calls_of(ModelType.VIDEO)), kit.calls_of(ModelType.LIPSYNC)) == (made, [])


def test_what_a_job_stopped_in_a_wait_still_finished_is_used(live_pipeline, live_queue, live_project, kit, clock):
    scene = scripted_scene(live_pipeline, live_project)
    worker = ClockedWorker(live_pipeline, live_queue, clock, threads=2,
                           limits={"models": {"kit/kit-speech": {"at_once": 2}}})
    make_references(live_pipeline, live_project, scene)
    for step in ("voice", "keyframe"):
        live_pipeline.run(live_project, scene, step)
    stopped = threading.Event()

    def speak(request):
        if request.text == "Nobody expected him back.":
            raise rate_limited(200)
        assert stopped.wait(30)
        return DEFAULT_OUTPUTS[ModelType.SPEECH](request)

    kit.handlers[ModelType.SPEECH] = speak
    voices = live_queue.enqueue_run(live_project, scene, "redo", step="voice")
    refused, spoken = [
        live_queue.enqueue_run(live_project, scene, "run", step="video", shot=shot) for shot in ("shot_01", "shot_02")
    ]
    worker.schedule()
    while live_queue.get(spoken.id).status == "queued":
        worker.wait(None)
        worker.schedule()

    worker.stop()
    worker.schedule()
    worker.schedule()

    # The second line is still being made: the first shot's video has nothing to wait for any more, the second's has.
    assert [live_queue.get(job.id).status for job in (voices, refused, spoken)] == ["running", "failed", "running"]

    stopped.set()
    settle(worker)
    settle(worker)

    assert [live_queue.get(job.id).status for job in (voices, refused, spoken)] == ["failed", "failed", "succeeded"]
    assert len(kit.calls_of(ModelType.VIDEO)) == 1


def test_a_job_whose_wait_is_over_is_finished_after_a_stop(live_pipeline, live_queue, live_project, kit, clock):
    scene = scripted_scene(live_pipeline, live_project)
    worker = ClockedWorker(live_pipeline, live_queue, clock)
    left = [rate_limited()]

    def speak(request):
        if left:
            raise left.pop()
        # Told to stop while the first line is made, with the second still to start.
        worker.stop()
        return DEFAULT_OUTPUTS[ModelType.SPEECH](request)

    kit.handlers[ModelType.SPEECH] = speak
    live_queue.enqueue_run(live_project, scene, "run", step="voice")

    finished = worker.run_job()

    assert (finished.status, finished.error) == ("succeeded", None)
    # The refused one, and the two lines.
    assert len(kit.calls_of(ModelType.SPEECH)) == 3


def test_the_project_can_be_edited_while_its_script_waits(pipeline, queue, worker, project_id, kit):
    scene = pipeline.new_scene(project_id)
    refuse_first(kit, ModelType.TEXT, rate_limited())
    queue.enqueue_run(project_id, scene, "run", step="script")

    def add_a_document():
        # What the API checks before it saves an edit.
        queue.ensure_editable(project_id)
        pipeline.add_document(project_id, "Notes", "The hero limps.")
        worker.while_waiting = lambda: None

    worker.while_waiting = add_a_document
    finished = worker.run_job()

    assert (finished.status, finished.error) == ("succeeded", None)
    # It starts from the project as it is then.
    first, second = kit.calls_of(ModelType.TEXT)
    assert "The hero limps." in second and "The hero limps." not in first
    assert len(pipeline.slot(project_id, scene, "script").takes) == 1


def test_a_scene_run_makes_each_output_once_whatever_waited(pipeline, queue, worker, project_id, kit):
    scene = scripted_scene(pipeline, project_id)
    make_references(pipeline, project_id, scene)
    for model_type in (ModelType.SPEECH, ModelType.IMAGE, ModelType.VIDEO):
        refuse_first(kit, model_type, rate_limited())
    queue.enqueue_run(project_id, scene, "run_all")

    finished = worker.run_job()

    assert (finished.status, finished.error) == ("succeeded", None)
    assert set(states(pipeline, project_id, scene).values()) <= {"done", "skipped"}
    for step in ("voice", "keyframe", "video"):
        for shot in ("shot_01", "shot_02"):
            assert len(pipeline.slot(project_id, scene, step, shot=shot).takes) == 1
    made = [json.dumps(each) for each in finished.progress]
    assert len(made) == len(set(made))


def test_a_change_of_a_take_waits_too_and_leaves_the_output_as_it_was_if_given_up_on(pipeline, queue, worker,
                                                                                     project_id, kit):
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene)
    keyframe = Action("keyframe", Target.for_shot(scene, "shot_01"))
    refuse_first(kit, ModelType.IMAGE, rate_limited())
    queue.enqueue_change(project_id, keyframe, 1, "Brighter")

    assert worker.run_job().status == "succeeded"
    assert [take.source for take in pipeline.slot(project_id, scene, "keyframe", shot="shot_01").takes] == [
        "generated", "changed",
    ]

    refuse_first(kit, ModelType.IMAGE, rate_limited(3600))
    queue.enqueue_change(project_id, keyframe, 1, "Darker")
    failed = worker.run_job()

    assert failed.status == "failed" and "Try again in about 60 minutes" in failed.error
    slot = pipeline.slot(project_id, scene, "keyframe", shot="shot_01")
    assert (len(slot.takes), slot.error) == (2, None)
    assert states(pipeline, project_id, scene)[("keyframe", "shot_01")] == "done"


def test_a_change_put_off_until_the_day_is_used_up_leaves_the_output_as_it_was(pipeline, queue, clock, project_id,
                                                                               kit):
    worker = ClockedWorker(pipeline, queue, clock, limits={"models": {"kit/kit-image": {"per_day": 1}}})
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene)
    before, made = states(pipeline, project_id, scene), len(kit.calls_of(ModelType.IMAGE))
    # Its first start uses up the day, though the provider refuses it.
    refuse_first(kit, ModelType.IMAGE, rate_limited())
    queue.enqueue_change(project_id, Action("keyframe", Target.for_shot(scene, "shot_01")), 1, "Brighter")

    failed = worker.run_job()

    failure, reason = (failed.error or "").split(": ", 1)
    assert (failed.status, failure) == ("failed", "Changing take 1 of the keyframe for scene 1, Shot 1 failed")
    assert reason.startswith("kit/kit-image takes 1 a day")
    assert len(kit.calls_of(ModelType.IMAGE)) == made + 1
    slot = pipeline.slot(project_id, scene, "keyframe", shot="shot_01")
    assert (len(slot.takes), slot.error) == (1, None)
    assert states(pipeline, project_id, scene) == before
    # A scene run has nothing to pay for again.
    assert pipeline.next_actions(project_id, scene) == []


def test_running_a_step_outside_a_job_fails_as_any_error_does(pipeline, project_id, kit):
    scene = scripted_scene(pipeline, project_id)
    refuse_first(kit, ModelType.SPEECH, rate_limited())

    with pytest.raises(Exception, match="Voice failed for scene 1, Shot 1: Kit is busy"):
        pipeline.run(project_id, scene, "voice", "shot_01")
    assert pipeline.slot(project_id, scene, "voice", shot="shot_01").error == BUSY


# Several jobs, in threads with their own database sessions


def settle(*workers) -> None:
    """Look for what each worker can start, and wait for all that starts to end."""
    for worker in workers:
        worker.schedule()
        while worker._free_threads() < worker.threads:
            worker.wait(None)
            worker.schedule()


def test_a_models_other_jobs_wait_with_it_and_another_models_run(live_pipeline, live_queue, live_project, kit, clock):
    scene = scripted_scene(live_pipeline, live_project)
    refuse_first(kit, ModelType.SPEECH, rate_limited())
    first = live_queue.enqueue_run(live_project, scene, "run", step="voice", shot="shot_01")
    second = live_queue.enqueue_run(live_project, scene, "run", step="voice", shot="shot_02")
    image = live_queue.enqueue_asset(live_project, "character", "hero")
    worker = ClockedWorker(live_pipeline, live_queue, clock, threads=4)

    settle(worker)

    assert live_queue.get(image.id).status == "succeeded"
    assert len(kit.calls_of(ModelType.SPEECH)) == 1
    [waits], [waits_too] = live_queue.get(first.id).waiting, live_queue.get(second.id).waiting
    assert waits["reason"] == waits_too["reason"] and "Kit takes no more requests for now" in waits["reason"]

    clock.sleep(10)
    settle(worker)

    assert [live_queue.get(job.id).status for job in (first, second)] == ["succeeded", "succeeded"]
    assert len(kit.calls_of(ModelType.SPEECH)) == 3


def test_lines_refused_together_are_each_made_once(live_pipeline, live_queue, live_project, kit, clock):
    scene = scripted_scene(live_pipeline, live_project)
    refuse_first(kit, ModelType.SPEECH, rate_limited(), rate_limited())
    job = live_queue.enqueue_run(live_project, scene, "run", step="voice")
    worker = ClockedWorker(live_pipeline, live_queue, clock, threads=4, limits={"models": {"kit/kit-speech": 2}})

    settle(worker)
    assert len(live_queue.get(job.id).waiting) == 2
    clock.sleep(10)
    settle(worker)

    assert live_queue.get(job.id).status == "succeeded"
    assert len(kit.calls_of(ModelType.SPEECH)) == 4
    for shot in ("shot_01", "shot_02"):
        assert len(live_pipeline.slot(live_project, scene, "voice", shot=shot).takes) == 1


def test_each_worker_learns_of_the_limit_from_a_refusal_of_its_own(live_pipeline, live_queue, live_project, kit, clock):
    scene = scripted_scene(live_pipeline, live_project)
    refuse_first(kit, ModelType.SPEECH, rate_limited(), rate_limited())
    jobs = [live_queue.enqueue_run(live_project, scene, "run", step="voice", shot=shot)
            for shot in ("shot_01", "shot_02")]
    # Each has one thread, so it claims one of the jobs while it generates.
    workers = [ClockedWorker(live_pipeline, live_queue, clock) for _ in jobs]
    for worker, job in zip(workers, jobs, strict=True):
        worker._start(worker._hold(live_queue.claim(worker.name)))
        assert list(worker._runs) == [job.id]
        worker.wait(None)

    settle(*workers)
    assert [len(live_queue.get(job.id).waiting) for job in jobs] == [1, 1]
    clock.sleep(10)
    settle(*workers)

    assert [live_queue.get(job.id).status for job in jobs] == ["succeeded", "succeeded"]
    for shot in ("shot_01", "shot_02"):
        assert len(live_pipeline.slot(live_project, scene, "voice", shot=shot).takes) == 1


# A task that's submitted is paid for

PNG = b"\x89PNG\r\n\x1a\n a keyframe"
CLIP = mp4(64, 36, (200, 40, 40), panning(64, 36, 4))
VIDEO_URL = "https://v1-kling.klingai.com/output/task-1.mp4"


class Kling:
    """Kling's API, answering create, status and download requests, each refused with a 429 while refusing says so, or
    meeting problem instead when there is one."""

    def __init__(self, refusing, problem=None) -> None:
        # How many requests of each kind to refuse first.
        self.refusing = dict(refusing)
        self.problem = problem
        self.asked = {"create": 0, "status": 0, "download": 0}

    def __call__(self, request, timeout):
        url = request.full_url
        kind = "download" if url == VIDEO_URL else "status" if "/tasks?" in url else "create"
        self.asked[kind] += 1
        if self.asked[kind] <= self.refusing.get(kind, 0):
            if self.problem is not None:
                return met(self.problem)
            answer = BytesIO(json.dumps({"code": 1302, "message": "Slow down"}).encode())
            raise urllib.error.HTTPError(url, 429, "Refused", Message(), answer)
        task = {"id": "task-1", "status": "submitted"}
        done = task | {"status": "succeeded", "outputs": [{"type": "video", "url": VIDEO_URL}]}
        return Answer({"create": lambda: json.dumps({"code": 0, "data": task}).encode(),
                       "status": lambda: json.dumps({"code": 0, "data": [done]}).encode(),
                       "download": lambda: CLIP}[kind]())


@pytest.fixture
def kling_job(pipeline, queue, project_id, kit, keys, monkeypatch):
    """Queues a new take of a shot's video by Kling, whose API refuses what refusing says, or has it meet
    problem; returns the API."""
    kit.handlers[ModelType.IMAGE] = lambda request: PNG
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene)
    keys.set("kling", "test-key")
    use_api_keys(monkeypatch, kling="test-key")
    pipeline.set_model(project_id, "video", "kling", "kling-4.0")

    def start(problem=None, **refusing) -> Kling:
        kling = Kling(refusing, problem)
        monkeypatch.setattr(urllib.request, "urlopen", kling)
        queue.enqueue_run(project_id, scene, "redo", step="video", shot="shot_01")
        return kling

    return start


def test_a_refused_submission_is_made_again(kling_job, worker, clock):
    kling = kling_job(create=1)

    finished = worker.run_job()

    assert (finished.status, finished.error) == ("succeeded", None)
    assert kling.asked == {"create": 2, "status": 1, "download": 1}
    assert clock.now == 10 + kling_api.POLL_SECONDS


def test_a_submitted_task_isnt_submitted_again(kling_job, worker, pipeline, project_id):
    kling = kling_job(status=1, download=1)

    finished = worker.run_job()

    assert (finished.status, finished.error) == ("succeeded", None)
    assert kling.asked == {"create": 1, "status": 2, "download": 2}
    assert len(pipeline.slot(project_id, 1, "video", shot="shot_01").takes) == 2


@pytest.mark.parametrize("kind", ["status", "download"])
def test_a_submitted_task_whose_answers_are_always_refused_fails(kling_job, worker, kind):
    kling = kling_job(**{kind: 1000})

    finished = worker.run_job()

    assert finished.status == "failed" and "Kling is busy" in finished.error
    assert kling.asked["create"] == 1
    # Kling's other clips needn't wait: it took this one.
    assert worker.backoff.reason("kling/kling-4.0") is None


@pytest.mark.parametrize("problem", PASSING)
def test_a_submitted_task_is_kept_through_failures_that_pass(kling_job, worker, pipeline, project_id, clock, problem):
    kling = kling_job(PASSING[problem], status=2, download=2)

    finished = worker.run_job()

    assert (finished.status, finished.error) == ("succeeded", None)
    assert kling.asked == {"create": 1, "status": 3, "download": 3}
    assert len(pipeline.slot(project_id, 1, "video", shot="shot_01").takes) == 2
    assert clock.slept == [kling_api.POLL_SECONDS, 10, 20, 10, 20]


@pytest.mark.parametrize("problem", PASSING)
def test_a_submission_that_meets_a_failure_that_passes_is_never_sent_again(kling_job, worker, clock, problem):
    kling = kling_job(PASSING[problem], create=1)

    finished = worker.run_job()

    assert finished.status == "failed" and "Kling is busy" in finished.error
    assert kling.asked == {"create": 1, "status": 0, "download": 0}
    assert clock.now == 0


def test_a_clip_that_never_downloads_fails_and_costs_what_it_used(kling_job, worker, clock, db_sessions, caplog):
    kling = kling_job(PASSING["HTTP 503"], download=1000)

    finished = worker.run_job()

    assert finished.status == "failed" and "Kling is busy" in finished.error
    assert kling.asked == {"create": 1, "status": 1, "download": 6}
    assert clock.now == kling_api.POLL_SECONDS + 300
    with db_sessions() as session:
        [(succeeded, usage)] = session.execute(
            select(ChargeRow.succeeded, ChargeRow.usage).where(ChargeRow.model == "kling/kling-4.0")
        ).all()
    assert not succeeded and usage["seconds"] > 0
    # The link to the clip is signed, so the log doesn't have it.
    logged = [record.fields for record in caplog.records if hasattr(record, "fields")]
    assert any("couldn't be downloaded" in str(fields) for fields in logged)
    assert VIDEO_URL not in str(logged)
