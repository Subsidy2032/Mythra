"""Making again what another model made: the status says which of a step's outputs in use another model made, and a redo
that names some of them, as the person was shown them, makes those with the model they were shown, and nothing else."""

import json

import pytest
from conftest import kit_mp3, kit_png, kit_video, produce, script_dict, shot, states, wav
from sqlalchemy import update
from test_model_use import GapWorker, another, edit

from server.clients.payloads import VideoInput
from server.constants.ai_platforms import ModelType
from server.db.tables import JobRow, TakeRow
from server.production.crops import Crop
from server.production.models import Editing, EffectEdit, RemadeOutput, Remake, ShotEdit
from server.production.pipeline import OtherModel
from server.production.target import Action, Target

SHOTS = ("shot_01", "shot_02", "shot_03")
BELL = {"description": "A bell", "start_seconds": 1.0, "duration_seconds": 1.0}
SCENE_1 = "/projects/test-movie/scenes/1"
OLD, NEW = "kit/kit-video", "kit/kit-video-2"
BY_ANOTHER = OtherModel(made_by=OLD, now=NEW)


def make_scene(pipeline, project_id, kit) -> None:
    """Scene 1, made whole: a bell tower with a line told over it, a dialogue shot that's lip-synced, and a crow."""
    shots = [
        shot("The bell tower", location="town", line="Nobody expected him back.", seconds=4, sounds=[BELL]),
        shot("The hero looks up", characters=["hero"], location="town", line="I'm home.", speaker="hero",
             line_kind="dialogue", seconds=4),
        shot("A crow", location="town", seconds=4),
    ]
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(shots))
    pipeline.new_scene(project_id)
    produce(pipeline, project_id, 1)
    kit.calls.clear()


@pytest.fixture
def made(pipeline, project_id, kit):
    make_scene(pipeline, project_id, kit)


@pytest.fixture
def switched(pipeline, project_id, made):
    """That scene, its videos made by kit-video, with a model that takes the same requests chosen for them since."""
    switch(pipeline, project_id, "video", ModelType.VIDEO)


def switch(pipeline, project_id, step, model_type) -> str:
    """Choose another model for a step, one that gets the same requests; returns what it's called."""
    other = another(pipeline, model_type)
    pipeline.set_model(project_id, step, other.platform, other.id)
    return str(other)


def status_of(pipeline, project_id, step, in_shot=None, effect=None):
    return next(each for each in pipeline.status(project_id, 1)
                if (each.step, each.target) == (step, Target(scene=1, shot=in_shot, effect=effect)))


def other_models(pipeline, project_id) -> dict[tuple[str, str | None], OtherModel]:
    """What the scene's status says another model made."""
    return {(each.step, each.target.effect or each.target.shot): each.other_model
            for each in pipeline.status(project_id, 1) if each.other_model is not None}


def remake(*outputs, model=NEW) -> Remake:
    """What the person ticked, each as (shot, take in use) or (shot, effect, take in use), and the model they saw."""
    return Remake(model=model, outputs=[
        RemadeOutput(shot=each[0], effect=each[1] if len(each) == 3 else None, take=each[-1]) for each in outputs
    ])


def takes(pipeline, project_id, step="video", shots=SHOTS, effect=None) -> list[list[tuple[str, str | None]]]:
    """Every take of each shot's output, by where it came from and the model that made it."""
    return [[(take.source, take.model) for take in pipeline.slot(project_id, 1, step, shot=each, effect=effect).takes]
            for each in shots]


def in_use(pipeline, project_id, step="video", shots=SHOTS) -> list[int | None]:
    return [pipeline.slot(project_id, 1, step, shot=each).selected for each in shots]


def paid(kit) -> int:
    return len(kit.calls)


# Nothing is made that wasn't ticked, or with another model than the one shown


def test_only_what_it_names_is_made_again_with_the_model_it_names(pipeline, queue, unwaiting_worker, project_id, kit,
                                                                  switched):
    queue.enqueue_run(project_id, 1, "redo", step="video", remake=remake(("shot_01", 1), ("shot_03", 1)))

    job = unwaiting_worker.run_job()

    assert (job.status, job.error) == ("succeeded", None)
    assert [each["shot"] for each in job.progress] == ["shot_01", "shot_03"]
    assert paid(kit) == len(kit.calls_of(ModelType.VIDEO)) == 2
    old, new = ("generated", OLD), ("generated", NEW)
    assert takes(pipeline, project_id) == [[old, new], [old], [old, new]]
    assert in_use(pipeline, project_id) == [2, 1, 2]


def test_a_second_one_for_the_same_takes_makes_nothing(pipeline, queue, unwaiting_worker, project_id, kit, switched):
    """Two tabs that both ask, or a button pressed twice."""
    for _ in range(2):
        queue.enqueue_run(project_id, 1, "redo", step="video", remake=remake(("shot_01", 1), ("shot_02", 1)))
    unwaiting_worker.run_job()

    second = unwaiting_worker.run_job()

    assert (second.status, second.error, second.progress) == ("succeeded", None, [])
    assert (paid(kit), in_use(pipeline, project_id)) == (2, [2, 2, 1])


