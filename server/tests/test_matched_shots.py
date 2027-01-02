"""Matched shots: a shot's keyframe can be drawn with an earlier shot's, so the place, the clothes and the light stay
the same from shot to shot."""

import json

import pytest
from conftest import DEFAULT_OUTPUTS, kit_png, make_references, produce, script_dict, shot, states

from server.constants.ai_platforms import Model, ModelType
from server.production.models import LeftOutInput, TakeInput
from server.production.steps.base_step import StepError
from server.production.steps.keyframe_step import KeyframeStep
from server.production.steps.shot_prompt import MATCHED

WIDE = "The hero walks into the town square"
CLOSE = "The hero stops and looks up"


def scripted(kit, *shots):
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(shots=list(shots)))


def two_shots(**close):
    """A wide shot, and a closer one that matches it, as the script model writes it: by its number."""
    return (
        shot(WIDE, characters=["hero"], location="town"),
        shot(CLOSE, characters=["hero"], location="town", match_shot=close.pop("match_shot", 1), **close),
    )


def produced(pipeline, project_id, kit, *shots):
    scripted(kit, *shots)
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene)
    return scene


def test_the_models_shot_number_becomes_the_matched_shots_id(pipeline, project_id, kit):
    scripted(kit, *two_shots())
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")

    first, second = pipeline.script(project_id, scene).shots
    assert (first.match_shot, second.match_shot) == (None, first.id)


def test_a_keyframe_is_drawn_with_the_matched_shots_keyframe_after_its_references(pipeline, project_id, kit):
    scene = produced(pipeline, project_id, kit, *two_shots())

    first = pipeline.read_take(project_id, scene, "keyframe", shot="shot_01")
    keyframes = [request for request in kit.calls_of(ModelType.IMAGE) if request.prompt.startswith(CLOSE)]
    [request] = keyframes
    assert request.reference_images[-1] == first
    assert f"3. {MATCHED}" in request.prompt.splitlines()
    # It says what to keep, never the shot's number, which changes when shots move.
    assert "Shot 1" not in request.prompt
    [take] = pipeline.slot(project_id, scene, "keyframe", shot="shot_02").takes
    assert take.inputs[-1] == TakeInput(output="keyframe/shot_01", take=1)


def test_a_shot_that_matches_nothing_keeps_its_prompt(pipeline, project_id, kit):
    scene = produced(pipeline, project_id, kit, *two_shots(match_shot=None))

    keyframes = [request for request in kit.calls_of(ModelType.IMAGE) if request.prompt.startswith(CLOSE)]
    [request] = keyframes
    assert MATCHED not in request.prompt
    [take] = pipeline.slot(project_id, scene, "keyframe", shot="shot_02").takes
    assert all(each.output.startswith("reference_image/") for each in take.inputs)


def test_without_room_the_matched_keyframe_is_left_out(pipeline, project_id, kit, store):
    store.add_model(Model("kit", "kit-image-one", ModelType.IMAGE, max_reference_images=2,
                          aspect_ratios=("16:9", "1:1")))
    pipeline.set_model(project_id, "keyframe", "kit", "kit-image-one")

    scene = produced(pipeline, project_id, kit, *two_shots())

    [take] = pipeline.slot(project_id, scene, "keyframe", shot="shot_02").takes
    assert [each.output for each in take.inputs] == ["reference_image/character/hero", "reference_image/location/town"]
    assert take.left_out == [
        LeftOutInput(output="keyframe/shot_01", reason="The model takes only 2 reference images"),
    ]


def test_a_newer_take_of_the_matched_keyframe_makes_only_its_matching_shot_stale(pipeline, project_id, kit):
    scene = produced(pipeline, project_id, kit, *two_shots(), shot("The sky", match_shot=None))

    dependents = pipeline.dependents(project_id, scene, "keyframe", shot="shot_01")
    assert ("keyframe", "shot_02") in [(action.step, action.target.shot) for action in dependents]

    pipeline.upload(project_id, scene, "keyframe", kit_png("another keyframe"), shot="shot_01")

    current = states(pipeline, project_id, scene, "keyframe")
    assert current == {
        ("keyframe", "shot_01"): "done", ("keyframe", "shot_02"): "stale", ("keyframe", "shot_03"): "done",
    }


