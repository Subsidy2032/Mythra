"""What a job's run asks of models: one that calls none waits for none and counts toward no limit, and none is called
without having been counted, whatever is edited between the worker's look and the run (server/production/worker.py,
Plan.calls_model, and ModelUse in server/production/context.py).

An edit in that gap is made by the worker itself, just before it runs what it started (GapWorker), so nothing depends
on timing.
"""

import json
from collections import Counter
from collections.abc import Callable
from dataclasses import replace

import pytest
from conftest import KIT_MODELS, ClockedWorker, make_references, produce, rate_limited, script_dict, shot, states, wav
from sqlalchemy import func, select
from test_concurrent_generations import used_up_worker, video_ready
from test_cropped_shots import scripted, two_shots
from test_staging import staged_project

from server.clients.mock_client.mock_text_client import _SET
from server.constants.ai_platforms import ModelType
from server.db.tables import ChargeRow, LimitUseRow
from server.production.context import StepContext
from server.production.models import Script
from server.production.target import Action, Target
from server.production.worker import STOPPED_WAITING

LINE = "Here we go."
SHOT_1, SHOT_2 = Target.for_shot(1, "shot_01"), Target.for_shot(1, "shot_02")


class GapWorker(ClockedWorker):
    """A worker that does something in the gap between its look and each run it starts, the next of in_the_gap each
    time. One that starts runs, or waits, for ever fails its test instead."""

    def __init__(self, pipeline, queue, clock, *in_the_gap: Callable[[], object], limits=None) -> None:
        super().__init__(pipeline, queue, clock, limits=limits)
        self.in_the_gap = list(in_the_gap)
        # What it started, in order.
        self.started: list[Action] = []

    def _generate(self, job, action, redo, use) -> None:
        self.started.append(action)
        try:
            assert len(self.started) < 30, "It starts runs for ever"
            if self.in_the_gap:
                self.in_the_gap.pop(0)()
        except BaseException:
            self.queue.finish_generation(job, action, False)
            raise
        super()._generate(job, action, redo, use)

    def wait(self, timeout) -> None:
        if self.clock.now > 1000:
            pytest.fail("The job waits for ever")
        super().wait(timeout)


def a_minute(*models: str) -> dict:
    """Limits high enough never to be waited for, whose uses are counted."""
    return {"models": {model: {"per_minute": 50} for model in models}}


def uses(db_sessions) -> dict[str, int]:
    """How many starts count toward each model's limits."""
    with db_sessions() as session:
        counts = session.execute(select(LimitUseRow.limit_key, func.count()).group_by(LimitUseRow.limit_key))
        return {key: count for key, count in counts}


def charges(db_sessions) -> int:
    with db_sessions() as session:
        return session.scalar(select(func.count()).select_from(ChargeRow)) or 0


def refuse(worker, model, seconds: float | None = None) -> None:
    """Have the worker leave a model alone, as after its provider refused a request."""
    assert worker.backoff.refused(worker.backoff.attempt(model), rate_limited(seconds))


def next_wait(worker, model) -> str:
    """How long the worker says the model is left alone once another request, started now, is refused."""
    refuse(worker, model)
    return worker.backoff.reason(model).split(" again ")[1]


def edit(pipeline, project_id, change: Callable[[dict], object]) -> None:
    """Edit scene 1's script as a person does, by its JSON."""
    content = pipeline.slot(project_id, 1, "script").selected_take().content
    script = json.loads(json.dumps(content))
    change(script)
    pipeline.edit_script(project_id, 1, Script.model_validate(script))


def scored(pipeline, project_id, kit, *, track: bool = True) -> None:
    """Scene 1 with its line spoken and its music still to make, from the project's track or by the model."""
    pipeline.add_track(project_id, "Jingle", wav())
    script = script_dict(shots=[shot("The hero waits", line=LINE)], music_needed=True)
    script["music"]["track"] = "jingle" if track else None
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    pipeline.new_scene(project_id)
    pipeline.run(project_id, 1, "script")
    pipeline.run(project_id, 1, "voice")
    kit.calls.clear()