def test_a_model_chosen_before_it_starts_is_never_asked(pipeline, queue, unwaiting_worker, project_id, kit, switched):
    queue.enqueue_run(project_id, 1, "redo", step="video", remake=remake(("shot_01", 1), ("shot_02", 1)))
    pipeline.set_model(project_id, "video", "kit", "kit-video")

    job = unwaiting_worker.run_job()

    assert (job.status, job.error) == (
        "failed", f"Video is made with {OLD} now, so nothing more was made again with {NEW}")
    assert (paid(kit), in_use(pipeline, project_id)) == (0, [1, 1, 1])
    # Nothing was wrong with the outputs, which stay as they were.
    assert set(states(pipeline, project_id, 1, "video").values()) == {"done"}


def test_a_model_chosen_after_its_first_output_is_never_asked(pipeline, queue, unwaiting_worker, project_id, kit,
                                                             switched):
    def back(request: VideoInput) -> bytes:
        """Someone who doesn't like the first one chooses the old model again while it's made."""
        pipeline.set_model(project_id, "video", "kit", "kit-video")
        return kit_video(request)

    kit.handlers[ModelType.VIDEO] = back
    queue.enqueue_run(project_id, 1, "redo", step="video", remake=remake(*((each, 1) for each in SHOTS)))

    job = unwaiting_worker.run_job()

    assert (job.status, len(job.progress)) == ("failed", 1)
    assert "nothing more was made again" in (job.error or "")
    assert (paid(kit), in_use(pipeline, project_id)) == (1, [2, 1, 1])


def test_a_model_chosen_between_the_look_and_the_run_is_never_asked(pipeline, queue, clock, project_id, kit, switched):
    worker = GapWorker(pipeline, queue, clock, lambda: pipeline.set_model(project_id, "video", "kit", "kit-video"))
    queue.enqueue_run(project_id, 1, "redo", step="video", remake=remake(("shot_01", 1)))

    job = worker.run_job()

    assert job.status == "failed" and f"with {OLD} now" in (job.error or "")
    assert (paid(kit), in_use(pipeline, project_id)) == (0, [1, 1, 1])


# Nothing the person put in use, or did without, is replaced


def upload(pipeline, project_id, in_shot):
    pipeline.upload(project_id, 1, "video", kit_video(VideoInput(prompt="Mine", aspect_ratio="16:9",
                                                                 duration_seconds=4)),
                    shot=in_shot, duration_seconds=4)


def change(pipeline, project_id, in_shot):
    pipeline.change_take(project_id, 1, Action("video", Target.for_shot(1, in_shot)), take=1, change="More birds")


def another_take(pipeline, project_id, in_shot):
    pipeline.redo(project_id, 1, "video", in_shot)


@pytest.mark.parametrize("meanwhile", [upload, change, another_take])
@pytest.mark.parametrize("when", ["queued", "starting"])
def test_an_output_with_another_take_in_use_by_then_is_left(pipeline, queue, clock, project_id, kit, switched,
                                                            meanwhile, when):
    def act():
        meanwhile(pipeline, project_id, "shot_01")
        kit.calls.clear()

    worker = GapWorker(pipeline, queue, clock, *([act] if when == "starting" else []))
    queue.enqueue_run(project_id, 1, "redo", step="video", remake=remake(("shot_01", 1), ("shot_02", 1)))
    if when == "queued":
        act()

    job = worker.run_job()

    assert (job.status, job.error) == ("succeeded", None)
    # The other one is still made.
    assert (paid(kit), in_use(pipeline, project_id)) == (1, [2, 2, 1])


@pytest.mark.parametrize("touch", [upload, change])
def test_a_take_the_person_had_a_hand_in_is_left_even_when_named(pipeline, queue, unwaiting_worker, project_id, kit,
                                                                made, touch):
    """The page never offers one, but the API can be asked."""
    touch(pipeline, project_id, "shot_01")
    switch(pipeline, project_id, "video", ModelType.VIDEO)
    kit.calls.clear()
    queue.enqueue_run(project_id, 1, "redo", step="video", remake=remake(("shot_01", 2), ("shot_02", 1)))

    job = unwaiting_worker.run_job()

    assert (job.status, job.error) == ("succeeded", None)
    assert (paid(kit), in_use(pipeline, project_id)) == (1, [2, 2, 1])