def test_a_run_of_every_keyframe_makes_them_in_order(pipeline, project_id, kit):
    scripted(kit, *two_shots())
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    pipeline.run(project_id, scene, "reference_image")

    pipeline.run(project_id, scene, "keyframe")
    pipeline.redo(project_id, scene, "keyframe")

    [take] = pipeline.slot(project_id, scene, "keyframe", shot="shot_02").takes[-1:]
    assert take.inputs[-1] == TakeInput(output="keyframe/shot_01", take=2)


def test_a_keyframe_job_waits_for_the_keyframe_it_makes_first(pipeline, queue, worker, project_id, kit):
    scripted(kit, *two_shots())
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    pipeline.run(project_id, scene, "reference_image")
    job = queue.enqueue_run(project_id, scene, "run", step="keyframe")

    finished = worker.run_once()

    assert (finished.id, finished.status, finished.error) == (job.id, "succeeded", None)
    assert set(states(pipeline, project_id, scene, "keyframe").values()) == {"done"}


def refuse_keyframe(monkeypatch, refused):
    """Have the keyframe step refuse to make a shot's keyframe as things are."""
    plan = KeyframeStep.plan

    def refusing(self, ctx, target):
        if target.shot == refused:
            raise StepError("It can't be drawn")
        return plan(self, ctx, target)

    monkeypatch.setattr(KeyframeStep, "plan", refusing)


def keyframe_takes(pipeline, project_id, scene):
    return {status.target.shot: status.takes for status in pipeline.status(project_id, scene)
            if status.step == "keyframe"}


def test_a_redo_of_every_keyframe_leaves_out_those_drawn_from_a_refused_one(pipeline, queue, unwaiting_worker,
                                                                            project_id, kit, monkeypatch):
    scene = produced(pipeline, project_id, kit, shot(WIDE, location="town"),
                     shot(CLOSE, location="town", match_shot=1), shot("Rain", location="town", match_shot=2),
                     shot("The sky"))
    refuse_keyframe(monkeypatch, "shot_01")
    # The second is done, so nothing says that the third, drawn with it, has a refused one behind it.
    assert states(pipeline, project_id, scene, "keyframe") == {
        ("keyframe", "shot_01"): "stale", ("keyframe", "shot_02"): "done", ("keyframe", "shot_03"): "done",
        ("keyframe", "shot_04"): "done",
    }
    queue.enqueue_run(project_id, scene, "redo", step="keyframe")

    finished = unwaiting_worker.run_job()

    assert (finished.status, finished.error) == (
        "failed", "Everything else it could make is made, but keyframe failed for scene 1, Shot 1: It can't be drawn"
    )
    assert keyframe_takes(pipeline, project_id, scene) == {"shot_01": 1, "shot_02": 1, "shot_03": 1, "shot_04": 2}


