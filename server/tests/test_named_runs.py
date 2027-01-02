"""A run of a step that names the outputs it's for, as a step's ▶ asks for one: it makes those of them that still need
work, with the model the person was shown, and nothing else."""

import json

import pytest
from conftest import kit_video, produce, script_dict, shot, states, wav
from test_model_use import GapWorker, edit
from test_remakes import (
    BELL,
    KEYFRAMES,
    OLD,
    SCENE_1,
    SHOTS,
    drain,
    in_use,
    make_scene,
    paid,
    remake,
    status_of,
    switch,
    taken_out,
    upload,
)

from server.clients.payloads import VideoInput
from server.constants.ai_platforms import ModelType
from server.production.models import OneOutput, Only
from server.production.pipeline import StepFailedError
from server.production.target import Action, Target

# Gets another request for the same clip, so every video goes out of date with it.
BASIC = "kit/kit-video-basic"


@pytest.fixture
def made(pipeline, project_id, kit):
    """Scene 1, made whole (see make_scene)."""
    make_scene(pipeline, project_id, kit)


@pytest.fixture
def behind(pipeline, project_id, made):
    """That scene, with its three videos out of date."""
    pipeline.set_model(project_id, "video", "kit", "kit-video-basic")
    assert set(states(pipeline, project_id, 1, "video").values()) == {"stale"}


def only(*outputs, model: str | None = BASIC) -> Only:
    """What the question listed, each a shot, or (shot, effect), and the model it named."""
    named = [each if isinstance(each, tuple) else (each, None) for each in outputs]
    return Only(model=model, outputs=[OneOutput(shot=shot, effect=effect) for shot, effect in named])


def test_only_what_it_names_is_made(pipeline, queue, unwaiting_worker, project_id, kit, behind):
    queue.enqueue_run(project_id, 1, "run", step="video", only=only("shot_03", "shot_01"))

    job = unwaiting_worker.run_job()

    assert (job.status, job.error) == ("succeeded", None)
    assert [each["shot"] for each in job.progress] == ["shot_01", "shot_03"]
    assert (paid(kit), in_use(pipeline, project_id)) == (2, [2, 1, 2])
    assert list(states(pipeline, project_id, 1, "video").values()) == ["done", "stale", "done"]


def test_a_second_one_for_the_same_outputs_makes_nothing(pipeline, queue, unwaiting_worker, project_id, kit, behind):
    for _ in range(2):
        queue.enqueue_run(project_id, 1, "run", step="video", only=only("shot_01"))
    unwaiting_worker.run_job()

    second = unwaiting_worker.run_job()

    assert (second.status, second.progress, paid(kit)) == ("succeeded", [], 1)


@pytest.mark.parametrize("settle", [
    upload, lambda pipeline, project, in_shot: pipeline.accept(project, 1, "video", shot=in_shot),
], ids=["uploaded", "kept as it is"])
@pytest.mark.parametrize("when", ["queued", "running", "starting"])
def test_one_that_needs_no_work_by_its_turn_is_left(pipeline, queue, clock, project_id, kit, behind, settle, when):
    def act():
        settle(pipeline, project_id, "shot_02")

    # Before the job starts, as the first is made, or just as its own run starts.
    worker = GapWorker(pipeline, queue, clock, *{"queued": [], "running": [act], "starting": [lambda: None, act]}[when])
    queue.enqueue_run(project_id, 1, "run", step="video", only=only("shot_01", "shot_02"))
    if when == "queued":
        act()

    job = worker.run_job()

    assert (job.status, job.error, paid(kit)) == ("succeeded", None, 1)
    assert [each["shot"] for each in job.progress] == ["shot_01"]


def test_a_failure_stops_it(pipeline, queue, unwaiting_worker, project_id, kit, behind):
    def broken(request):
        raise RuntimeError("no credit left")

    kit.handlers[ModelType.VIDEO] = broken
    queue.enqueue_run(project_id, 1, "run", step="video", only=only(*SHOTS))

    assert unwaiting_worker.run_job().status == "failed"

    assert paid(kit) == 1
    assert list(states(pipeline, project_id, 1, "video").values()) == ["failed", "stale", "stale"]


# Nothing is made with a model the person wasn't shown


def back(pipeline, project_id):
    """Someone chooses another model that needs every video again too."""
    pipeline.set_model(project_id, "video", "kit", "kit-video")
    for each in SHOTS:
        edit_visual(pipeline, project_id, each)


def edit_visual(pipeline, project_id, in_shot):
    """Puts the shot's video out of date with any model, but not its keyframe, which pictures its own words."""
    def change(script):
        script["shots"][SHOTS.index(in_shot)].update(visual="Birds, more of them")

    edit(pipeline, project_id, change)
    pipeline.accept(project_id, 1, "keyframe", shot=in_shot)