@pytest.mark.parametrize("when", ["queued", "starting"])
def test_an_effect_taken_out_of_the_scene_by_then_is_left(pipeline, queue, clock, project_id, kit, made, when):
    now = switch(pipeline, project_id, "sound_effect", ModelType.SOUND)

    def act():
        remove_effect(pipeline, project_id)

    worker = GapWorker(pipeline, queue, clock, *([act] if when == "starting" else []))
    queue.enqueue_run(project_id, 1, "redo", step="sound_effect", remake=remake(("shot_01", "sfx_01", 1), model=now))
    if when == "queued":
        act()

    assert worker.run_job().status == "succeeded"

    assert paid(kit) == 0
    assert len(takes(pipeline, project_id, "sound_effect", ["shot_01"], "sfx_01")[0]) == 1


@pytest.mark.parametrize("when", ["queued", "starting"])
def test_what_comes_to_need_no_model_is_left(pipeline, queue, clock, project_id, kit, made, when):
    """An effect that's one of the project's tracks by then would be copied in over the take it was to replace."""
    now = switch(pipeline, project_id, "sound_effect", ModelType.SOUND)
    pipeline.add_track(project_id, "Bell", wav(), kind="effect")

    def act():
        edit(pipeline, project_id, lambda script: script["shots"][0]["sounds"][0].update(track="bell"))

    worker = GapWorker(pipeline, queue, clock, *([act] if when == "starting" else []))
    queue.enqueue_run(project_id, 1, "redo", step="sound_effect", remake=remake(("shot_01", "sfx_01", 1), model=now))
    if when == "queued":
        act()

    assert worker.run_job().status == "succeeded"

    assert takes(pipeline, project_id, "sound_effect", ["shot_01"], "sfx_01") == [[("generated", "kit/kit-sound")]]


def test_a_shot_gone_from_the_script_is_left_out(pipeline, queue, unwaiting_worker, project_id, kit, switched):
    queue.enqueue_run(project_id, 1, "redo", step="video", remake=remake(("shot_03", 1), ("shot_02", 1)))
    edit(pipeline, project_id, lambda script: script["shots"].pop())

    job = unwaiting_worker.run_job()

    assert (job.status, job.error, paid(kit)) == ("succeeded", None, 1)
    assert in_use(pipeline, project_id, shots=SHOTS[:2]) == [1, 2]


def test_a_failure_stops_it_and_leaves_what_it_hadnt_started(pipeline, queue, unwaiting_worker, project_id, kit,
                                                             switched):
    def broken(request):
        raise RuntimeError("no credit left")

    kit.handlers[ModelType.VIDEO] = broken
    queue.enqueue_run(project_id, 1, "redo", step="video", remake=remake(*((each, 1) for each in SHOTS)))

    assert unwaiting_worker.run_job().status == "failed"

    assert paid(kit) == 1
    assert list(states(pipeline, project_id, 1, "video").values()) == ["failed", "done", "done"]


def test_a_keyframe_is_made_again_after_the_one_its_drawn_with(pipeline, queue, unwaiting_worker, project_id, kit):
    shots = [shot("The square", location="town"), shot("The hero stops", location="town", match_shot=1)]
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(shots))
    pipeline.new_scene(project_id)
    produce(pipeline, project_id, 1)
    now = switch(pipeline, project_id, "keyframe", ModelType.IMAGE)
    kit.calls.clear()
    # Named the other way round.
    queue.enqueue_run(project_id, 1, "redo", step="keyframe", remake=remake(("shot_02", 1), ("shot_01", 1), model=now))

    job = unwaiting_worker.run_job()

    assert [each["shot"] for each in job.progress] == ["shot_01", "shot_02"]
    assert (job.status, paid(kit)) == ("succeeded", 2)
    drawn = pipeline.slot(project_id, 1, "keyframe", shot="shot_02").selected_take()
    assert [each.take for each in drawn.inputs if each.output == "keyframe/shot_01"] == [2]
    assert set(states(pipeline, project_id, 1, "keyframe").values()) == {"done"}


# What loses its place in the script after the job was taken


def taken_out(pipeline, project_id, how) -> None:
    changes = {
        "end frame": lambda script: script["shots"][1].update(last_frame=""),
        "shot": lambda script: script["shots"].pop(),
        "effect": lambda script: script["shots"][1]["sounds"].pop(),
    }
    edit(pipeline, project_id, changes[how])


@pytest.mark.parametrize(("how", "step", "model_type"), [
    ("end frame", "end_frame", ModelType.IMAGE), ("shot", "keyframe", ModelType.IMAGE),
    ("effect", "sound_effect", ModelType.SOUND),
])
@pytest.mark.parametrize("when", ["queued", "running", "starting"])
def test_what_loses_its_place_in_the_script_is_left(pipeline, queue, clock, project_id, kit, how, step, model_type,
                                                    when):
    """Two shots, whose second is what the edit takes something out of, or takes out whole."""
    shots = [shot(f"Shot {number}", location="town", seconds=4, last_frame=f"Door {number} is shut", sounds=[BELL])
             for number in (1, 2)]
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(shots))
    pipeline.new_scene(project_id)
    produce(pipeline, project_id, 1)
    now = switch(pipeline, project_id, step, model_type)
    kit.calls.clear()

    def act():
        taken_out(pipeline, project_id, how)

    # The worker's list is made as it takes the job, and the second output is looked at again before it starts.
    gap = {"queued": [], "running": [act], "starting": [lambda: None, act]}[when]
    worker = GapWorker(pipeline, queue, clock, *gap)
    outputs = [("shot_01", "sfx_01", 1), ("shot_02", "sfx_02", 1)] if how == "effect" else [
        ("shot_01", 1), ("shot_02", 1)]
    queue.enqueue_run(project_id, 1, "redo", step=step, remake=remake(*outputs, model=now))
    if when == "queued":
        act()

    job = worker.run_job()

    assert (job.status, job.error, paid(kit)) == ("succeeded", None, 1)
    # What was left isn't told as made.
    assert [each["shot"] for each in job.progress] == ["shot_01"]