def test_a_keyframe_an_edit_makes_from_a_later_refused_one_is_left_out(pipeline, queue, unwaiting_worker, project_id,
                                                                       kit, monkeypatch):
    scripted(kit, shot(WIDE), shot(CLOSE), shot("Rain"), shot("The sky"))
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    make_references(pipeline, project_id, scene)
    refuse_keyframe(monkeypatch, "shot_04")

    def turn_them_round(request):
        # The job lists the shots in the order they had when it started: the second before the third, which it's now
        # drawn with, and that before the fourth.
        kit.handlers[ModelType.IMAGE] = DEFAULT_OUTPUTS[ModelType.IMAGE]
        script = pipeline.script(project_id, scene).model_copy(deep=True)
        first, second, third, fourth = script.shots
        second.match_shot, third.match_shot = third.id, fourth.id
        script.shots = [first, fourth, third, second]
        pipeline.edit_script(project_id, scene, script)
        return DEFAULT_OUTPUTS[ModelType.IMAGE](request)

    kit.handlers[ModelType.IMAGE] = turn_them_round
    queue.enqueue_run(project_id, scene, "run", step="keyframe")

    finished = unwaiting_worker.run_job()

    # It's the scene's second shot now.
    assert (finished.status, finished.error) == (
        "failed", "Everything else it could make is made, but keyframe failed for scene 1, Shot 2: It can't be drawn"
    )
    assert keyframe_takes(pipeline, project_id, scene) == {"shot_01": 1, "shot_02": 0, "shot_03": 0, "shot_04": 0}


def hero_first():
    """Two pairs of shots, the later of each drawn with the earlier's keyframe, of which only the first shows the
    hero."""
    return (
        shot(WIDE, characters=["hero"], location="town"), shot("The empty square", location="town"),
        shot("The square, closer", location="town", match_shot=2), shot("The door he came by", match_shot=1),
    )


HERO_NOT_READY = (
    "Everything else it could make is made, but keyframe can't run yet: scene 1, Shot 1 waits on reference images for "
    "character Hero"
)


@pytest.fixture
def without_hero(pipeline, project_id, kit):
    """The scene of hero_first, with the town's image made and the hero's not."""
    scripted(kit, *hero_first())
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    pipeline.generate_asset(project_id, "location", "town")
    return scene


def drawn_with(pipeline, project_id, scene, shot_id):
    """The matched shot's keyframe that the shot's take in use was drawn with."""
    return pipeline.slot(project_id, scene, "keyframe", shot=shot_id).selected_take().inputs[-1]


def test_a_run_of_every_keyframe_leaves_out_those_drawn_from_one_not_ready(pipeline, queue, unwaiting_worker,
                                                                           project_id, without_hero):
    queue.enqueue_run(project_id, without_hero, "run", step="keyframe")

    finished = unwaiting_worker.run_job()

    # The fourth isn't named: it only waits for the first.
    assert (finished.status, finished.error) == ("failed", f"{HERO_NOT_READY} (not made yet)")
    assert [made["shot"] for made in finished.progress] == ["shot_02", "shot_03"]
    assert keyframe_takes(pipeline, project_id, without_hero) == {
        "shot_01": 0, "shot_02": 1, "shot_03": 1, "shot_04": 0,
    }
    assert drawn_with(pipeline, project_id, without_hero, "shot_03") == TakeInput(output="keyframe/shot_02", take=1)


def test_a_keyframe_that_becomes_ready_is_made_and_then_those_drawn_from_it(pipeline, queue, unwaiting_worker,
                                                                            project_id, without_hero, kit):
    def make_the_heros_image_first(request):
        del kit.handlers[ModelType.IMAGE]
        pipeline.generate_asset(project_id, "character", "hero")
        return DEFAULT_OUTPUTS[ModelType.IMAGE](request)

    kit.handlers[ModelType.IMAGE] = make_the_heros_image_first
    queue.enqueue_run(project_id, without_hero, "run", step="keyframe")

    finished = unwaiting_worker.run_job()

    assert (finished.status, finished.error) == ("succeeded", None)
    assert [made["shot"] for made in finished.progress] == ["shot_02", "shot_01", "shot_03", "shot_04"]
    assert set(keyframe_takes(pipeline, project_id, without_hero).values()) == {1}
    assert drawn_with(pipeline, project_id, without_hero, "shot_04") == TakeInput(output="keyframe/shot_01", take=1)