@pytest.mark.parametrize(("when", "made_first"), [("queued", 0), ("between", 0), ("after the first", 1)])
def test_a_model_chosen_meanwhile_is_never_asked(pipeline, queue, clock, project_id, kit, behind, when, made_first):
    def act():
        back(pipeline, project_id)

    if when == "after the first":
        def video(request):
            act()
            return kit_video(request)

        kit.handlers[ModelType.VIDEO] = video
    worker = GapWorker(pipeline, queue, clock, *([act] if when == "between" else []))
    queue.enqueue_run(project_id, 1, "run", step="video", only=only(*SHOTS))
    if when == "queued":
        act()

    job = worker.run_job()

    assert (job.status, job.error) == ("failed", f"Video is made with {OLD} now, so nothing more was made with {BASIC}")
    assert (paid(kit), len(job.progress)) == (made_first, made_first)
    # Nothing was wrong with the outputs, which can be made once the model there is now is what's shown.
    assert "failed" not in states(pipeline, project_id, 1, "video").values()


@pytest.fixture
def copied(pipeline, project_id, made):
    """The scene with its bell one of the project's tracks since, which is copied in without a model."""
    pipeline.add_track(project_id, "Bell", wav(), kind="effect")
    edit(pipeline, project_id, lambda script: script["shots"][0]["sounds"][0].update(track="bell"))
    assert status_of(pipeline, project_id, "sound_effect", "shot_01", "sfx_01").state == "stale"


EFFECT = ("shot_01", "sfx_01")


@pytest.mark.parametrize("model", [None, "kit/kit-sound"])
def test_what_calls_no_model_is_made_whatever_was_shown(pipeline, queue, unwaiting_worker, project_id, kit, copied,
                                                        model):
    queue.enqueue_run(project_id, 1, "run", step="sound_effect", only=only(EFFECT, model=model))

    assert unwaiting_worker.run_job().status == "succeeded"

    assert status_of(pipeline, project_id, "sound_effect", "shot_01", "sfx_01").state == "done"
    assert paid(kit) == 0


@pytest.mark.parametrize("when", ["queued", "between"])
def test_what_was_to_call_no_model_never_asks_one(pipeline, queue, clock, project_id, kit, copied, when):
    """It was free, so nobody was asked."""
    def act():
        edit(pipeline, project_id,
             lambda script: script["shots"][0]["sounds"][0].update(track=None, description="A loud bell"))

    worker = GapWorker(pipeline, queue, clock, *([act] if when == "between" else []))
    queue.enqueue_run(project_id, 1, "run", step="sound_effect", only=only(EFFECT, model=None))
    if when == "queued":
        act()

    job = worker.run_job()

    assert (job.status, job.error, paid(kit)) == (
        "failed", "Sound effects is made with kit/kit-sound now, so nothing more was made", 0)


# What it leaves out, and what it can't make


@pytest.mark.parametrize(("how", "step", "model_type"), [
    ("end frame", "end_frame", ModelType.IMAGE), ("shot", "keyframe", ModelType.IMAGE),
    ("effect", "sound_effect", ModelType.SOUND),
])
@pytest.mark.parametrize("when", ["queued", "running", "starting"])
def test_what_loses_its_place_in_the_script_is_left(pipeline, queue, clock, project_id, kit, how, step, model_type,
                                                    when):
    shots = [shot(f"Shot {number}", location="town", seconds=4, last_frame=f"Door {number} is shut", sounds=[BELL])
             for number in (1, 2)]
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(shots))
    pipeline.new_scene(project_id)
    produce(pipeline, project_id, 1)
    for each, effect in (("shot_01", "sfx_01"), ("shot_02", "sfx_02")):
        slot = {"shot": each, "effect": effect if step == "sound_effect" else None}
        pipeline.store.save_slot(project_id, step, Target(scene=1, **slot), pipeline.slot(
            project_id, 1, step, **slot).model_copy(update={"error": "It was refused"}))
    kit.calls.clear()

    def act():
        taken_out(pipeline, project_id, how)

    gap = {"queued": [], "running": [act], "starting": [lambda: None, act]}[when]
    worker = GapWorker(pipeline, queue, clock, *gap)
    outputs = [EFFECT, ("shot_02", "sfx_02")] if how == "effect" else ["shot_01", "shot_02"]
    model = "kit/kit-sound" if step == "sound_effect" else "kit/kit-image"
    queue.enqueue_run(project_id, 1, "run", step=step, only=only(*outputs, model=model))
    if when == "queued":
        act()

    job = worker.run_job()

    assert (job.status, job.error, paid(kit)) == ("succeeded", None, 1)
    assert [each["shot"] for each in job.progress] == ["shot_01"]