# What's queued behind one that ends partway


KEYFRAMES = "kit/kit-image-2"


def drain(worker, queue, project_id) -> None:
    """Run every queued job side by side, as a worker that goes on does."""
    while queue.for_project(project_id, ("queued", "running")):
        worker.schedule()
        worker.wait(None if worker._free_threads() < worker.threads else 0)


def refused(pipeline, queue, project_id, kit, job):
    def draw(request):
        if len(kit.calls_of(ModelType.IMAGE)) == 2:
            raise RuntimeError("refused for its content")
        return kit_png(f"new {len(kit.calls)}")

    kit.handlers[ModelType.IMAGE] = draw


def drawn_first(kit, act) -> None:
    """Have the first keyframe drawn, and then act done."""
    def draw(request):
        if len(kit.calls_of(ModelType.IMAGE)) == 1:
            act()
        return kit_png(f"new {len(kit.calls)}")

    kit.handlers[ModelType.IMAGE] = draw


def another_model(pipeline, queue, project_id, kit, job):
    drawn_first(kit, lambda: pipeline.set_model(project_id, "keyframe", "kit", "kit-image"))


def stopped(pipeline, queue, project_id, kit, job):
    drawn_first(kit, lambda: queue.request_cancel(job.id))


def stopped_before_it_started(pipeline, queue, project_id, kit, job):
    queue.request_cancel(job.id)


@pytest.fixture
def both_switched(live_pipeline, live_project, kit):
    """The scene with other models chosen since for its keyframes and its videos."""
    make_scene(live_pipeline, live_project, kit)
    switch(live_pipeline, live_project, "keyframe", ModelType.IMAGE)
    switch(live_pipeline, live_project, "video", ModelType.VIDEO)


ALL = [(each, 1) for each in SHOTS]


def keyframes_of_new_videos(pipeline, project_id) -> dict[str, int]:
    """Of each video made again, which take of its keyframe it was made from."""
    videos = {each: pipeline.slot(project_id, 1, "video", shot=each).selected_take() for each in SHOTS}
    return {each: next(given.take for given in take.inputs if given.output == f"keyframe/{each}")
            for each, take in videos.items() if take.number > 1}


def test_videos_wait_for_the_keyframes_made_again_before_them(live_pipeline, live_queue, live_project, kit, clock,
                                                              both_switched):
    live_queue.enqueue_run(live_project, 1, "redo", step="keyframe", remake=remake(*ALL, model=KEYFRAMES))
    live_queue.enqueue_run(live_project, 1, "redo", step="video", remake=remake(*ALL))

    drain(GapWorker(live_pipeline, live_queue, clock), live_queue, live_project)

    assert keyframes_of_new_videos(live_pipeline, live_project) == dict.fromkeys(SHOTS, 2)


@pytest.mark.parametrize("ends", [refused, another_model, stopped, stopped_before_it_started])
def test_videos_arent_made_from_keyframes_that_were_to_be_made_again(live_pipeline, live_queue, live_project, kit,
                                                                     clock, both_switched, ends):
    first = live_queue.enqueue_run(live_project, 1, "redo", step="keyframe", remake=remake(*ALL, model=KEYFRAMES))
    videos = live_queue.enqueue_run(live_project, 1, "redo", step="video", remake=remake(*ALL))
    ends(live_pipeline, live_queue, live_project, kit, first)

    drain(GapWorker(live_pipeline, live_queue, clock), live_queue, live_project)

    assert set(keyframes_of_new_videos(live_pipeline, live_project).values()) <= {2}
    finished = live_queue.get(videos.id)
    left = {"refused": 3, "stopped_before_it_started": 1}.get(ends.__name__, 2)
    of = f"of scene 1, Shot {left}"
    assert (finished.status, finished.error) == ("failed", (
        f"The job that was to make the keyframe {of} again ended without it, so the video {of} wasn't made from the "
        "take there is. Run it again to use that take."
    ))
    assert finished.failure["reason"] == (
        f"The job that was to make the keyframe {of} again ended without it, so this wasn't made from the take there "
        "is. Run this again to use that take."
    )