def use_track(script: dict) -> None:
    script["music"]["track"] = "jingle"


def without_track(script: dict) -> None:
    script["music"]["track"] = None


# What calls no model


def copied_music(pipeline, project_id, kit):
    scored(pipeline, project_id, kit)
    return "music", None, "run", "track"


def copied_ambience(pipeline, project_id, kit):
    pipeline.add_track(project_id, "Rain", wav(), kind="ambience")
    script = script_dict(shots=[shot("The hero waits", seconds=4)], ambience="Rain")
    script["ambience"]["track"] = "rain"
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    pipeline.new_scene(project_id)
    pipeline.run(project_id, 1, "script")
    return "ambience", None, "run", "track"


def copied_effect(pipeline, project_id, kit):
    pipeline.add_track(project_id, "Bell", wav(), kind="effect")
    bell = {"description": "A bell", "start_seconds": 1.0, "duration_seconds": 1.0, "track": "bell"}
    script = script_dict(shots=[shot("A bell tower", seconds=4, sounds=[bell])])
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    pipeline.new_scene(project_id)
    pipeline.run(project_id, 1, "script")
    return "sound_effect", "shot_01", "run", "track"


def cropped_keyframe(pipeline, project_id, kit):
    scripted(kit, *two_shots())
    pipeline.new_scene(project_id)
    produce(pipeline, project_id, 1)
    return "keyframe", "shot_02", "redo", "cropped"


def lost_line(pipeline, project_id, kit):
    scored(pipeline, project_id, kit)
    edit(pipeline, project_id, lambda script: script["shots"][0].update(line=""))
    assert states(pipeline, project_id, 1)[("voice", "shot_01")] == "stale"
    return "voice", "shot_01", "run", None


@pytest.mark.parametrize(("made_ready", "model"), [
    (copied_music, "kit/kit-music"), (copied_ambience, "kit/kit-sound"), (copied_effect, "kit/kit-sound"),
    (cropped_keyframe, "kit/kit-image"), (lost_line, "kit/kit-speech"),
], ids=["music", "ambience", "effect", "cropped keyframe", "voice without a line"])
def test_what_calls_no_model_is_made_while_its_model_takes_nothing(pipeline, queue, db_sessions, project_id, kit,
                                                                   made_ready, model):
    step, in_shot, kind, source = made_ready(pipeline, project_id, kit)
    ctx = pipeline._context(project_id, 1)
    assert str(ctx.model(ctx.workflow.step(step))) == model
    kit.calls.clear()
    # Its provider is refusing requests, and its day is used up.
    worker = used_up_worker(pipeline, queue, db_sessions, model)
    refuse(worker, model, 200)
    queue.enqueue_run(project_id, 1, kind, step=step, shot=in_shot)

    finished = worker.run_job()

    assert (finished.status, finished.error, len(finished.progress)) == ("succeeded", None, 1)
    slot = pipeline.slot(project_id, 1, step, shot=in_shot, effect="sfx_01" if step == "sound_effect" else None)
    take = slot.selected_take()
    assert (None if take is None else take.source, slot.error) == (source, None)
    assert (kit.calls, uses(db_sessions)) == ([], {model: 1})
    # The model is still left alone, and its refusals are still in a row.
    assert worker.backoff.reason(model) is not None
    assert worker.backoff.attempt(model).refusals == 1


def test_a_silent_shot_uses_up_no_day(pipeline, queue, db_sessions, project_id, kit, clock):
    script = script_dict(shots=[shot("The town at dawn", seconds=4), shot("The hero waits", line=LINE)])
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    pipeline.new_scene(project_id)
    pipeline.run(project_id, 1, "script")
    worker = GapWorker(pipeline, queue, clock, limits={"models": {"kit/kit-speech": {"per_day": 1}}})
    queue.enqueue_run(project_id, 1, "redo", step="voice")

    finished = worker.run_job()

    assert (finished.status, finished.error, len(finished.progress)) == ("succeeded", None, 2)
    assert (len(kit.calls_of(ModelType.SPEECH)), uses(db_sessions)) == (1, {"kit/kit-speech": 1})