def test_it_doesnt_fail_for_what_it_wasnt_asked_for(pipeline, queue, unwaiting_worker, project_id, kit, made):
    """One the step refuses to make, which the question said is left out."""
    def change(script):
        script["shots"][0]["sounds"][0].update(description="A loud bell")
        script["shots"][1]["sounds"] = [{"description": "A door", "start_seconds": 30.0, "duration_seconds": 1.0}]

    edit(pipeline, project_id, change)
    late = next(each for each in pipeline.status(project_id, 1)
                if each.step == "sound_effect" and each.target.shot == "shot_02")
    assert late.refusal is not None
    queue.enqueue_run(project_id, 1, "run", step="sound_effect", only=only(EFFECT, model="kit/kit-sound"))
    assert unwaiting_worker.run_job().status == "succeeded"

    # Asked for, it's still named, as in a run of the whole step.
    named = only((late.target.shot, late.target.effect), model="kit/kit-sound")
    queue.enqueue_run(project_id, 1, "run", step="sound_effect", only=named)
    assert "starts at 30" in (unwaiting_worker.run_job().error or "")


def test_a_scenes_own_output_is_named_by_nothing_but_its_step(pipeline, queue, unwaiting_worker, project_id, kit,
                                                              behind):
    for each in ("video", "lipsync", "subtitles"):
        pipeline.run(project_id, 1, each)
    assert states(pipeline, project_id, 1, "assembly") == {("assembly", None): "stale"}
    queue.enqueue_run(project_id, 1, "run", step="assembly", only=Only(model=None, outputs=[OneOutput()]))

    assert unwaiting_worker.run_job().status == "succeeded"

    assert states(pipeline, project_id, 1, "assembly") == {("assembly", None): "done"}


# What waits for it, and what's made after one that ends partway


def test_a_job_waits_only_for_what_it_names(pipeline, queue, unwaiting_worker, project_id, kit, behind):
    job = queue.enqueue_run(project_id, 1, "run", step="video", only=only("shot_01"))
    videos = [Action("video", Target.for_shot(1, each)) for each in SHOTS]
    assert [job.covers(each, needs_work=True) for each in videos] == [True, False, False]
    assert not job.covers(videos[0], needs_work=False)
    # On another worker, busy with the first shot's, while the second's is settled by hand.
    queue.claim("another-worker")
    longer = kit_video(VideoInput(prompt="Mine", aspect_ratio="16:9", duration_seconds=8))
    pipeline.upload(project_id, 1, "video", longer, shot="shot_02", duration_seconds=8)
    queue.enqueue_run(project_id, 1, "run", step="lipsync", shot="shot_02")

    assert unwaiting_worker.run_job().status == "succeeded"
    assert len(kit.calls_of(ModelType.LIPSYNC)) == 1


def refuse_it(pipeline, queue, project_id, kit, job):
    def refused(request):
        raise RuntimeError("refused for its content")

    kit.handlers[ModelType.VIDEO] = refused


def choose_another(pipeline, queue, project_id, kit, job):
    back(pipeline, project_id)


def stop_it(pipeline, queue, project_id, kit, job):
    queue.request_cancel(job.id)


@pytest.mark.parametrize("ends", [None, refuse_it, choose_another, stop_it])
def test_what_waits_for_one_that_ends_partway_isnt_made_from_the_take_before(
    live_pipeline, live_queue, live_project, kit, clock, ends
):
    """What it names needs work, so unlike a redo's (JobQueue.unmade), nothing is made from it while it isn't made."""
    make_scene(live_pipeline, live_project, kit)
    live_pipeline.set_model(live_project, "video", "kit", "kit-video-basic")
    videos = live_queue.enqueue_run(live_project, 1, "run", step="video", only=only("shot_02"))
    lips = live_queue.enqueue_run(live_project, 1, "redo", step="lipsync", shot="shot_02")
    if ends is not None:
        ends(live_pipeline, live_queue, live_project, kit, videos)

    drain(GapWorker(live_pipeline, live_queue, clock), live_queue, live_project)

    finished = live_queue.get(lips.id)
    made = ("succeeded", 1) if ends is None else ("failed", 0)
    assert (finished.status, len(kit.calls_of(ModelType.LIPSYNC))) == made


def test_it_isnt_made_from_what_a_redo_ended_without(live_pipeline, live_queue, live_project, kit, clock):
    """As any job queued behind one: see test_remakes."""
    make_scene(live_pipeline, live_project, kit)
    switch(live_pipeline, live_project, "keyframe", ModelType.IMAGE)
    live_pipeline.set_model(live_project, "video", "kit", "kit-video-basic")
    first = live_queue.enqueue_run(live_project, 1, "redo", step="keyframe",
                                   remake=remake(("shot_01", 1), model=KEYFRAMES))
    videos = live_queue.enqueue_run(live_project, 1, "run", step="video", only=only("shot_01"))
    live_queue.request_cancel(first.id)

    drain(GapWorker(live_pipeline, live_queue, clock), live_queue, live_project)

    assert "ended without it" in (live_queue.get(videos.id).error or "")
    assert paid(kit) == 0