def test_a_video_goes_on_from_another_keyframe_put_in_use_since(live_pipeline, live_queue, live_project, kit, clock,
                                                                both_switched):
    first = live_queue.enqueue_run(live_project, 1, "redo", step="keyframe",
                                   remake=remake(("shot_02", 1), ("shot_03", 1), model=KEYFRAMES))
    live_queue.enqueue_run(live_project, 1, "redo", step="video", remake=remake(("shot_01", 1), ("shot_03", 1)))
    live_queue.request_cancel(first.id)
    live_pipeline.upload(live_project, 1, "keyframe", kit_png("mine"), shot="shot_03")

    drain(GapWorker(live_pipeline, live_queue, clock), live_queue, live_project)

    # Shot 1's was never to be made again.
    assert keyframes_of_new_videos(live_pipeline, live_project) == {"shot_01": 1, "shot_03": 2}


def test_videos_asked_for_once_the_keyframes_were_stopped_use_those_there_are(
    live_pipeline, live_queue, live_project, kit, clock, both_switched
):
    first = live_queue.enqueue_run(live_project, 1, "redo", step="keyframe", remake=remake(*ALL, model=KEYFRAMES))
    live_queue.request_cancel(first.id)
    videos = live_queue.enqueue_run(live_project, 1, "redo", step="video", remake=remake(*ALL))

    drain(GapWorker(live_pipeline, live_queue, clock), live_queue, live_project)

    assert live_queue.get(videos.id).status == "succeeded"
    assert keyframes_of_new_videos(live_pipeline, live_project) == dict.fromkeys(SHOTS, 1)


@pytest.mark.parametrize("asks", ["videos", "lip sync", "the scene put together"])
def test_what_is_asked_for_after_the_stop_uses_the_takes_there_are(live_pipeline, live_queue, live_project, kit, clock,
                                                                   both_switched, asks):
    """Asked for while the stopped job finishes what it was making, which it's then given time for."""
    keyframes = asks == "videos"
    step, model_type, model = ("keyframe", ModelType.IMAGE, KEYFRAMES) if keyframes else ("video", ModelType.VIDEO, NEW)
    first = live_queue.enqueue_run(live_project, 1, "redo", step=step, remake=remake(*ALL, model=model))
    after = []

    def stop_and_ask(request):
        if not after:
            assert live_queue.request_cancel(first.id).status == "running"
            asked = {
                "videos": {"step": "video", "remake": remake(*ALL[1:])},
                "lip sync": {"step": "lipsync", "shot": "shot_02"},
                "the scene put together": {"step": "assembly"},
            }[asks]
            after.append(live_queue.enqueue_run(live_project, 1, "redo", **asked))
        return kit_png(f"new {len(kit.calls)}") if keyframes else kit_video(request)

    kit.handlers[model_type] = stop_and_ask

    drain(GapWorker(live_pipeline, live_queue, clock), live_queue, live_project)

    assert live_queue.get(first.id).status == "cancelled"
    finished = live_queue.get(after[0].id)
    assert (finished.status, finished.error) == ("succeeded", None)


def test_when_a_job_was_stopped_is_what_counts_and_else_when_it_ended(live_queue, live_sessions, live_project,
                                                                      both_switched):
    first = live_queue.enqueue_run(live_project, 1, "redo", step="keyframe", remake=remake(*ALL, model=KEYFRAMES))
    live_queue.claim("a-worker")
    before = live_queue.enqueue_run(live_project, 1, "redo", step="video", remake=remake(*ALL))
    stopped = live_queue.request_cancel(first.id)
    after = live_queue.enqueue_run(live_project, 1, "redo", step="video", remake=remake(*ALL))
    # Asked again, it was stopped the first time all the same.
    assert live_queue.request_cancel(first.id).stop_asked_at == stopped.stop_asked_at
    live_queue.finish(first.id, "cancelled")
    unmade = [Action("keyframe", Target.for_shot(1, each)) for each in SHOTS]
    assert (live_queue.unmade(before), live_queue.unmade(after)) == (unmade, [])

    # What it was making can fail after the stop, which is still when the rest was given up.
    with live_sessions.begin() as session:
        session.execute(update(JobRow).where(JobRow.id == first.id).values(status="failed"))
    assert live_queue.unmade(after) == []

    # A job stopped before that was kept has only when it ended.
    with live_sessions.begin() as session:
        params = JobRow.params.op("-")("stop_asked_at")
        session.execute(update(JobRow).where(JobRow.id == first.id).values(status="cancelled", params=params))
    assert live_queue.unmade(after) == unmade


def test_a_deleted_scenes_jobs_keep_when_they_were_stopped(live_pipeline, live_queue, live_project, both_switched):
    job = live_queue.enqueue_run(live_project, 1, "redo", step="keyframe", remake=remake(*ALL, model=KEYFRAMES))
    live_queue.claim("a-worker")

    live_pipeline.delete_scene(live_project, 1)
    live_pipeline.restore_scene(live_project, 1)

    stopped = live_queue.get(job.id)
    assert stopped.cancel_requested and stopped.stop_asked_at > job.created_at
    # Its outputs to make again are kept beside it.
    assert stopped.remake == job.remake