def test_a_stopping_worker_still_copies_a_track_whose_model_is_refusing(pipeline, queue, project_id, kit, clock):
    scored(pipeline, project_id, kit)
    worker = GapWorker(pipeline, queue, clock)
    refuse(worker, "kit/kit-music", 200)
    worker.stop()
    queue.enqueue_run(project_id, 1, "run", step="music")

    finished = worker.run_job()

    assert (finished.status, finished.error, clock.now) == ("succeeded", None, 0)


@pytest.mark.parametrize("to_track", [True, False], ids=["now copied", "still made"])
def test_what_waited_is_made_after_the_stop_only_if_it_calls_no_model_any_more(pipeline, queue, project_id, kit, clock,
                                                                               to_track):
    scored(pipeline, project_id, kit, track=False)
    worker = GapWorker(pipeline, queue, clock)
    refuse(worker, "kit/kit-music", 200)
    queue.enqueue_run(project_id, 1, "run", step="music")

    def stop():
        if to_track:
            edit(pipeline, project_id, use_track)
        worker.stop()

    worker.while_waiting = stop

    finished = worker.run_job()

    expected = ("succeeded", None) if to_track else ("failed", STOPPED_WAITING)
    assert (finished.status, finished.error, kit.calls) == (*expected, [])


def test_a_track_plan_gets_no_client(pipeline, project_id, kit):
    scored(pipeline, project_id, kit)
    ctx = pipeline._context(project_id, 1)
    step = ctx.workflow.step("music")
    plan = ctx.plan(step, Target.for_scene(1))

    with pytest.raises(RuntimeError, match="music's plan calls no model, so its run can't"):
        ctx.client(step, plan)


def test_a_look_plans_each_candidate_once(pipeline, project_id, kit, monkeypatch):
    pipeline.new_scene(project_id)
    produce(pipeline, project_id, 1)
    plan, planned = StepContext.plan, Counter()

    def counted(ctx, step, target):
        planned[Action(step.NAME, target)] += 1
        return plan(ctx, step, target)

    monkeypatch.setattr(StepContext, "plan", counted)
    # Neither is made from the other: what an output is made from is planned for it as well.
    candidates = [Action("keyframe", SHOT_1), Action("keyframe", SHOT_2)]

    ready = pipeline.readiness(project_id, 1, candidates)

    assert [str(ready[each].model) for each in candidates] == ["kit/kit-image"] * 2
    assert [planned[each] for each in candidates] == [1, 1]


# A model's count of refusals


def after_a_refusal(pipeline, queue, clock, model, *in_the_gap) -> GapWorker:
    """A worker whose model was refused once, and may be asked again."""
    worker = GapWorker(pipeline, queue, clock, *in_the_gap)
    refuse(worker, model)
    clock.now += 10
    return worker


def test_an_output_another_run_made_meanwhile_doesnt_start_the_refusals_over(pipeline, queue, project_id, kit, clock):
    pipeline.new_scene(project_id)
    pipeline.run(project_id, 1, "script")
    worker = after_a_refusal(pipeline, queue, clock, "kit/kit-speech",
                             lambda: pipeline.run(project_id, 1, "voice", "shot_01"))
    queue.enqueue_run(project_id, 1, "run", step="voice", shot="shot_01")

    assert worker.run_job().status == "succeeded"

    assert len(kit.calls_of(ModelType.SPEECH)) == 1
    assert next_wait(worker, "kit/kit-speech") == "within 20 seconds"


