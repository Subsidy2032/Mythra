"""A scene staged in 3D whose shots are at more than one place (server/production/steps/staged.py): it's staged at each
place that has a set, each on its own, and what's done without one as its place gets a set stays as it is, until the
person has the place staged."""

import json

import pytest
from conftest import images_to_make, make_references, produce, shot, states
from test_kept_stagings import answer
from test_staging import (
    image_calls,
    lost_by_saving,
    png,
    put_out_by_saving,
    rewrite_shot,
    script_status,
    staged_project,
    with_camera,
)

from server.clients.errors import ProviderError
from server.clients.mock_client.mock_text_client import _SET, staging_for
from server.constants.ai_platforms import Model, ModelType
from server.costs import estimates
from server.production.crops import Crop
from server.production.pipeline import StepFailedError, StepNotReadyError
from server.production.staging import Set
from server.production.steps import plate_step
from server.production.steps.base_step import StepError
from server.production.steps.staging_step import SET_HEADING, SHOTS_HEADING, STAGING_PROMPT_OPENING
from server.production.target import Action, Target

IN_TOWN, AT_THE_INN = ("shot_01", "shot_02", "shot_03"), ("shot_04", "shot_05")
NOT_STAGED = "Inn isn't staged in this scene: its shots are drawn from the script"
NO_SET = "Inn has no set, so its shots are drawn as without staging"


@pytest.fixture(autouse=True)
def small_views(monkeypatch):
    """Views are drawn small, since only what's asked for and what's kept is looked at here."""
    monkeypatch.setattr(plate_step, "VIEW_WIDTH", 192)


def first_takes(pipeline, project_id, scene):
    """The takes in use of the scene's outputs, by step and what each is of; not the staging of a place it isn't staged
    at, which the scene lists, or not, as the place's set is turned on or off."""
    return {(each.step, each.target): each.selected for each in pipeline.status(project_id, scene)
            if each.step not in ("set", "reference_image") and each.settings.get("needed", True)}


@pytest.fixture
def scene(pipeline, project_id, kit):
    """A scene of three shots in the town, where it's staged, and one at the inn, whose bible entry has no set."""
    pipeline.add_location(project_id, "Inn", "A low room", location_id="inn")
    return staged_project(pipeline, project_id, kit, more=[shot("Ada comes in", characters=["ada"], location="inn")])


def nothing_is_made_again(pipeline, queue, worker, project_id, scene, kit, before):
    """Everything of the scene is done as it was before, and a run of all of it asks no model for anything."""
    assert set(states(pipeline, project_id, scene).values()) <= {"done", "skipped"}
    assert first_takes(pipeline, project_id, scene) == before
    kit.calls.clear()
    job = queue.enqueue_run(project_id, scene, "run_all")
    worker.run_once()
    assert (queue.get(job.id).status, queue.get(job.id).progress, kit.calls) == ("succeeded", [], [])
    assert first_takes(pipeline, project_id, scene) == before


def test_a_set_made_later_leaves_what_was_drawn_without_one(pipeline, queue, worker, project_id, kit, scene):
    produce(pipeline, project_id, scene)
    before = first_takes(pipeline, project_id, scene)

    pipeline.generate_asset(project_id, "location", "inn", step="set")

    assert pipeline.set_of(project_id, "inn") is not None
    nothing_is_made_again(pipeline, queue, worker, project_id, scene, kit, before)


def test_a_set_turned_on_later_leaves_what_was_drawn(pipeline, queue, worker, project_id, kit, scene):
    pipeline.run(project_id, scene, "script")
    make_references(pipeline, project_id, scene)
    pipeline.generate_asset(project_id, "location", "inn", step="set")
    pipeline.set_asset_settings(project_id, "location", "inn", {"needed": False}, step="set")
    produce(pipeline, project_id, scene)
    before = first_takes(pipeline, project_id, scene)

    pipeline.set_asset_settings(project_id, "location", "inn", {"needed": True}, step="set")

    assert pipeline.set_of(project_id, "inn") is not None
    nothing_is_made_again(pipeline, queue, worker, project_id, scene, kit, before)


def test_a_picture_uploaded_without_a_staging_stays(pipeline, queue, worker, project_id, kit, scene):
    produce(pipeline, project_id, scene)
    pipeline.upload(project_id, scene, "keyframe", png(64, 36, (20, 30, 40)), shot="shot_04")
    produce(pipeline, project_id, scene)
    before = first_takes(pipeline, project_id, scene)
    assert pipeline.slot(project_id, scene, "keyframe", shot="shot_04").selected_take().source == "uploaded"

    pipeline.generate_asset(project_id, "location", "inn", step="set")

    nothing_is_made_again(pipeline, queue, worker, project_id, scene, kit, before)


def kept_as_it_is(pipeline, project_id, scene):
    """The scene finished, with everything that's out of date kept as it is."""
    for step in ("keyframe", "video", "lipsync", "assembly"):
        for each in pipeline.status(project_id, scene):
            if each.step == step and each.state == "stale":
                pipeline.accept(project_id, scene, step, shot=each.target.shot)
    produce(pipeline, project_id, scene)


def turn_set(pipeline, project_id, on):
    pipeline.set_asset_settings(project_id, "location", "inn", {"needed": on}, step="set")


# Each finishes a scene while its inn has no set in use, and returns what gives it one.


def a_shot_moved_there(pipeline, project_id, kit):
    pipeline.add_location(project_id, "Inn", "A low room", location_id="inn")
    scene = staged_project(pipeline, project_id, kit)
    produce(pipeline, project_id, scene)
    rewrite_shot(pipeline, project_id, scene, 2, location="inn")
    make_references(pipeline, project_id, scene)
    kept_as_it_is(pipeline, project_id, scene)
    return scene, lambda: pipeline.generate_asset(project_id, "location", "inn", step="set")