def test_a_keyframe_put_back_to_the_take_to_be_replaced_is_still_to_be_made_again(
    live_pipeline, live_queue, live_project, kit, clock, both_switched
):
    """The person looks at another take of a keyframe that's waiting its turn, and goes back to the first."""
    live_pipeline.upload(live_project, 1, "keyframe", kit_png("mine"), shot="shot_03")
    live_pipeline.select_take(live_project, 1, "keyframe", 1, shot="shot_03")

    def look(request):
        turn = len(kit.calls_of(ModelType.IMAGE))
        if turn <= 2:
            live_pipeline.select_take(live_project, 1, "keyframe", {1: 2, 2: 1}[turn], shot="shot_03")
        return kit_png(f"new {turn}")

    kit.handlers[ModelType.IMAGE] = look
    keyframes = live_queue.enqueue_run(live_project, 1, "redo", step="keyframe", remake=remake(*ALL, model=KEYFRAMES))
    videos = live_queue.enqueue_run(live_project, 1, "redo", step="video", remake=remake(*ALL))

    drain(GapWorker(live_pipeline, live_queue, clock), live_queue, live_project)

    left = live_queue.get(keyframes.id)
    assert (left.status, len(left.progress)) == ("succeeded", 2)
    assert set(keyframes_of_new_videos(live_pipeline, live_project).values()) <= {2}
    assert "make the keyframe of scene 1, Shot 3 again" in (live_queue.get(videos.id).error or "")


def test_a_keyframe_made_again_and_then_set_back_isnt_one_the_job_ended_without(
    live_queue, live_sessions, live_project, both_switched
):
    keyframes = live_queue.enqueue_run(live_project, 1, "redo", step="keyframe", remake=remake(*ALL, model=KEYFRAMES))
    videos = live_queue.enqueue_run(live_project, 1, "redo", step="video", remake=remake(*ALL))
    # Shot 1's was made, and the person has gone back to the take before it.
    with live_sessions.begin() as session:
        made = [{"step": "keyframe", "scene": 1, "shot": "shot_01"}]
        session.execute(update(JobRow).where(JobRow.id == keyframes.id).values(progress=made))
    live_queue.finish(keyframes.id, "failed", "It failed")

    assert live_queue.unmade(videos) == [Action("keyframe", Target.for_shot(1, each)) for each in SHOTS[1:]]


def test_nothing_waits_for_an_output_a_job_will_leave(pipeline, queue, unwaiting_worker, project_id, kit, switched):
    """A video uploaded while a job is to make it again isn't replaced, so its lip sync needn't wait for that job."""
    queue.enqueue_run(project_id, 1, "redo", step="video", remake=remake(("shot_01", 1), ("shot_02", 1)))
    # On another worker, busy with the first shot's.
    queue.claim("another-worker")
    # Longer than the one there was, so the lip sync is out of date.
    longer = kit_video(VideoInput(prompt="Mine", aspect_ratio="16:9", duration_seconds=8))
    pipeline.upload(project_id, 1, "video", longer, shot="shot_02", duration_seconds=8)
    queue.enqueue_run(project_id, 1, "run", step="lipsync", shot="shot_02")

    assert unwaiting_worker.run_job().status == "succeeded"
    assert len(kit.calls_of(ModelType.LIPSYNC)) == 1


# What the status says


def test_the_status_says_what_another_model_made_and_what_is_made_from_it(pipeline, project_id, switched):
    assert other_models(pipeline, project_id) == {("video", each): BY_ANOTHER for each in SHOTS}
    assert set(states(pipeline, project_id, 1, "video").values()) == {"done"}

    made_from = {(each.step, each.target.shot): each.made_from for each in pipeline.status(project_id, 1)}
    assert made_from["video", "shot_02"] == [
        "script", "voice/shot_02", "keyframe/shot_02", "reference_image/character/hero",
        "reference_image/location/town",
    ]
    assert made_from["reference_image", None] == []
    assert "video/shot_02" in made_from["lipsync", "shot_02"]


def test_what_goes_out_of_date_can_be_followed_from_what_each_is_made_from(pipeline, project_id, switched):
    """What's made from an output, by the status, directly or through others, is what its dependents are."""
    statuses = {status.target.slot_key(status.step): status for status in pipeline.status(project_id, 1)}

    def behind(key: str) -> set[str]:
        direct = {each for each in statuses[key].made_from if each in statuses}
        return direct.union(*map(behind, direct))

    for asked in ("video/shot_02", "keyframe/shot_02", "voice/shot_01"):
        step, in_shot = asked.split("/")
        said = {key for key, status in statuses.items() if status.selected is not None and asked in behind(key)}
        assert said == {each.target.slot_key(each.step)
                        for each in pipeline.dependents(project_id, 1, step, shot=in_shot)}