def test_a_request_that_succeeds_starts_the_refusals_over_though_its_run_fails(pipeline, queue, project_id, kit,
                                                                               clock):
    pipeline.new_scene(project_id)
    kit.handlers[ModelType.TEXT] = lambda prompt: "Once upon a time"
    worker = after_a_refusal(pipeline, queue, clock, "kit/kit-text")
    queue.enqueue_run(project_id, 1, "run", step="script")

    finished = worker.run_job()

    assert finished.status == "failed" and "isn't JSON" in (finished.error or "")
    assert next_wait(worker, "kit/kit-text") == "within 10 seconds"


# Edited between the look and the run


def test_music_that_comes_to_need_its_model_as_it_starts_waits_for_it(pipeline, queue, db_sessions, project_id, kit,
                                                                      clock):
    scored(pipeline, project_id, kit)
    asked = []
    make = kit.handlers.setdefault(ModelType.MUSIC, lambda request: wav())
    kit.handlers[ModelType.MUSIC] = lambda request: (asked.append(clock.now), make(request))[1]
    worker = GapWorker(pipeline, queue, clock, lambda: edit(pipeline, project_id, without_track),
                       limits=a_minute("kit/kit-music"))
    refuse(worker, "kit/kit-music", 20)
    queue.enqueue_run(project_id, 1, "run", step="music")

    finished = worker.run_job()

    assert (finished.status, finished.error, len(finished.progress)) == ("succeeded", None, 1)
    assert (asked, uses(db_sessions)) == ([20], {"kit/kit-music": 1})
    slot = pipeline.slot(project_id, 1, "music")
    assert [take.source for take in slot.takes] == ["generated"]


def drawn_again(pipeline, project_id, kit):
    """A cropped keyframe that's drawn after all."""
    cropped_keyframe(pipeline, project_id, kit)
    pipeline.set_settings(project_id, 1, "keyframe", {"crop": {"x": 0.5, "y": 0.5, "width": 0.5}}, shot="shot_02")
    return "keyframe", "kit/kit-image", lambda script: script["shots"][1].update(crop=False)


def spoken_again(pipeline, project_id, kit):
    """The voice of a shot that lost its line, and gets another."""
    lost_line(pipeline, project_id, kit)
    return "voice", "kit/kit-speech", lambda script: script["shots"][0].update(line="There we went.")


@pytest.mark.parametrize("made_ready", [drawn_again, spoken_again], ids=["keyframe", "voice"])
def test_what_comes_to_need_its_model_as_it_starts_fails_when_the_day_is_used_up(
    pipeline, queue, db_sessions, project_id, kit, clock, made_ready
):
    step, model, change = made_ready(pipeline, project_id, kit)
    kit.calls.clear()
    with db_sessions.begin() as session:
        session.add(LimitUseRow(limit_key=model))
    worker = GapWorker(pipeline, queue, clock, lambda: edit(pipeline, project_id, change),
                       limits={"models": {model: {"per_day": 1}}})
    queue.enqueue_run(project_id, 1, "run", step=step)

    finished = worker.run_job()

    assert finished.status == "failed" and f"{model} takes 1 a day" in (finished.error or "")
    assert (kit.calls, uses(db_sessions)) == ([], {model: 1})


def test_music_that_comes_to_be_copied_as_it_starts_calls_nothing(pipeline, queue, db_sessions, project_id, kit,
                                                                  clock):
    scored(pipeline, project_id, kit, track=False)
    worker = GapWorker(pipeline, queue, clock, lambda: edit(pipeline, project_id, use_track),
                       limits=a_minute("kit/kit-music"))
    refuse(worker, "kit/kit-music")
    clock.now += 10
    queue.enqueue_run(project_id, 1, "run", step="music")

    finished = worker.run_job()

    assert (finished.status, finished.error, len(worker.started)) == ("succeeded", None, 1)
    assert [take.source for take in pipeline.slot(project_id, 1, "music").takes] == ["track"]
    # The start it was counted for is used up, but the provider took nothing.
    assert (kit.calls, uses(db_sessions)) == ([], {"kit/kit-music": 1})
    assert next_wait(worker, "kit/kit-music") == "within 20 seconds"