def its_set_turned_off(pipeline, project_id, kit):
    scene = set_up(pipeline, project_id, kit)
    produce(pipeline, project_id, scene)
    turn_set(pipeline, project_id, on=False)
    kept_as_it_is(pipeline, project_id, scene)
    return scene, lambda: turn_set(pipeline, project_id, on=True)


def turned_off_once_staged(pipeline, project_id, kit):
    scene = set_up(pipeline, project_id, kit)
    pipeline.run(project_id, scene, "staging")
    turn_set(pipeline, project_id, on=False)
    uploaded(pipeline, project_id, scene)
    produce(pipeline, project_id, scene)
    return scene, lambda: turn_set(pipeline, project_id, on=True)


def drawn_again_though_it_was_said(pipeline, project_id, kit):
    scene = set_up(pipeline, project_id, kit)
    turn(pipeline, project_id, scene, on=True)
    produce(pipeline, project_id, scene)
    turn_set(pipeline, project_id, on=False)
    produce(pipeline, project_id, scene)
    return scene, lambda: turn_set(pipeline, project_id, on=True)


def out_of_3d(pipeline, project_id, kit):
    scene = set_up(pipeline, project_id, kit)
    produce(pipeline, project_id, scene)
    pipeline.set_workflow(project_id, "film", {})
    kept_as_it_is(pipeline, project_id, scene)
    return scene, lambda: pipeline.set_workflow(project_id, "film", {"staging": "three_d"})


def an_older_set_chosen(pipeline, project_id, kit):
    """The inn is described otherwise since its set was made, so turning that on again puts none in use."""
    scene = set_up(pipeline, project_id, kit)
    turn_set(pipeline, project_id, on=False)
    pipeline.update_location(project_id, "inn", description="A high room")
    turn_set(pipeline, project_id, on=True)
    assert pipeline.set_of(project_id, "inn") is None
    produce(pipeline, project_id, scene)
    return scene, lambda: pipeline.select_asset_take(project_id, "location", "inn", 1, step="set")


def a_set_made_by_hand(pipeline, project_id, kit):
    pipeline.add_location(project_id, "Inn", "A low room", location_id="inn")
    scene = staged_project(pipeline, project_id, kit, more=[shot("Ada comes in", characters=["ada"], location="inn")])
    produce(pipeline, project_id, scene)
    return scene, lambda: pipeline.edit_set(project_id, "inn", Set.model_validate(_SET))


@pytest.mark.parametrize("finished", [
    a_shot_moved_there, its_set_turned_off, turned_off_once_staged, drawn_again_though_it_was_said, out_of_3d,
    an_older_set_chosen, a_set_made_by_hand,
])
def test_whats_done_as_its_place_gets_a_set_stays(pipeline, queue, worker, project_id, kit, finished):
    scene, gets_a_set = finished(pipeline, project_id, kit)
    before = first_takes(pipeline, project_id, scene)

    gets_a_set()

    assert pipeline.set_of(project_id, "inn") is not None
    assert staging_rows(pipeline, project_id, scene)["inn"] == ("skipped", NOT_STAGED, {"needed": False})
    nothing_is_made_again(pipeline, queue, worker, project_id, scene, kit, before)


def test_a_set_turned_off_and_on_again_leaves_its_place_staged(pipeline, project_id, kit, at_both):
    """Nothing there is done without the set yet, as with a scene that's half made."""
    before = first_takes(pipeline, project_id, at_both)
    turn_set(pipeline, project_id, on=False)
    turn_set(pipeline, project_id, on=True)
    assert needs_work(pipeline, project_id, at_both) == set()
    assert first_takes(pipeline, project_id, at_both) == before


def test_the_pictures_that_are_done_win(pipeline, project_id, kit, at_both):
    """One of the inn's two shots is drawn from the script while its set is turned off; the other waits to be."""
    turn_set(pipeline, project_id, on=False)
    pipeline.run(project_id, at_both, "keyframe", "shot_04")
    turn_set(pipeline, project_id, on=True)

    assert staging_rows(pipeline, project_id, at_both)["inn"] == ("skipped", NOT_STAGED, {"needed": False})
    now = states(pipeline, project_id, at_both, "keyframe")
    assert (now["keyframe", "shot_04"], now["keyframe", "shot_05"]) == ("done", "stale")
    # The staging is there for when it's asked for.
    turn(pipeline, project_id, at_both, on=True)
    assert staging_rows(pipeline, project_id, at_both)["inn"] == ("done", None, {"needed": True})


def test_more_pictures_drawn_in_the_set_win(pipeline, project_id, kit, at_both):
    """One of the town's three shots is drawn from the script while its set is turned off."""
    def turn_towns_set(on):
        pipeline.set_asset_settings(project_id, "location", "town", {"needed": on}, step="set")

    turn_towns_set(on=False)
    pipeline.run(project_id, at_both, "keyframe", "shot_01")
    turn_towns_set(on=True)

    assert staging_rows(pipeline, project_id, at_both)["town"][0] == "done"
    now = states(pipeline, project_id, at_both, "keyframe")
    assert [now["keyframe", f"shot_0{shot}"] for shot in (1, 2, 3)] == ["stale", "done", "done"]


def test_a_place_to_be_staged_once_it_has_a_set_is(pipeline, project_id, kit, scene):
    """Asked for over what's drawn there, which waits for it from then on."""
    produce(pipeline, project_id, scene)
    turn(pipeline, project_id, scene, on=True)
    pipeline.generate_asset(project_id, "location", "inn", step="set")
    assert staging_rows(pipeline, project_id, scene)["inn"] == ("pending", None, {"needed": True})


@pytest.mark.parametrize("out_of_3d", [True, False])
def test_whats_done_as_its_place_can_have_a_set_again_stays(pipeline, queue, worker, project_id, kit, scene, out_of_3d):
    """Its staging was asked for, and would have waited for a set, which the place has never had."""
    pipeline.run(project_id, scene, "script")
    turn(pipeline, project_id, scene, on=True)
    if out_of_3d:
        pipeline.set_workflow(project_id, "film", {})
    else:
        turn_set(pipeline, project_id, on=False)
    produce(pipeline, project_id, scene)
    before = first_takes(pipeline, project_id, scene)

    if out_of_3d:
        pipeline.set_workflow(project_id, "film", {"staging": "three_d"})
    else:
        turn_set(pipeline, project_id, on=True)

    assert staging_rows(pipeline, project_id, scene)["inn"] == ("skipped", NOT_STAGED, {"needed": False})
    nothing_is_made_again(pipeline, queue, worker, project_id, scene, kit, before)