def test_a_redo_of_every_keyframe_leaves_out_those_drawn_from_one_not_ready(pipeline, queue, unwaiting_worker,
                                                                            project_id, kit):
    scene = produced(pipeline, project_id, kit, *hero_first())
    pipeline.update_character(project_id, "hero", description="A young traveller")
    queue.enqueue_run(project_id, scene, "redo", step="keyframe")

    finished = unwaiting_worker.run_job()

    assert (finished.status, finished.error) == ("failed", f"{HERO_NOT_READY} (out of date)")
    assert keyframe_takes(pipeline, project_id, scene) == {"shot_01": 1, "shot_02": 2, "shot_03": 2, "shot_04": 1}
    assert drawn_with(pipeline, project_id, scene, "shot_03") == TakeInput(output="keyframe/shot_02", take=2)


@pytest.mark.parametrize(("matched", "error"), [
    ("shot_02", "Shot 1 matches Shot 2, which doesn't come before it"),
    ("shot_01", "Shot 1 matches Shot 1, which doesn't come before it"),
    ("shot_09", "Shot 1 matches a shot that isn't in the script"),
])
def test_a_shot_can_only_match_an_earlier_one(pipeline, project_id, kit, matched, error):
    scripted(kit, *two_shots())
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    script = pipeline.script(project_id, scene).model_copy(deep=True)
    script.shots[0].match_shot = matched

    with pytest.raises(StepError, match=error):
        pipeline.edit_script(project_id, scene, script)


def test_the_script_is_asked_for_matches_except_with_one_shot_a_scene(pipeline, project_id, kit):
    produced(pipeline, project_id, kit, *two_shots())

    [prompt] = kit.calls_of(ModelType.TEXT)
    assert '"match_shot"' in prompt
    assert "set match_shot to that shot's number" in prompt


def test_the_video_is_sent_the_matched_keyframe_too_where_there_is_room(pipeline, project_id, kit):
    # The kit video model takes two reference images: the hero's, then the matched keyframe.
    scene = produced(pipeline, project_id, kit, shot(WIDE, characters=["hero"], location="town"),
                     shot(CLOSE, characters=["hero"], match_shot=1))

    first = pipeline.read_take(project_id, scene, "keyframe", shot="shot_01")
    video = next(request for request in kit.calls_of(ModelType.VIDEO) if request.prompt.startswith(CLOSE))
    assert video.reference_images[-1] == first
    assert f"2. {MATCHED}" in video.prompt.splitlines()
    [take] = pipeline.slot(project_id, scene, "video", shot="shot_02").takes
    assert take.inputs == [
        TakeInput(output="keyframe/shot_02", take=1),
        TakeInput(output="reference_image/character/hero", take=1),
        TakeInput(output="keyframe/shot_01", take=1),
    ]
    dependents = pipeline.dependents(project_id, scene, "keyframe", shot="shot_01")
    assert ("video", "shot_02") in [(action.step, action.target.shot) for action in dependents]


def test_without_room_the_video_leaves_the_matched_keyframe_out(pipeline, project_id, kit):
    scene = produced(pipeline, project_id, kit, *two_shots())

    [take] = pipeline.slot(project_id, scene, "video", shot="shot_02").takes
    assert LeftOutInput(output="keyframe/shot_01", reason="The model takes only 2 reference images") in take.left_out


def test_a_video_model_that_takes_no_references_with_its_keyframe_leaves_the_matched_one_out(
    pipeline, project_id, kit, store
):
    store.add_model(Model("kit", "kit-video-either", ModelType.VIDEO, max_reference_images=2,
                          supports_first_frame=True, clip_seconds=(4, 8), aspect_ratios=("16:9", "1:1")))
    pipeline.set_model(project_id, "video", "kit", "kit-video-either")

    scene = produced(pipeline, project_id, kit, *two_shots())

    [take] = pipeline.slot(project_id, scene, "video", shot="shot_02").takes
    assert take.inputs == [TakeInput(output="keyframe/shot_02", take=1)]
    reason = "The model can't take reference images with a first frame"
    assert LeftOutInput(output="keyframe/shot_01", reason=reason) in take.left_out