def another(pipeline, model_type: ModelType):
    """A second kit model that does what the one projects use does."""
    model = next(model for model in KIT_MODELS if model.type is model_type)
    other = replace(model, id=f"{model.id}-2")
    pipeline.store.add_model(other)
    return other


@pytest.mark.parametrize("stopping", [False, True], ids=["running", "stopping"])
@pytest.mark.parametrize("queued", ["step", "scene"])
def test_a_model_chosen_as_a_line_starts_is_counted_under_its_own_name(
    live_pipeline, live_queue, live_sessions, live_project, kit, clock, queued, stopping
):
    # With their own database sessions: a worker told to stop looks at its jobs at once, beside the run.
    live_pipeline.new_scene(live_project)
    live_pipeline.run(live_project, 1, "script")
    make_references(live_pipeline, live_project, 1)
    other = another(live_pipeline, ModelType.SPEECH)
    seen = []

    def choose():
        live_pipeline.set_model(live_project, "voice", "kit", other.id)
        seen.append(charges(live_sessions))
        if stopping:
            worker.stop()

    def look():
        # As it starts again, nothing is left of the first start.
        slot = live_pipeline.slot(live_project, 1, "voice", shot="shot_01")
        assert (slot.takes, slot.selected, slot.error, slot.skipped_hash) == ([], None, None, None)
        assert (kit.calls_of(ModelType.SPEECH), charges(live_sessions)) == ([], seen[0])

    worker = GapWorker(live_pipeline, live_queue, clock, choose, look, limits=a_minute("kit/kit-speech", str(other)))
    if queued == "step":
        live_queue.enqueue_run(live_project, 1, "run", step="voice", shot="shot_01")
    else:
        live_queue.enqueue_run(live_project, 1, "run_all")

    finished = worker.run_job()

    assert (finished.status, finished.error) == ("succeeded", None)
    voice = Action("voice", SHOT_1)
    assert (worker.started[:2], worker.started.count(voice)) == ([voice, voice], 2)
    [take] = live_pipeline.slot(live_project, 1, "voice", shot="shot_01").takes
    assert take.model == str(other)
    lines = 1 if queued == "step" else 2
    assert (len(kit.calls_of(ModelType.SPEECH)), uses(live_sessions)) == (
        lines, {"kit/kit-speech": 1, str(other): lines})


def test_an_earlier_job_still_waits_for_what_is_started_again_for_another_model(
    live_pipeline, live_queue, live_project, kit, clock
):
    scene = video_ready(live_pipeline, live_project)
    other = another(live_pipeline, ModelType.IMAGE)
    worker = GapWorker(
        live_pipeline, live_queue, clock, lambda: live_pipeline.set_model(live_project, "keyframe", "kit", other.id)
    )
    # The video's model is left alone, so a keyframe redone by a later job starts before the video.
    refuse(worker, "kit/kit-video")
    live_queue.enqueue_run(live_project, scene, "run", step="video", shot="shot_01")
    live_queue.enqueue_run(live_project, scene, "redo", step="keyframe", shot="shot_01")
    worker.schedule()
    worker.wait(None)
    clock.sleep(60)

    while live_queue.for_project(live_project, ("queued", "running")):
        worker.schedule()
        # As run_once waits: for what's being made, however long it takes.
        worker.wait(None if worker._free_threads() < worker.threads else 0)

    keyframe, video = Action("keyframe", SHOT_1), Action("video", SHOT_1)
    assert worker.started == [keyframe, keyframe, video]
    assert states(live_pipeline, live_project, scene)[("video", "shot_01")] == "done"


# A change of a take, which always calls its model