def test_what_a_scene_in_the_trash_has_done_stays(pipeline, queue, worker, project_id, kit, scene):
    produce(pipeline, project_id, scene)
    before = first_takes(pipeline, project_id, scene)
    unmade = pipeline.new_scene(project_id)
    pipeline.run(project_id, unmade, "script")
    for each in (scene, unmade):
        pipeline.delete_scene(project_id, each)

    pipeline.generate_asset(project_id, "location", "inn", step="set")

    for each in (scene, unmade):
        pipeline.restore_scene(project_id, each)
    nothing_is_made_again(pipeline, queue, worker, project_id, scene, kit, before)
    assert staging_rows(pipeline, project_id, unmade)["inn"] == ("pending", None, {"needed": True})


def test_a_set_thats_long_in_the_making_leaves_a_place_that_got_its_own_meanwhile(pipeline, project_id, kit, scene):
    """Its job goes by the project as it was when it began."""
    pipeline.run(project_id, scene, "script")
    make_references(pipeline, project_id, scene)
    pipeline.add_location(project_id, "Pier", "Wet boards", location_id="pier")
    pipeline.generate_asset(project_id, "location", "pier")
    given = kit.handlers[ModelType.TEXT]

    def while_its_made(prompt):
        kit.handlers[ModelType.TEXT] = given
        pipeline.edit_set(project_id, "inn", Set.model_validate(_SET))
        produce(pipeline, project_id, scene)
        return given(prompt)

    kit.handlers[ModelType.TEXT] = while_its_made
    pipeline.generate_asset(project_id, "location", "pier", step="set")

    assert pipeline.set_of(project_id, "pier") is not None
    assert staging_rows(pipeline, project_id, scene)["inn"] == ("done", None, {"needed": True})
    assert needs_work(pipeline, project_id, scene) == set()


def test_a_picture_stays_though_another_take_of_it_failed(pipeline, project_id, kit, scene):
    produce(pipeline, project_id, scene)
    given = kit.handlers[ModelType.IMAGE]

    def refused(request):
        raise ProviderError("failed", "HTTP 500", provider="Kit")

    kit.handlers[ModelType.IMAGE] = refused
    with pytest.raises(StepFailedError):
        pipeline.redo(project_id, scene, "keyframe", "shot_04")
    kit.handlers[ModelType.IMAGE] = given

    pipeline.generate_asset(project_id, "location", "inn", step="set")

    assert staging_rows(pipeline, project_id, scene)["inn"] == ("skipped", NOT_STAGED, {"needed": False})


def test_shots_moved_to_a_place_without_a_set_wait_for_it(pipeline, project_id, kit, scene):
    """Most shots are there then, with the pictures they had where they were."""
    produce(pipeline, project_id, scene)
    pipeline.add_location(project_id, "Pier", "Wet boards", location_id="pier")
    pipeline.generate_asset(project_id, "location", "pier")
    for shot_number in (1, 2, 3):
        rewrite_shot(pipeline, project_id, scene, shot_number, location="pier")

    assert staging_rows(pipeline, project_id, scene)["pier"][2] == {"needed": True}
    # A run has nothing to make until then.
    assert pipeline.next_actions(project_id, scene) == []


def test_a_set_made_as_its_project_is_deleted_is_kept(pipeline, project_id, kit, scene):
    """A worker that was thought to have stopped saves what it has paid for."""
    produce(pipeline, project_id, scene)
    given = kit.handlers[ModelType.TEXT]
    kit.handlers[ModelType.TEXT] = lambda prompt: (pipeline.delete_project(project_id), given(prompt))[1]
    pipeline.generate_asset(project_id, "location", "inn", step="set")
    pipeline.restore_project(project_id)
    assert pipeline.set_of(project_id, "inn") is not None


def test_a_film_whose_workflow_is_gone_can_be_staged_in_3d(pipeline, project_id, kit, scene):
    project = pipeline.load_project(project_id)
    project.workflow = "gone"
    pipeline.store.save_project(project)
    pipeline.set_workflow(project_id, "film", {"staging": "three_d"})
    assert pipeline.load_project(project_id).workflow == "film"


def test_a_place_drawn_without_a_set_doesnt_come_to_wait_for_one(pipeline, project_id, kit, scene):
    """Most shots are at it once the other place's set is turned off, or its shots are taken out."""
    produce(pipeline, project_id, scene)
    script = pipeline.script(project_id, scene)
    pipeline.edit_script(project_id, scene, script.model_copy(update={"shots": script.shots[3:]}))
    assert staging_rows(pipeline, project_id, scene) == {"inn": ("skipped", NO_SET, {"needed": False})}
    assert states(pipeline, project_id, scene)["keyframe", "shot_04"] == "done"

    pipeline.edit_script(project_id, scene, script)
    pipeline.set_asset_settings(project_id, "location", "town", {"needed": False}, step="set")
    assert staging_rows(pipeline, project_id, scene) == {"inn": ("skipped", NO_SET, {"needed": False})}
    assert states(pipeline, project_id, scene)["keyframe", "shot_04"] == "done"


def test_no_shot_is_called_as_a_places_outputs_are(pipeline, project_id, kit, scene):
    """A shot with this ID would have its outputs read as those of the scene's places (Target.from_slot_key)."""
    pipeline.run(project_id, scene, "script")
    script = pipeline.script(project_id, scene)
    named = script.model_copy(update={"shots": [script.shots[0].model_copy(update={"id": "location"})]})
    with pytest.raises(StepError, match="can't have the ID 'location'"):
        pipeline.edit_script(project_id, scene, named)