def test_a_take_of_the_new_model_isnt_another_models(pipeline, project_id, switched):
    pipeline.redo(project_id, 1, "video", "shot_01")
    assert set(other_models(pipeline, project_id)) == {("video", "shot_02"), ("video", "shot_03")}

    # With the old model chosen again, it's the take that is.
    pipeline.set_model(project_id, "video", "kit", "kit-video")
    assert other_models(pipeline, project_id) == {("video", "shot_01"): OtherModel(made_by=NEW, now=OLD)}


def test_a_take_kept_as_it_is_is_still_another_models(pipeline, project_id, switched):
    edit(pipeline, project_id, lambda script: script["shots"][2].update(visual="Two crows"))
    pipeline.accept(project_id, 1, "keyframe", shot="shot_03")
    assert status_of(pipeline, project_id, "video", "shot_03").other_model is None

    pipeline.accept(project_id, 1, "video", shot="shot_03")

    assert status_of(pipeline, project_id, "video", "shot_03").other_model == BY_ANOTHER


def test_a_reference_images_own_status_says_another_model_made_it(pipeline, project_id, made):
    switch(pipeline, project_id, "reference_image", ModelType.IMAGE)
    image = OtherModel(made_by="kit/kit-image", now="kit/kit-image-2")

    assert pipeline.asset_status(project_id, "character", "hero").other_model == image
    assert {each.other_model for each in pipeline.status(project_id, 1) if each.target.is_asset} == {image}


def test_a_model_that_gets_another_request_leaves_nothing_to_offer(pipeline, project_id, made):
    pipeline.set_model(project_id, "video", "kit", "kit-video-basic")

    assert set(states(pipeline, project_id, 1, "video").values()) == {"stale"}
    assert other_models(pipeline, project_id) == {}


def remove_effect(pipeline, project_id):
    pipeline.edit_scene(project_id, 1, Editing(shots={
        "shot_01": {1: ShotEdit(effects={"sfx_01": EffectEdit(removed=True)})}}))


def forget_model(pipeline, project_id):
    """As the scene's takes would be if they were made before models were recorded."""
    with pipeline.store.sessions.begin() as session:
        session.execute(update(TakeRow).values(model=None))


@pytest.mark.parametrize(("step", "model_type", "effect", "touch"), [
    ("video", ModelType.VIDEO, None, lambda pipeline, project: upload(pipeline, project, "shot_01")),
    ("video", ModelType.VIDEO, None, lambda pipeline, project: change(pipeline, project, "shot_01")),
    ("video", ModelType.VIDEO, None, forget_model),
    ("sound_effect", ModelType.SOUND, "sfx_01", remove_effect),
    ("sound_effect", ModelType.SOUND, "sfx_01", lambda pipeline, project: pipeline.upload(
        project, 1, "sound_effect", kit_mp3("mine", 1), shot="shot_01", effect="sfx_01")),
], ids=["uploaded", "changed", "no model recorded", "removed effect", "uploaded effect"])
def test_what_another_model_didnt_make_alone_isnt_said(pipeline, project_id, made, step, model_type, effect, touch):
    # With the old model, as a change of a take records the model that made it.
    touch(pipeline, project_id)

    switch(pipeline, project_id, step, model_type)

    status = status_of(pipeline, project_id, step, "shot_01", effect)
    assert (status.state, status.other_model) == ("done", None)


def test_a_cropped_keyframe_isnt_said(pipeline, project_id, kit, made):
    kit.handlers[ModelType.IMAGE] = lambda request: kit_png("drawn")
    pipeline.redo(project_id, 1, "keyframe", "shot_01")
    switch(pipeline, project_id, "keyframe", ModelType.IMAGE)
    pipeline.crop_take(project_id, 1, "keyframe", 2, Crop(x=0.5, y=0.5, width=0.5), shot="shot_01")

    status = status_of(pipeline, project_id, "keyframe", "shot_01")

    assert (status.state, status.selected, status.other_model) == ("done", 3, None)


def test_a_track_copied_in_isnt_said(pipeline, project_id, made):
    switch(pipeline, project_id, "sound_effect", ModelType.SOUND)
    pipeline.add_track(project_id, "Bell", wav(), kind="effect")
    edit(pipeline, project_id, lambda script: script["shots"][0]["sounds"][0].update(track="bell"))
    pipeline.run(project_id, 1, "sound_effect")

    status = status_of(pipeline, project_id, "sound_effect", "shot_01", "sfx_01")

    assert (status.state, status.other_model) == ("done", None)


def test_lip_sync_turned_off_isnt_said(pipeline, project_id, made):
    switch(pipeline, project_id, "lipsync", ModelType.LIPSYNC)
    assert set(other_models(pipeline, project_id)) == {("lipsync", "shot_02")}

    pipeline.set_settings(project_id, 1, "lipsync", {"needed": False}, shot="shot_02")

    assert other_models(pipeline, project_id) == {}