# Queuing one


ONE = only("shot_01")
AT_TOWN = Only(model=BASIC, outputs=[OneOutput(location="town")])


@pytest.mark.parametrize(("kind", "args", "message"), [
    ("redo", {"step": "video", "only": ONE}, "Only a run of a step"),
    ("run_all", {"only": ONE}, "Only a run of a step"),
    ("run", {"step": "video", "shot": "shot_01", "only": ONE}, "names its outputs itself"),
    ("run", {"only": ONE}, "A step is needed"),
    ("run", {"step": "music", "only": ONE}, "music isn't per shot"),
    ("run", {"step": "sound_effect", "only": ONE}, "sound_effect is per sound effect"),
    ("run", {"step": "video", "only": only(None)}, "video is per shot"),
    ("run", {"step": "video", "only": only(EFFECT)}, "video isn't per sound effect"),
    ("run", {"step": "video", "only": AT_TOWN}, "video isn't per place"),
    ("run", {"step": "staging", "location": "town", "only": AT_TOWN}, "names its outputs itself"),
])
def test_queuing_checks_the_outputs_it_names(queue, pipeline, project_id, kind, args, message):
    pipeline.new_scene(project_id)

    with pytest.raises(ValueError, match=message):
        queue.enqueue_run(project_id, 1, kind, **args)

    assert queue.for_project(project_id) == []


def test_asking_the_api_for_one(client, worker, project_id, kit, behind):
    asked = {"model": BASIC, "outputs": [{"shot": "shot_01"}]}

    queued = client.post(SCENE_1 + "/jobs", json={"step": "video", "only": asked})

    assert queued.status_code == 202
    kept = {"model": BASIC, "outputs": [{"shot": "shot_01", "effect": None, "location": None}]}
    assert queued.json()["only"] == kept
    worker.run_once()
    job = client.get(f"/jobs/{queued.json()['id']}").json()
    assert (job["status"], job["only"], paid(kit)) == ("succeeded", kept, 1)
    # The whole step, without naming any, is as it was.
    whole = client.post(SCENE_1 + "/jobs", json={"step": "video"})
    assert (whole.status_code, whole.json()["only"]) == (202, None)


@pytest.mark.parametrize("asked", [
    {"model": BASIC, "outputs": []},
    {"model": BASIC, "outputs": [{"shot": "Shot 1"}]},
    {"outputs": [{"shot": "shot_01"}]},
], ids=["no outputs", "no ID", "no model"])
def test_the_api_refuses_one_that_doesnt_say_all_of_it(client, project_id, asked):
    client.post("/projects/test-movie/scenes", json={})

    answer = client.post(SCENE_1 + "/jobs", json={"step": "video", "only": asked})

    assert answer.status_code == 422


# What the page shows of an output before it asks


def test_a_scenes_costs_say_which_model_a_take_would_call(client, pipeline, project_id, copied):
    models = {(each["step"], each["target"]["shot"]): each["model"]
              for each in client.get(SCENE_1 + "/costs").json()["outputs"]}

    assert models["video", "shot_01"] == OLD
    # None for a step without one, a track copied in, and lip sync a shot does without.
    assert [models["subtitles", None], models["sound_effect", "shot_01"], models["lipsync", "shot_01"]] == [None] * 3
    assert models["lipsync", "shot_02"] == "kit/kit-lipsync"


def test_the_status_says_when_only_another_take_failed(pipeline, project_id, kit, made):
    def broken(request):
        raise RuntimeError("no credit left")

    kit.handlers[ModelType.VIDEO] = broken
    with pytest.raises(StepFailedError):
        pipeline.redo(project_id, 1, "video", "shot_01")

    failed = status_of(pipeline, project_id, "video", "shot_01")
    assert (failed.state, failed.selected, failed.failed_again) == ("failed", 1, True)
    assert not status_of(pipeline, project_id, "video", "shot_02").failed_again
    # Once the one in use is out of date too, it isn't fine as it is.
    edit_visual(pipeline, project_id, "shot_01")
    failed = status_of(pipeline, project_id, "video", "shot_01")
    assert (failed.state, failed.failed_again) == ("failed", False)
    # And kept as it is, it's done.
    pipeline.accept(project_id, 1, "video", shot="shot_01")
    assert status_of(pipeline, project_id, "video", "shot_01").state == "done"