# Staged at each place


def set_up(pipeline, project_id, kit, **options):
    """A scene with its script, of three shots in the town and two at the inn, and both places' images and sets; nothing
    is staged or drawn."""
    pipeline.add_location(project_id, "Inn", "A low room", location_id="inn")
    scene = staged_project(pipeline, project_id, kit, more=[
        shot("Ada comes in", characters=["ada"], location="inn"),
        shot("Ada and Hero at the fire", characters=["ada", "hero"], location="inn"),
    ], **options)
    pipeline.run(project_id, scene, "script")
    make_references(pipeline, project_id, scene)
    pipeline.generate_asset(project_id, "location", "inn")
    pipeline.edit_set(project_id, "inn", Set.model_validate(_SET | {"look": "a low room by the sea"}))
    return scene


@pytest.fixture
def at_both(pipeline, project_id, kit):
    """A finished scene, staged at the town and at the inn."""
    scene = set_up(pipeline, project_id, kit)
    produce(pipeline, project_id, scene)
    return scene


@pytest.fixture
def at_the_inn(pipeline, project_id, kit, scene):
    """A finished scene staged in the town, whose inn has a set made since its one shot there was drawn."""
    produce(pipeline, project_id, scene)
    pipeline.generate_asset(project_id, "location", "inn", step="set")
    return scene


def staging_rows(pipeline, project_id, scene):
    """What the status says of the scene's stagings, by place: each one's state, why, and whether it's staged there."""
    return {each.target.location: (each.state, each.message, each.settings)
            for each in pipeline.status(project_id, scene) if each.step == "staging"}


def stagings_asked(kit) -> list[str]:
    return [prompt for prompt in kit.calls_of(ModelType.TEXT) if prompt.startswith(STAGING_PROMPT_OPENING)]


def of_place(pipeline, project_id, scene, place, shots):
    """The outputs of a place and its shots, by step and what each is of: its state and its take in use."""
    return {(each.step, each.target): (each.state, each.selected) for each in pipeline.status(project_id, scene)
            if each.target.location == place or each.target.shot in shots}


def turn(pipeline, project_id, scene, on, place="inn"):
    pipeline.set_settings(project_id, scene, "staging", {"needed": on}, location=place)


def needs_work(pipeline, project_id, scene):
    """The steps of each shot's outputs, and the place's of each staging, that need work."""
    return {(step, of) for (step, of), state in states(pipeline, project_id, scene).items()
            if state not in ("done", "skipped")}


def test_a_scene_is_staged_at_each_place_with_a_set(pipeline, project_id, kit, at_both):
    [town, inn] = stagings_asked(kit)
    for prompt, place, shots, look in ((town, "town", IN_TOWN, _SET["look"]),
                                       (inn, "inn", AT_THE_INN, "a low room by the sea")):
        assert f"(ID '{place}')" in prompt
        assert json.loads(prompt.split(SET_HEADING)[1].strip().split("\n")[0])["look"] == look
        assert [each["id"] for each in json.loads(
            prompt.split(SHOTS_HEADING)[1].split("\n\nWrite:")[0])] == list(shots)
        for shot_id in shots:
            [take] = pipeline.slot(project_id, at_both, "keyframe", shot=shot_id).takes
            made_from = {each.output for each in take.inputs}
            assert {each for each in made_from if each.startswith("set/")} == {f"set/location/{place}"}
            assert f"plate/{shot_id}" in made_from
    assert staging_rows(pipeline, project_id, at_both) == {
        "town": ("done", None, {"needed": True}), "inn": ("done", None, {"needed": True})}
    assert needs_work(pipeline, project_id, at_both) == set()
    now = states(pipeline, project_id, at_both, "set")
    assert now == {("set", "town"): "done", ("set", "inn"): "done"}
    # Each shot is seen in its own place, where its own staging has everyone.
    assert pipeline.staging_of(project_id, at_both, "inn").shots.keys() == set(AT_THE_INN)
    for shot_id in (*IN_TOWN, *AT_THE_INN):
        assert pipeline.shot_view(project_id, at_both, shot_id)


def test_a_place_without_a_set_is_drawn_beside_a_staged_one(pipeline, project_id, kit, scene):
    pipeline.run(project_id, scene, "script")
    assert staging_rows(pipeline, project_id, scene) == {
        "town": ("pending", "Town has no set yet", {"needed": True}), "inn": ("skipped", NO_SET, {"needed": False})}
    produce(pipeline, project_id, scene)

    # Only the place most shots are at waits for its set, and nothing else is made for the other.
    assert pipeline.set_of(project_id, "inn") is None
    assert needs_work(pipeline, project_id, scene) == set()
    assert staging_rows(pipeline, project_id, scene)["inn"] == ("skipped", NO_SET, {"needed": False})
    assert ("plate", "shot_04") not in states(pipeline, project_id, scene)
    [drawn] = image_calls(kit, "Ada comes in")
    assert "Location: Inn, A low room" in drawn.prompt

    # Turned on without a set, the place waits for that, which "Make the sets" then finds.
    turn(pipeline, project_id, scene, on=True)
    assert staging_rows(pipeline, project_id, scene)["inn"] == ("pending", "Inn has no set yet", {"needed": True})
    assert images_to_make(pipeline, project_id, scene, "set") == [Target.for_asset("location", "inn")]


def test_why_a_shot_has_no_plate_is_told(pipeline, project_id, kit, at_the_inn):
    with pytest.raises(ValueError, match=f"^Shot 4 has no plate: {NOT_STAGED}$"):
        pipeline.change_action(project_id, at_the_inn, "plate", 1, shot="shot_04", change="Warmer")