# Queuing one


def test_a_job_covers_only_the_outputs_it_names(queue, project_id, pipeline, switched):
    job = queue.enqueue_run(project_id, 1, "redo", step="video", remake=remake(("shot_02", 1)))

    assert queue.get(job.id).remake == remake(("shot_02", 1))
    covered = [each for each in SHOTS if job.covers(Action("video", Target.for_shot(1, each)), needs_work=False)]
    assert covered == ["shot_02"]
    assert not job.covers(Action("lipsync", Target.for_shot(1, "shot_02")), needs_work=False)


ONE = remake(("shot_01", 1))
ONE_EFFECT = remake(("shot_01", "sfx_01", 1))


@pytest.mark.parametrize(("kind", "args", "message"), [
    ("run", {"step": "video", "remake": ONE}, "Only a redo"),
    ("run_all", {"remake": ONE}, "Only a redo"),
    ("redo", {"step": "video", "shot": "shot_01", "remake": ONE}, "names its outputs itself"),
    ("redo", {"remake": ONE}, "A step is needed"),
    ("redo", {"step": "music", "remake": ONE}, "music isn't per shot"),
    ("redo", {"step": "sound_effect", "remake": ONE}, "sound_effect is per sound effect"),
    ("redo", {"step": "video", "remake": ONE_EFFECT}, "video isn't per sound effect"),
])
def test_queuing_checks_the_outputs_it_names(queue, pipeline, project_id, kind, args, message):
    pipeline.new_scene(project_id)

    with pytest.raises(ValueError, match=message):
        queue.enqueue_run(project_id, 1, kind, **args)

    assert queue.for_project(project_id) == []


def test_asking_the_api_for_one(client, worker, project_id, kit, switched):
    video = next(each for each in client.get(SCENE_1 + "/status").json() if each["step"] == "video")
    assert video["other_model"] == {"made_by": OLD, "now": NEW}
    asked = {"model": NEW, "outputs": [{"shot": "shot_01", "take": video["selected"]}]}

    queued = client.post(SCENE_1 + "/jobs", json={"action": "redo", "step": "video", "remake": asked})

    assert queued.status_code == 202
    kept = {"model": NEW, "outputs": [{"shot": "shot_01", "effect": None, "take": 1}]}
    assert queued.json()["remake"] == kept
    worker.run_once()
    job = client.get(f"/jobs/{queued.json()['id']}").json()
    assert (job["status"], job["remake"], paid(kit)) == ("succeeded", kept, 1)


def test_the_api_refuses_one_while_a_run_of_the_scene_goes_on(client, queue, pipeline, project_id, switched):
    """It would go on to make, and pay for, what the new takes put out of date."""
    asked = {"action": "redo", "step": "video", "remake": {"model": NEW, "outputs": [{"shot": "shot_01", "take": 1}]}}
    pipeline.new_scene(project_id)
    queue.enqueue_run(project_id, 2, "run_all")
    assert client.post(SCENE_1 + "/jobs", json=asked).status_code == 202
    run = queue.enqueue_run(project_id, 1, "run_all")

    refusal = client.post(SCENE_1 + "/jobs", json=asked)

    said = "Wait until the run of the {} is done: it would make, and pay for, what the new takes put out of date"
    assert (refusal.status_code, refusal.json()["detail"]) == (409, said.format("scene"))
    # What a job makes without naming outputs is as it was.
    one = {"action": "redo", "step": "video", "shot": "shot_01"}
    assert client.post(SCENE_1 + "/jobs", json=one).status_code == 202
    pipeline.set_workflow(project_id, "commercial")
    assert client.post(SCENE_1 + "/jobs", json=asked).json()["detail"] == said.format("spot")

    # Asked to stop, it makes nothing more.
    while queue.get(run.id).status == "queued":
        queue.claim("another-worker")
    assert client.post(SCENE_1 + "/jobs", json=asked).status_code == 409
    queue.request_cancel(run.id)
    assert (queue.get(run.id).status, client.post(SCENE_1 + "/jobs", json=asked).status_code) == ("running", 202)


@pytest.mark.parametrize("asked", [
    {"model": NEW, "outputs": []},
    {"model": NEW, "outputs": [{"shot": "Shot 1", "take": 1}]},
    {"model": NEW, "outputs": [{"shot": "shot_01"}]},
    {"outputs": [{"shot": "shot_01", "take": 1}]},
], ids=["no outputs", "no ID", "no take", "no model"])
def test_the_api_refuses_one_that_doesnt_say_all_of_it(client, project_id, asked):
    client.post("/projects/test-movie/scenes", json={})

    answer = client.post(SCENE_1 + "/jobs", json={"action": "redo", "step": "video", "remake": asked})

    assert answer.status_code == 422
    assert client.get("/projects/test-movie/jobs").json() == []