def test_a_change_of_a_cropped_take_counts_though_its_plan_calls_no_model(pipeline, queue, db_sessions, project_id,
                                                                          kit, clock):
    cropped_keyframe(pipeline, project_id, kit)
    kit.calls.clear()
    before = pipeline.slot(project_id, 1, "keyframe", shot="shot_02")
    worker = GapWorker(pipeline, queue, clock, limits={"models": {"kit/kit-image": {"per_day": 1}}})
    first, second = (queue.enqueue_change(project_id, Action("keyframe", SHOT_2), 1, words)
                     for words in ("Brighter", "Darker"))

    assert (worker.run_job().status, worker.run_job().status) == ("succeeded", "failed")

    assert queue.get(first.id).error is None
    assert "kit/kit-image takes 1 a day" in (queue.get(second.id).error or "")
    assert (len(kit.calls), uses(db_sessions)) == (1, {"kit/kit-image": 1})
    slot = pipeline.slot(project_id, 1, "keyframe", shot="shot_02")
    assert (len(slot.takes), slot.error) == (len(before.takes) + 1, None)


@pytest.mark.parametrize("crop", [True, False], ids=["cropped meanwhile", "drawn meanwhile"])
def test_a_change_calls_the_model_it_was_counted_for_whatever_its_shots_crop_becomes(
    pipeline, queue, db_sessions, project_id, kit, clock, crop
):
    scripted(kit, *two_shots(crop=not crop))
    pipeline.new_scene(project_id)
    produce(pipeline, project_id, 1)
    kit.calls.clear()
    worker = GapWorker(pipeline, queue, clock, lambda: edit(
        pipeline, project_id, lambda script: script["shots"][1].update(crop=crop)), limits=a_minute("kit/kit-image"))
    queue.enqueue_change(project_id, Action("keyframe", SHOT_2), 1, "Brighter")

    finished = worker.run_job()

    assert (finished.status, finished.error, len(worker.started)) == ("succeeded", None, 1)
    assert (len(kit.calls), uses(db_sessions)) == (1, {"kit/kit-image": 1})


@pytest.mark.parametrize(("step", "model_type"), [
    ("keyframe", ModelType.IMAGE), ("script", ModelType.TEXT), ("set", ModelType.TEXT),
])
def test_a_model_chosen_as_a_change_starts_is_counted_under_its_own_name(pipeline, queue, db_sessions, project_id, kit,
                                                                         clock, step, model_type):
    if step == "set":
        staged_project(pipeline, project_id, kit)
    else:
        pipeline.new_scene(project_id)
    produce(pipeline, project_id, 1)
    action = {
        "keyframe": Action("keyframe", SHOT_1),
        "script": Action("script", Target.for_scene(1)),
        "set": Action("set", Target.for_asset("location", "town")),
    }[step]
    if step == "script":
        rewritten = {"shots": [{"number": 1, **shot("The town at dusk", location="town", line=LINE)}]}
        kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(rewritten)
    elif step == "set":
        kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(_SET)

    def slot():
        if action.target.is_asset:
            return pipeline.asset_slot(project_id, *action.target.asset_ref, step=step)
        return pipeline.slot(project_id, 1, step, shot=action.target.shot)

    kit.calls.clear()
    before, charged = slot(), charges(db_sessions)
    other = another(pipeline, model_type)

    def look():
        assert (slot(), kit.calls, charges(db_sessions)) == (before, [], charged)

    worker = GapWorker(pipeline, queue, clock, lambda: pipeline.set_model(project_id, step, "kit", other.id), look,
                       limits=a_minute(f"kit/kit-{model_type.value}", str(other)))
    # It's to wait for the model chosen, which is refusing others.
    refuse(worker, str(other), 20)
    queue.enqueue_change(project_id, action, 1, "Make it dusk", shots=["shot_01"] if step == "script" else None)

    finished = worker.run_job()

    assert (finished.status, finished.error, clock.now) == ("succeeded", None, 20)
    assert worker.started == [action, action]
    after = slot()
    assert [take.source for take in after.takes[len(before.takes):]] == ["changed"]
    assert (after.takes[-1].model, after.error) == (str(other), None)
    assert (len(kit.calls), charges(db_sessions)) == (1, charged + 1)
    assert uses(db_sessions) == {f"kit/kit-{model_type.value}": 1, str(other): 1}