def test_a_place_is_turned_on_and_off(pipeline, queue, worker, project_id, kit, at_the_inn):
    before = first_takes(pipeline, project_id, at_the_inn)
    kit.calls.clear()

    turn(pipeline, project_id, at_the_inn, on=True)
    assert needs_work(pipeline, project_id, at_the_inn) == {
        ("staging", "inn"), ("plate", "shot_04"), ("keyframe", "shot_04")}
    assert staging_rows(pipeline, project_id, at_the_inn)["inn"] == ("pending", None, {"needed": True})

    turn(pipeline, project_id, at_the_inn, on=False)
    nothing_is_made_again(pipeline, queue, worker, project_id, at_the_inn, kit, before)

    turn(pipeline, project_id, at_the_inn, on=True)
    assert kit.calls == []
    produce(pipeline, project_id, at_the_inn)
    [asked] = stagings_asked(kit)
    assert "(ID 'inn')" in asked
    # A plate, Ada and the extra, and nothing of the town.
    assert len(kit.calls_of(ModelType.IMAGE)) == 3
    assert needs_work(pipeline, project_id, at_the_inn) == set()
    now = first_takes(pipeline, project_id, at_the_inn)
    in_town = {key for key in before if key[1].shot in IN_TOWN or key[1].location == "town"}
    assert {key: now[key] for key in in_town} == {key: before[key] for key in in_town}
    keyframe = pipeline.slot(project_id, at_the_inn, "keyframe", shot="shot_04")
    assert ([take.number for take in keyframe.takes], keyframe.selected) == ([1, 2], 2)


def test_a_place_turned_off_gets_its_staging_back_as_it_was(pipeline, project_id, kit, at_both):
    staging = pipeline.staging_of(project_id, at_both, "inn")
    by_hand = with_camera(staging, "shot_05", position=(3.4, 0.4, 1.5))
    pipeline.edit_staging(project_id, at_both, by_hand)
    turn(pipeline, project_id, at_both, on=False)
    assert staging_rows(pipeline, project_id, at_both)["inn"] == ("skipped", NOT_STAGED, {"needed": False})
    assert pipeline.slot(project_id, at_both, "staging", location="inn").selected is None
    # Nothing puts it out of date meanwhile.
    [off] = [each for each in pipeline.status(project_id, at_both) if each.target.location == "inn"]
    assert (off.made_from, off.waits_for) == ([], [])
    rewrite_shot(pipeline, project_id, at_both, 3, visual="Ada leaves")

    # It's in use again, though it's out of date, so a run stages only the shot that says something else.
    turn(pipeline, project_id, at_both, on=True)
    state, why, _ = staging_rows(pipeline, project_id, at_both)["inn"]
    assert (state, why) == ("stale", "Shot 4 says something else now")
    kit.calls.clear()
    pipeline.run(project_id, at_both, "staging")
    assert len(stagings_asked(kit)) == 1
    assert pipeline.staging_of(project_id, at_both, "inn").shots["shot_05"] == by_hand.shots["shot_05"]


def test_only_a_place_of_the_scene_is_turned_on(client, pipeline, project_id, kit, at_the_inn):
    pipeline.add_location(project_id, "Pier", "A pier", location_id="pier")
    path = f"/projects/{project_id}/scenes/{at_the_inn}/slots/staging/settings"

    def put(location, body):
        answered = client.put(path, params={"location": location}, json=body)
        return answered.status_code, None if answered.status_code == 204 else answered.json()["detail"]

    assert put("pier", {"needed": True}) == (400, "staging for scene 1, Pier isn't needed: No shot is drawn at Pier")
    assert put("inn", {"staged": True})[0] == 400
    assert put("inn", {"needed": True}) == (204, None)
    pipeline.set_asset_settings(project_id, "location", "inn", {"needed": False}, step="set")
    assert list(staging_rows(pipeline, project_id, at_the_inn)) == ["town"]
    assert put("inn", {"needed": True}) == (
        400, "staging for scene 1, Inn isn't needed: Inn needs no set: its shots are drawn as without staging")


@pytest.mark.parametrize("asked", ["run", "redo", "change"])
def test_a_staging_asked_for_before_its_place_was_turned_off_is_left(pipeline, project_id, kit, at_both, asked):
    """A job looks at what it makes once, as a worker takes it, and can wait for its model after that."""
    action = Action("staging", Target.for_place(at_both, "inn"))
    turn(pipeline, project_id, at_both, on=False)
    before = pipeline.slot(project_id, at_both, "staging", location="inn")
    kit.calls.clear()

    with pytest.raises(StepNotReadyError, match="isn't staged in this scene"):
        if asked == "change":
            pipeline.change_take(project_id, at_both, action, take=1, change="Ada turns round")
        else:
            pipeline.run_target(project_id, at_both, action, redo=asked == "redo")
    assert kit.calls == []
    assert pipeline.slot(project_id, at_both, "staging", location="inn") == before

    # Another take of every place's is of those it's staged at.
    assert pipeline.redo(project_id, at_both, "staging") == [Target.for_place(at_both, "town")]


# What's finished stays


def test_more_shots_elsewhere_change_nothing(pipeline, queue, worker, project_id, kit, at_the_inn):
    before = first_takes(pipeline, project_id, at_the_inn)
    script = pipeline.script(project_id, at_the_inn)
    later = [script.shots[3].model_copy(update={"id": None, "visual": f"The fire, {each}"}) for each in range(4)]
    pipeline.edit_script(project_id, at_the_inn, script.model_copy(update={"shots": [*script.shots, *later]}))

    def still_done():
        now = states(pipeline, project_id, at_the_inn)
        takes = first_takes(pipeline, project_id, at_the_inn)
        return {key for key, take in before.items() if key[1].shot is not None and key in takes
                and now[key[0], key[1].shot] in ("done", "skipped") and takes[key] == take}

    of_shots = {key for key in before if key[1].shot is not None}
    assert still_done() == of_shots
    # The town is left with one shot of its three, and the inn has five.
    script = pipeline.script(project_id, at_the_inn)
    fewer = script.model_copy(update={"shots": [script.shots[0], *script.shots[3:]]})
    pipeline.edit_script(project_id, at_the_inn, fewer)
    assert still_done() == {key for key in of_shots if key[1].shot in ("shot_01", "shot_04")}
    assert staging_rows(pipeline, project_id, at_the_inn) == {
        "town": ("done", None, {"needed": True}), "inn": ("skipped", NOT_STAGED, {"needed": False})}


def test_a_film_drawn_before_its_staged_in_3d_keeps_its_pictures(pipeline, queue, worker, project_id, kit, scene):
    pipeline.set_workflow(project_id, "film", {})
    produce(pipeline, project_id, scene)
    before = first_takes(pipeline, project_id, scene)

    pipeline.set_workflow(project_id, "film", {"staging": "three_d"})
    for place in ("town", "inn"):
        pipeline.generate_asset(project_id, "location", place)
        pipeline.generate_asset(project_id, "location", place, step="set")

    assert {state for state, *_ in staging_rows(pipeline, project_id, scene).values()} == {"skipped"}
    nothing_is_made_again(pipeline, queue, worker, project_id, scene, kit, before)


# Each puts another picture of the fourth shot in use.


def chosen(pipeline, project_id, scene):
    pipeline.select_take(project_id, scene, "keyframe", 1, shot="shot_04")


def changed(pipeline, project_id, scene):
    action = pipeline.change_action(project_id, scene, "keyframe", 1, shot="shot_04", change="Warmer")
    pipeline.change_take(project_id, scene, action, take=1, change="Warmer")


def cropped(pipeline, project_id, scene):
    pipeline.crop_take(project_id, scene, "keyframe", 1, Crop(x=0, y=0, width=0.5), shot="shot_04")


def uploaded(pipeline, project_id, scene):
    for shot_id in AT_THE_INN:
        pipeline.upload(project_id, scene, "keyframe", png(64, 36, (20, 30, 40)), shot=shot_id)


def test_a_script_written_again_leaves_where_its_scene_is_staged(pipeline, project_id, kit, scene):
    """It was drawn before its film was staged in 3D, so nobody has asked for a staging."""
    pipeline.set_workflow(project_id, "film", {})
    produce(pipeline, project_id, scene)
    pipeline.set_workflow(project_id, "film", {"staging": "three_d"})
    for place in ("town", "inn"):
        pipeline.generate_asset(project_id, "location", place, step="set")
    pipeline.set_direction(project_id, scene, "Hero leaves")
    kit.calls.clear()

    produce(pipeline, project_id, scene)

    assert image_calls(kit, "Ada comes in")
    assert stagings_asked(kit) == []
    assert {state for state, *_ in staging_rows(pipeline, project_id, scene).values()} == {"skipped"}


@pytest.mark.parametrize("use", [chosen, changed, cropped, uploaded])
def test_choosing_one_shots_picture_leaves_the_others_as_they_are(pipeline, project_id, kit, at_both, use):
    """The inn's set is turned off, its shots are drawn from the script, and then its set is turned on again."""
    pipeline.set_asset_settings(project_id, "location", "inn", {"needed": False}, step="set")
    produce(pipeline, project_id, at_both)
    pipeline.set_asset_settings(project_id, "location", "inn", {"needed": True}, step="set")
    assert staging_rows(pipeline, project_id, at_both)["inn"] == ("skipped", NOT_STAGED, {"needed": False})
    assert needs_work(pipeline, project_id, at_both) == set()

    # The first picture of the fourth shot is from the staging.
    use(pipeline, project_id, at_both)

    assert staging_rows(pipeline, project_id, at_both)["inn"] == ("skipped", NOT_STAGED, {"needed": False})
    assert ("keyframe", "shot_05") not in needs_work(pipeline, project_id, at_both)


@pytest.mark.parametrize("use", [chosen, changed, cropped, uploaded])
def test_another_picture_of_a_cropped_shot_leaves_its_place_staged(pipeline, project_id, kit, use):
    closer = [shot("Closer", characters=["ada"], location="town", match_shot=1, crop=True) for _ in AT_THE_INN]
    scene = staged_project(pipeline, project_id, kit, more=closer)
    produce(pipeline, project_id, scene)
    pipeline.redo(project_id, scene, "keyframe", "shot_04")
    produce(pipeline, project_id, scene)

    use(pipeline, project_id, scene)

    assert staging_rows(pipeline, project_id, scene) == {"town": ("done", None, {"needed": True})}
    assert not any(of in (*IN_TOWN, "town") for _, of in needs_work(pipeline, project_id, scene))


# What's done at one place leaves the other


def moves_someone(pipeline, project_id, scene):
    staging = pipeline.staging_of(project_id, scene, "inn")
    cast = [staging.cast[0].model_copy(update={"position": (3.0, 3.0)}), *staging.cast[1:]]
    pipeline.edit_staging(project_id, scene, staging.model_copy(update={"cast": cast}))


def takes_a_seat(pipeline, project_id, scene):
    staging = pipeline.staging_of(project_id, scene, "inn")
    sits = staging.cast[0].model_copy(update={"position": (3.8, 5.0), "facing": 270, "pose": "sitting",
                                              "seat_height": 0.45})
    pipeline.edit_staging(project_id, scene, staging.model_copy(update={"cast": [sits, *staging.cast[1:]]}))
    set_ = pipeline.set_of(project_id, "inn")
    shapes = [each for each in set_.shapes if each.name != "bench, right"]
    pipeline.edit_set(project_id, "inn", set_.model_copy(update={"shapes": shapes}))


def says_something_else(pipeline, project_id, scene):
    rewrite_shot(pipeline, project_id, scene, 3, visual="Ada leaves")


def pins_a_seed(pipeline, project_id, scene):
    pipeline.store.add_model(Model("kit", "kit-text-seeded", ModelType.TEXT, supports_seed=True))
    pipeline.set_model(project_id, "staging", "kit", "kit-text-seeded")
    pipeline.set_seed(project_id, scene, "staging", 7, location="inn")


def makes_another_take(pipeline, project_id, scene):
    pipeline.redo(project_id, scene, "staging", location="inn")


def goes_back_to_an_older_one(pipeline, project_id, scene):
    moves_someone(pipeline, project_id, scene)
    produce(pipeline, project_id, scene)
    pipeline.select_take(project_id, scene, "staging", 1, location="inn")


def turns_its_set_off(pipeline, project_id, scene):
    pipeline.set_asset_settings(project_id, "location", "inn", {"needed": False}, step="set")


@pytest.mark.parametrize(("change", "undone"), [
    (moves_someone, True), (takes_a_seat, True), (says_something_else, True), (pins_a_seed, True),
    (makes_another_take, False), (goes_back_to_an_older_one, True), (turns_its_set_off, True),
])
def test_a_change_at_one_place_leaves_the_other(pipeline, project_id, kit, at_both, change, undone):
    def town():
        return of_place(pipeline, project_id, at_both, "town", IN_TOWN)

    before = town()
    assert {state for state, _ in before.values()} <= {"done", "skipped"}

    change(pipeline, project_id, at_both)
    assert town() == before
    waiting = needs_work(pipeline, project_id, at_both)
    assert any(of in (*AT_THE_INN, "inn") for _, of in waiting) == undone
    assert not any(of in (*IN_TOWN, "town") for _, of in waiting)

    produce(pipeline, project_id, at_both)
    assert town() == before
    assert needs_work(pipeline, project_id, at_both) == set()


def test_a_shot_moved_to_another_place(pipeline, project_id, kit, at_both):
    town = pipeline.staging_of(project_id, at_both, "town")
    inn = pipeline.staging_of(project_id, at_both, "inn")
    rewrite_shot(pipeline, project_id, at_both, 2, location="inn")

    # It's staged where it is now, beside those that are there, and the town goes on without it.
    rows = staging_rows(pipeline, project_id, at_both)
    assert rows["town"][0] == "done"
    assert rows["inn"][:2] == ("stale", "Shot 3 is staged now, and wasn't before")
    assert {of for _, of in needs_work(pipeline, project_id, at_both)} - {None} == {"inn", "shot_03"}
    produce(pipeline, project_id, at_both)
    assert needs_work(pipeline, project_id, at_both) == set()
    now = pipeline.staging_of(project_id, at_both, "inn")
    assert now.shots.keys() == {"shot_03", *AT_THE_INN}
    assert {each: now.shots[each] for each in AT_THE_INN} == dict(inn.shots)
    assert pipeline.staging_of(project_id, at_both, "town") == town


def test_one_places_failure_leaves_the_other(pipeline, project_id, kit):
    scene = set_up(pipeline, project_id, kit)
    answer(kit, lambda prompt: staging_for(prompt) | ({"shots": {}} if "(ID 'inn')" in prompt else {}))

    with pytest.raises(StepFailedError, match="scene 1, Inn"):
        pipeline.run(project_id, scene, "staging", location="inn")
    pipeline.run(project_id, scene, "staging", location="town")
    for step in ("plate", "keyframe"):
        for shot_id in IN_TOWN:
            pipeline.run(project_id, scene, step, shot_id)

    rows = staging_rows(pipeline, project_id, scene)
    assert (rows["town"][0], rows["inn"][0]) == ("done", "failed")
    now = states(pipeline, project_id, scene)
    assert {now["keyframe", each] for each in IN_TOWN} == {"done"}
    assert {now["keyframe", each] for each in AT_THE_INN} == {"pending"}


def test_colours_go_by_each_places_cast(pipeline, project_id, kit, at_both):
    """Hero comes first in the town's cast and second in the inn's, so he's drawn in place of another colour there."""
    people = image_calls(kit, "Image 1 is a film still in which")
    colours = {(each.prompt.split("bright ")[1].split(" dummy")[0], each.prompt.split(" dummy with ")[1].split(",")[0])
               for each in people}
    assert colours == {("blue", "Hero"), ("pink", "Ada"), ("blue", "Ada"), ("pink", "Hero")}


def test_a_run_waits_for_a_set_on_its_way(pipeline, project_id, kit, scene):
    pipeline.run(project_id, scene, "script")
    for place in ("town", "inn"):
        pipeline.generate_asset(project_id, "location", place)
    for character in ("hero", "ada"):
        pipeline.generate_asset(project_id, "character", character)
    inns_set = Action("set", Target.for_asset("location", "inn"))
    keyframe = Action("keyframe", Target.for_shot(scene, "shot_04"))

    assert keyframe in pipeline.scene_work(project_id, scene).actions
    assert keyframe not in pipeline.scene_work(project_id, scene, coming=lambda each: each == inns_set).actions

    # Once it's there, the shot is staged.
    pipeline.generate_asset(project_id, "location", "inn", step="set")
    actions = pipeline.scene_work(project_id, scene).actions
    assert Action("staging", Target.for_place(scene, "inn")) in actions
    assert keyframe not in actions


def test_a_run_doesnt_wait_for_the_set_of_a_place_thats_drawn(pipeline, project_id, kit, scene):
    """It goes on without the set, so nothing else there waits for that either."""
    produce(pipeline, project_id, scene)
    rewrite_shot(pipeline, project_id, scene, 3, visual="Ada leaves")
    work = pipeline.scene_work(project_id, scene, coming=lambda each: each.step == "set")
    assert Action("keyframe", Target.for_shot(scene, "shot_04")) in work.actions


# What's said of each place


def test_saving_one_staging_is_told_for_its_place(client, pipeline, project_id, kit, at_both):
    staging = pipeline.staging_of(project_id, at_both, "inn")
    moved = staging.model_copy(update={
        "cast": [staging.cast[0].model_copy(update={"position": (3.0, 3.0)}), *staging.cast[1:]]})
    path = f"/projects/{project_id}/scenes/{at_both}/staging"

    told = put_out_by_saving(client, project_id, at_both, moved)
    assert {("keyframe", each) for each in AT_THE_INN} <= told
    assert not any(of in IN_TOWN for _, of in told)
    # A take of the other place's isn't the one it's changed from.
    body = moved.model_dump(mode="json")
    pipeline.redo(project_id, at_both, "staging", location="town")
    assert client.put(path, params={"take": 2}, json=body).status_code == 409
    assert lost_by_saving(pipeline, project_id, at_both, moved) >= {("keyframe", each) for each in AT_THE_INN}

    turn(pipeline, project_id, at_both, on=False)
    checked, refused = client.post(path + "/check", json=body), client.put(path, json=body)
    assert (refused.status_code, refused.json()["detail"]) == (
        400, f"Staging for scene 1, Inn isn't needed: {NOT_STAGED}")
    assert checked.json()["problems"] == [refused.json()["detail"]]


def test_what_a_set_puts_out_of_date_is_told_for_its_place(client, pipeline, project_id, kit, at_both):
    """Saving the inn's set by hand, and another take of it, concern the inn alone."""
    set_ = pipeline.set_of(project_id, "inn")
    path = f"/projects/{project_id}"

    def saving(look):
        body = set_.model_copy(update={"look": look}).model_dump(mode="json")
        answered = client.post(f"{path}/locations/inn/set/check", json=body)
        assert answered.status_code == 200, answered.json()
        return [(each["step"], each["target"]["shot"]) for each in answered.json()["out_of_date"]]

    def another_take():
        answered = client.get(f"{path}/assets/location/inn/dependents", params={"step": "set", "newest": 1})
        return {(each["step"], each["target"]["shot"] or each["target"]["asset_id"]): each["kept_by"]
                for each in answered.json()}

    told = saving("a bright room")
    assert {("plate", each) for each in AT_THE_INN} | {("keyframe", each) for each in AT_THE_INN} <= set(told)
    assert not any(of in IN_TOWN for _, of in told)
    assert {("staging", "inn"), ("plate", "shot_04"), ("video", "shot_05")} <= another_take().keys()
    assert not any(of in (*IN_TOWN, "town") for _, of in another_take())

    # The take that the inn is drawn from is the one to go back to, though newer ones have come since.
    [drawn_from] = {each.take for shot_id in AT_THE_INN for each in pipeline.slot(
        project_id, at_both, "plate", shot=shot_id).selected_take().inputs if each.output == "set/location/inn"}
    for look in ("a bright room", "a dark room"):
        pipeline.edit_set(project_id, "inn", set_.model_copy(update={"look": look}))
    assert drawn_from in another_take()["plate", "shot_04"]

    turn(pipeline, project_id, at_both, on=False)
    produce(pipeline, project_id, at_both)
    assert (saving("a bright room"), another_take()) == ([], {})


def test_costs_and_scripts_go_by_every_staged_places_set(pipeline, project_id, kit, monkeypatch):
    scene = set_up(pipeline, project_id, kit)
    sets = [Action("set", Target.for_asset("location", place)) for place in ("town", "inn")]

    assert script_status(pipeline, project_id, scene).made_before == sets
    bible = []
    estimate = estimates.project_costs
    monkeypatch.setattr(estimates, "project_costs", lambda ctx, scenes, steps, outputs, *rest: (
        bible.extend(outputs), estimate(ctx, scenes, steps, outputs, *rest))[1])
    pipeline.project_costs(project_id)
    assert [Action(step.NAME, target) for step, target in bible if step.NAME == "set"] == sets
    # A change without words fits the shots at either.
    for shots in (["shot_01"], ["shot_04"]):
        pipeline.change_action(project_id, scene, "script", 1, shots=shots)

    turn(pipeline, project_id, scene, on=False)
    assert script_status(pipeline, project_id, scene).made_before == sets[:1]
    with pytest.raises(ValueError, match="these shots have no set to be fitted to"):
        pipeline.change_action(project_id, scene, "script", 1, shots=["shot_04"])

    # The model is told the inn's set too, as it is every set, and that the shots there aren't drawn in it.
    def asked(shots=None):
        kit.calls.clear()
        script = Action("script", Target.for_scene(scene))
        pipeline.change_take(project_id, scene, script, take=1, change="", shots=shots)
        return kit.calls_of(ModelType.TEXT)[0]

    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps({"shots": []})
    left = "The shots at Inn aren't drawn in the set there, so they needn't fit it."
    assert left not in asked(["shot_01"])
    assert left in asked()


# A staging whose scene has moved


def moved_to(pipeline, project_id, scene, location):
    """Has every shot of the scene at a location, as someone edits its script."""
    script = pipeline.script(project_id, scene)
    shots = [each.model_copy(update={"location": location}) for each in script.shots]
    pipeline.edit_script(project_id, scene, script.model_copy(update={"shots": shots}))


@pytest.mark.parametrize("asked", ["run", "redo", "change"])
def test_a_staging_asked_for_before_the_scene_moved_leaves_its_place(pipeline, project_id, kit, scene, asked):
    pipeline.run(project_id, scene, "script")
    make_references(pipeline, project_id, scene)
    pipeline.generate_asset(project_id, "location", "inn", step="set")
    moved_to(pipeline, project_id, scene, "town")
    pipeline.run(project_id, scene, "staging")
    staging = pipeline.staging_of(project_id, scene)
    pipeline.edit_staging(project_id, scene, staging)
    before = pipeline.slot(project_id, scene, "staging", location="town")
    # A job looks at what it makes once, as a worker takes it, and can wait for its model after that.
    action = Action("staging", Target.for_place(scene, "town"))
    moved_to(pipeline, project_id, scene, "inn")
    kit.calls.clear()

    with pytest.raises(StepNotReadyError, match="No shot is drawn at Town"):
        if asked == "change":
            pipeline.change_take(project_id, scene, action, take=1, change="Ada turns round")
        else:
            pipeline.run_target(project_id, scene, action, redo=asked == "redo")

    assert kit.calls_of(ModelType.TEXT) == []
    assert pipeline.slot(project_id, scene, "staging", location="town") == before
    moved_to(pipeline, project_id, scene, "town")
    assert states(pipeline, project_id, scene)["staging", "town"] == "done"
