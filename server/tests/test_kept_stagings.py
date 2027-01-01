"""A staging stays when what it was made from changes, as far as it still fits, and a run changes only what doesn't
(see What goes stale, under Staging in 3D in docs/api.md): who still fits a changed set, what of a staging a run asks
the text model for again, what the server keeps of it whatever the model answers, and the plates and keyframes whose
cameras don't see a change of the set. The scene is test_staging's, staged on the kit platform."""

import json

import numpy as np
import pytest
from conftest import make_references, produce, shot, states
from sqlalchemy import update
from test_staging import EMPTY, TWO, rewrite_shot, staged_project, with_camera

from server.clients.mock_client.mock_text_client import _SET
from server.constants.ai_platforms import Model, ModelType
from server.costs.prices import Prices
from server.db.tables import TakeRow
from server.production import layers, render
from server.production.models import TakeInput
from server.production.pipeline import StepFailedError
from server.production.staging import Camera, Extra, Person, PlacedProp, Set, Shape, ShotStaging, Sign, Staging
from server.production.steps import plate_step
from server.production.steps.restaging import PLACE_HEADING, STAGED_HEADING
from server.production.steps.staging_step import SHOTS_HEADING, STAGING_PROMPT_OPENING
from server.production.still_fits import another_place, unsettled
from server.production.target import Action, Target

SHOTS = ("shot_01", "shot_02", "shot_03")
DRAWN = ("plate", "keyframe", "video")
ROOM = Set.model_validate(_SET)


@pytest.fixture(autouse=True)
def small_views(monkeypatch):
    """Views are drawn small, since only what's asked for and what's kept is looked at here."""
    monkeypatch.setattr(plate_step, "VIEW_WIDTH", 192)


def staged(pipeline, project_id, scene):
    """The scene with its script, its place's image and set, and its staging, and nothing drawn from them."""
    pipeline.run(project_id, scene, "script")
    make_references(pipeline, project_id, scene)
    pipeline.run(project_id, scene, "staging")
    return scene


@pytest.fixture
def scene(pipeline, project_id, kit):
    return staged(pipeline, project_id, staged_project(pipeline, project_id, kit))


def staging_status(pipeline, project_id, scene):
    """The status of the staging at the one place that the scene is staged at."""
    [status] = [each for each in pipeline.status(project_id, scene)
                if each.step == "staging" and each.settings["needed"]]
    return status


def says(pipeline, project_id, scene) -> tuple[str, str | None, str | None]:
    """What the status says of the staging: its state, why, and what a run changes."""
    status = staging_status(pipeline, project_id, scene)
    return status.state, status.message, status.run_changes


def stagings_asked(kit) -> list[str]:
    """The prompts the text model was asked for a staging with."""
    return [prompt for prompt in kit.calls_of(ModelType.TEXT) if prompt.startswith(STAGING_PROMPT_OPENING)]


def shots_asked(prompt) -> list[str]:
    """The shots a staging prompt asks for."""
    return [each["id"] for each in json.loads(prompt.split(SHOTS_HEADING)[1].split("\n\nWrite:")[0])]


def placed_again(prompt) -> dict:
    """Who and what a prompt for part of a staging asks to place."""
    return json.loads(prompt.split(PLACE_HEADING)[1].strip().split("\n")[0])


def changed(set_: Set, thing: str, /, **to) -> Set:
    """The set with the shape of this name changed."""
    shapes = [shape.model_copy(update=to) if shape.name == thing else shape for shape in set_.shapes]
    return set_.model_copy(update={"shapes": shapes})


def with_shape(set_: Set, **shape) -> Set:
    return set_.model_copy(update={"shapes": [*set_.shapes, Shape.model_validate({"colour": "#5a4a3a", **shape})]})


def without(set_: Set, name: str) -> Set:
    return set_.model_copy(update={"shapes": [shape for shape in set_.shapes if shape.name != name]})


def with_room(set_: Set, **size) -> Set:
    return set_.model_copy(update={"room": set_.room.model_copy(update=size)})


def move(pipeline, project_id, name, **to):
    """Change the town's set by hand: the shape of this name with other fields."""
    pipeline.edit_set(project_id, "town", changed(pipeline.set_of(project_id, "town"), name, **to))


def seat_ada(pipeline, project_id, scene):
    """Change the staging by hand: Ada sits on the bench on the right."""
    staging = pipeline.staging_of(project_id, scene)
    [hero, ada] = staging.cast
    ada = Person(character=ada.character, position=(3.8, 5.0), facing=270, pose="sitting", seat_height=0.45)
    pipeline.edit_staging(project_id, scene, staging.model_copy(update={"cast": [hero, ada]}))


def everything_else(staging: Staging) -> dict:
    """A model's reply with every number and word of a staging changed, and someone nobody asked for."""
    reply = staging.model_dump(mode="json")
    for person in [*reply["cast"], *reply["extras"]]:
        person |= {"position": [person["position"][0] - 0.5, 1.2], "facing": 45, "pose": "standing", "seat_height": 0}
    for each in reply["shots"].values():
        each["camera"]["position"][0] += 0.4
        each |= {"doing": {who: "Runs." for who in each["doing"]}, "add": "A cat"}
    reply["extras"].append({"name": "someone else", "position": [1.5, 1.5], "facing": 0, "pose": "standing"})
    return reply


def answer(kit, reply):
    """From now on, have the text model answer every staging prompt with reply, a dict or a function of the prompt."""
    write = kit.handlers[ModelType.TEXT]

    def text(prompt):
        if not prompt.startswith(STAGING_PROMPT_OPENING):
            return write(prompt)
        return json.dumps(reply(prompt) if callable(reply) else reply)

    kit.handlers[ModelType.TEXT] = text


# Who still fits a changed set

SITS = {"pose": "sitting", "seat_height": 0.45}
PEOPLE = [
    Person(character="left", position=(2.2, 5.0), facing=90, **SITS),
    # The model put them 4 cm beside their bench.
    Person(character="beside", position=(4.065, 4.6), facing=270, **SITS),
    Person(character="customer", position=(1.3, 3.0), facing=270),
    Person(character="open", position=(4.0, 2.0), facing=180),
    # The model put them in the counter.
    Person(character="within", position=(0.6, 2.0), facing=90),
]
SHELF = {"name": "tall shelf", "size": (0.8, 0.4, 2.0)}
SCREEN = {"name": "screen", "size": (1.6, 0.1, 2.0)}


@pytest.mark.parametrize(("now", "expected"), [
    (ROOM, {}),
    (changed(ROOM, "bench, left", center=(2.1, 5.0, 0.225)), {}),
    (changed(ROOM, "long counter", center=(0.8, 4.0, 0.525)), {}),
    (changed(ROOM, "bench, left", name="red bench", colour="#ff0000"), {}),
    (changed(ROOM, "bench, left", size=(0.45, 1.4, 0.49), center=(2.2, 5.0, 0.245)), {}),
    (with_room(ROOM, width=7.0, height=4.0), {}),
    (changed(ROOM, "bench, left", center=(2.2, 1.5, 0.225)), {"left": "has no seat there any more"}),
    (changed(ROOM, "bench, left", size=(0.45, 1.4, 0.6), center=(2.2, 5.0, 0.3)),
     {"left": "has no seat there any more"}),
    (without(ROOM, "bench, right"), {"beside": "has no seat there any more"}),
    # The seat they had, 4 cm beside them, is farther away.
    (changed(ROOM, "bench, right", center=(3.7, 5.0, 0.225)), {"beside": "has no seat there any more"}),
    (without(ROOM, "wooden table"), {"left": "isn't by the wooden table any more",
                                     "beside": "isn't by the wooden table any more"}),
    (changed(ROOM, "long counter", center=(5.4, 4.0, 0.525)), {"customer": "isn't by the long counter any more",
                                                               "within": "isn't by the long counter any more"}),
    # They'd be behind it now.
    (changed(ROOM, "long counter", center=(1.8, 1.5, 0.525), size=(0.6, 4.0, 1.05)),
     {"customer": "is on another side of the long counter now"}),
    (with_shape(ROOM, **SHELF, center=(4.0, 2.05, 1.0)), {"open": "is inside the tall shelf now"}),
    (with_shape(ROOM, name="wall shelf", size=(0.8, 0.8, 0.05), center=(4.0, 2.0, 1.9)), {}),
    (with_shape(ROOM, name="rug", size=(3.0, 3.0, 0.02), center=(4.0, 2.0, 0.01)), {}),
    (with_room(ROOM, width=3.9), {"beside": "is outside the room"}),
], ids=["as it was", "a bench 10 cm on", "a counter 20 cm on", "another name and colour", "a seat 4 cm higher",
        "a bigger room", "a bench moved away", "a bench 15 cm higher", "a bench taken away", "a bench 10 cm off",
        "a table taken away", "a counter across the room", "a counter round them", "a shelf where someone stands",
        "a shelf over someone", "a rug under someone", "a narrower room"])
def test_who_still_fits_a_changed_set(now, expected):
    unfit = unsettled(Staging(location="town", cast=PEOPLE), ROOM, now, {})
    assert unfit.cast == expected
    # An extra is judged as anyone is, and so is someone a shot moves, where it moves them.
    extras = [Extra(name=each.character, **each.model_dump(exclude={"character"})) for each in PEOPLE]
    moving = ShotStaging(camera=Camera(position=(3, 0.2, 1.5), look_at=(3, 6, 1)), moved=PEOPLE)
    unfit = unsettled(Staging(location="town", extras=extras, shots={"shot_01": moving, "gone": moving}), ROOM, now,
                      {"shot_01": []})
    assert unfit.extras == expected
    assert unfit.moved == ({"shot_01": expected} if expected else {})


@pytest.mark.parametrize(("x", "wider", "fits"), [
    # The counter's side is at 0.9 m. Whoever leans on it is then as good as in it; whoever stood in it does still.
    (0.98, 0.01, True), (0.98, 0.1, False), (0.8, 0.1, True),
], ids=["leaning, 1 cm", "leaning, 10 cm", "in it, 10 cm"])
def test_whoever_was_by_a_thing_was_so_only_as_far_as_they_were(x, wider, fits):
    counter = next(shape for shape in ROOM.shapes if shape.name == "long counter")
    now = changed(ROOM, "long counter", size=(0.6 + wider, *counter.size[1:]),
                  center=(0.6 + wider / 2, *counter.center[1:]))
    staging = Staging(location="town", cast=[Person(character="hero", position=(x, 3.0), facing=270)])
    assert unsettled(staging, ROOM, now, {}).cast == ({} if fits else {"hero": "is inside the long counter now"})


@pytest.mark.parametrize(("turn", "over"), [(0, False), (45, False), (-45, True)])
def test_a_turned_thing_is_where_its_turned_to(turn, over):
    now = with_shape(ROOM, **SCREEN, center=(4.5, 2.5, 1.0), turn=turn)
    staging = Staging(location="town", cast=[Person(character="hero", position=(4.0, 2.0))])
    assert unsettled(staging, ROOM, now, {}).cast == ({"hero": "is inside the screen now"} if over else {})


def test_whoever_was_by_one_chair_isnt_in_another_of_the_name():
    chair = {"name": "chair", "size": (0.4, 0.4, 0.9)}
    before = with_shape(with_shape(ROOM, **chair, center=(4.28, 2.0, 0.45)), **chair, center=(5.5, 1.0, 0.45))
    now = with_shape(with_shape(ROOM, **chair, center=(4.28, 2.0, 0.45)), **chair, center=(4.0, 2.05, 0.45))
    staging = Staging(location="town", cast=[Person(character="open", position=(4.0, 2.0))])
    assert unsettled(staging, before, now, {}).cast == {"open": "is inside the chair now"}


def test_whoever_stood_by_a_wall_is_noticed_once_its_gone():
    back = Staging(location="town", cast=[Person(character="hero", position=(2.0, 7.6))])
    assert unsettled(back, ROOM, with_room(ROOM, depth=10.0), {}).cast == {"hero": "isn't by the back wall any more"}


def test_a_set_with_most_things_gone_is_another_place():
    assert not another_place(ROOM, ROOM)
    assert not another_place(ROOM, without(without(ROOM, "lamp"), "back door"))
    # The same things where they were, called something else.
    renamed = ROOM.model_copy(update={
        "shapes": [shape.model_copy(update={"name": f"thing {place}"}) for place, shape in enumerate(ROOM.shapes)]})
    assert not another_place(ROOM, renamed)
    elsewhere = with_shape(ROOM.model_copy(update={"shapes": []}), **SHELF, center=(2, 2, 1))
    assert another_place(ROOM, elsewhere)


def test_another_place_goes_by_the_things_and_their_names():
    chairs = [Shape(name="chair", size=(0.4, 0.4, 0.9), center=(0.5 + each % 8 * 0.7, 3.4 + each // 8 * 0.8, 0.45),
                    colour="#553311") for each in range(40)]
    others = [Shape(name=name, size=(0.5, 0.5, 1.1), center=(x, 0.6, 0.55), colour="#553311")
              for name, x in (("lectern", 5.5), ("screen", 1.0))]
    hall, rows, few, empty = (ROOM.model_copy(update={"shapes": shapes})
                              for shapes in ([*chairs, *others], chairs, [*chairs[:10], *others], chairs[:10]))
    assert not another_place(hall, rows)
    # Ten of the forty chairs are left, with what stood before them, and without.
    assert not another_place(hall, few)
    assert another_place(hall, empty)
    # As many other chairs, all somewhere else, are still that hall's.
    moved = [each.model_copy(update={"center": (each.center[0], each.center[1] - 3, 0.45)}) for each in chairs]
    assert not another_place(hall, hall.model_copy(update={"shapes": moved}))


@pytest.mark.parametrize(("now", "expected"), [
    (changed(ROOM, "bench, left", center=(2.1, 5.0, 0.225)), None),
    (with_shape(ROOM, **SHELF, center=(3.4, 1.0, 1.0)), "has the tall shelf in its way now"),
    # Beside what it sees, or behind it.
    (with_shape(ROOM, **SHELF, center=(1.5, 1.0, 1.0)), None),
    (with_shape(ROOM, name="low table", size=(1.0, 1.0, 0.4), center=(3.4, 1.0, 0.2)), None),
    (with_shape(ROOM, **SHELF, center=(3.0, 0.3, 1.0)), "is inside the tall shelf now"),
    (with_room(ROOM, height=1.2), "is outside the room"),
    # Turned along what it sees, and across it.
    (with_shape(ROOM, **SCREEN, center=(3.95, 1.1, 1.0), turn=-65), None),
    (with_shape(ROOM, **SCREEN, center=(3.95, 1.1, 1.0), turn=25), "has the screen in its way now"),
], ids=["a bench moved", "a shelf between", "a shelf beside", "a low table between", "a shelf round it", "a low room",
        "a screen along it", "a screen across it"])
def test_a_camera_that_no_longer_fits(now, expected):
    camera = Camera(position=(3.0, 0.2, 1.5), look_at=(4.0, 2.4, 1.4))
    staging = Staging(location="town", cast=[Person(character="hero", position=(4.0, 2.4), facing=180)],
                      shots={"shot_01": ShotStaging(camera=camera)})
    found = unsettled(staging, ROOM, now, {"shot_01": ["hero"]})
    assert found.cameras == ({} if expected is None else {"shot_01": expected})
    # A shot of no one goes by what's on the way to what it looks at.
    assert unsettled(staging, ROOM, now, {"shot_01": []}).cameras == found.cameras


@pytest.mark.parametrize(("now", "expected"), [
    (lambda set_: set_, None),
    (lambda set_: changed(set_, "arch", center=(3.04, 0.3, 1.05)), None),
    (lambda set_: changed(set_, "arch", name="doorway", colour="#ffffff"), None),
    (lambda set_: with_shape(set_, **SCREEN, center=(3.5, 1.3, 1.0)), "has the screen in its way now"),
    # Another thing of a name that's in the way already, which stays there, or goes as this one comes.
    (lambda set_: with_shape(set_, name="arch", size=(1.0, 0.1, 2.1), center=(3.5, 1.3, 1.05)),
     "has the arch in its way now"),
    (lambda set_: with_shape(without(set_, "arch"), **SCREEN, center=(3.5, 1.3, 1.0)),
     "has the screen in its way now"),
], ids=["as it was", "moved a little", "another name", "a screen too", "another arch too", "a screen in place of it"])
def test_what_was_in_a_cameras_way_hides_nothing_new(now, expected):
    # The camera stands in an arch, so everything it sees is through that.
    before = with_shape(ROOM, name="arch", size=(1.0, 1.0, 2.1), center=(3.0, 0.3, 1.05))
    camera = Camera(position=(3.0, 0.2, 1.5), look_at=(4.0, 2.4, 1.4))
    staging = Staging(location="town", cast=[Person(character="hero", position=(4.0, 2.4), facing=180)],
                      shots={"shot_01": ShotStaging(camera=camera)})
    found = unsettled(staging, before, now(before), {"shot_01": ["hero"]}).cameras
    assert found == ({} if expected is None else {"shot_01": expected})


@pytest.mark.parametrize(("center", "now", "expected"), [
    ((3.0, 5.0, 0.905), changed(ROOM, "wooden table", center=(3.1, 5.1, 0.73)), None),
    ((3.0, 5.0, 0.905), changed(ROOM, "wooden table", center=(3.0, 2.0, 0.73)), "has nothing under it any more"),
    ((3.0, 5.0, 0.905), changed(ROOM, "wooden table", center=(3.0, 5.0, 0.93)), "has nothing under it any more"),
    ((4.5, 2.0, 0.15), changed(ROOM, "wooden table", center=(3.0, 2.0, 0.73)), None),
    ((4.5, 2.0, 0.15), with_shape(ROOM, **SHELF, center=(4.5, 2.0, 1.0)), "is inside the tall shelf now"),
    ((5.9, 2.0, 0.15), with_room(ROOM, width=5.0), "is outside the room"),
    # It hangs on the door.
    ((4.8, 7.85, 1.5), changed(ROOM, "back door", center=(1.8, 7.96, 1.05)), "isn't by the back door any more"),
], ids=["its table 14 cm on", "its table moved away", "its table higher", "on the floor", "a shelf where it stands",
        "a narrower room", "hung on a door"])
def test_a_prop_that_no_longer_fits(center, now, expected):
    staging = Staging(location="town", props=[PlacedProp(prop="radio", size=(0.4, 0.2, 0.3), center=center)])
    assert unsettled(staging, ROOM, now, {}).props == ({} if expected is None else {"radio": expected})


# What a camera sees of a change

BACK, FRONT = ({"position": (3.0, 0.3, 1.5), "look_at": (3.0, 6.0, 1.2), "vertical_fov": 45},
               {"position": (3.0, 7.0, 1.5), "look_at": (3.0, 0.0, 1.2), "vertical_fov": 45})


POSTER = Sign(name="poster", wall="back", at=(3.0, 8.0, 1.5), size=(1.0, 0.6), crop=(0, 0, 1, 1))


@pytest.mark.parametrize(("camera", "now", "alike"), [
    (BACK, changed(ROOM, "back door", center=(1.8, 7.96, 1.05)), False),
    (FRONT, changed(ROOM, "back door", center=(1.8, 7.96, 1.05)), True),
    (FRONT, changed(ROOM, "bench, left", colour="#ff0000"), False),
    (FRONT, with_shape(ROOM, **SHELF, center=(3.0, 7.8, 1.0)), True),
    (FRONT, ROOM.model_copy(update={"surfaces": ROOM.surfaces.model_copy(update={"walls": "#ffffff"})}), False),
    (FRONT, with_room(ROOM, depth=9.0), False),
    # What's told of the place, and what things are called, isn't seen.
    (BACK, changed(ROOM, "back door", name="cellar door"), True),
    (BACK, ROOM.model_copy(update={"look": "a bright room"}), True),
    # Two things in one spot: the first is drawn.
    (BACK, ROOM.model_copy(update={"shapes": [*reversed(ROOM.shapes)]}), False),
    (BACK, ROOM.model_copy(update={"signs": [POSTER]}), False),
    (FRONT, ROOM.model_copy(update={"signs": [POSTER]}), True),
], ids=["a door it sees", "a door behind it", "a bench it sees", "a shelf behind it", "the walls", "the room",
        "a name", "the look", "another order", "a sign it sees", "a sign behind it"])
def test_a_camera_that_doesnt_see_a_change_sees_the_same_picture(camera, now, alike):
    camera = Camera.model_validate(camera)
    assert render.seen_alike(ROOM, now, camera, 16 / 9) is alike
    if alike:
        before, after = (layers.empty_view(each, camera, [], {}, 192, 108) for each in (ROOM, now))
        assert np.array_equal(before, after)


# What stays


def test_a_staging_that_fits_its_changed_set_is_kept(pipeline, project_id, kit, scene):
    moved = with_camera(pipeline.staging_of(project_id, scene), "shot_02", position=(3.4, 0.4, 1.5))
    pipeline.edit_staging(project_id, scene, moved)
    produce(pipeline, project_id, scene)
    assert staging_status(pipeline, project_id, scene).made_before == []
    kit.calls.clear()

    pipeline.edit_set(project_id, "town", with_room(pipeline.set_of(project_id, "town"), width=7.0))

    status = staging_status(pipeline, project_id, scene)
    assert (status.state, status.message) == ("done", None)
    # It says which set it was made before, for whoever looks at the shots again.
    assert status.made_before == [Action("set", Target.for_asset("location", "town"))]
    assert set(states(pipeline, project_id, scene, "plate").values()) == {"stale"}
    produce(pipeline, project_id, scene)
    assert kit.calls_of(ModelType.TEXT) == []
    assert pipeline.staging_of(project_id, scene) == moved
    assert pipeline.slot(project_id, scene, "staging").selected == 2
    assert set(states(pipeline, project_id, scene).values()) <= {"done", "skipped"}


def test_a_staging_is_judged_by_the_set_it_was_made_for_however_often_it_changes(pipeline, project_id, scene):
    seat_ada(pipeline, project_id, scene)
    # Each time a little farther, and in the end from under her.
    for across in (3.7, 3.6, 3.53):
        move(pipeline, project_id, "bench, right", center=(across, 5.0, 0.225))
        assert says(pipeline, project_id, scene)[0] == "done"
    move(pipeline, project_id, "bench, right", center=(3.5, 5.0, 0.225))
    assert says(pipeline, project_id, scene)[:2] == ("stale", "Ada has no seat there any more")
    # Put back, it's as good as it was, and so is one that was changed back by choosing the take.
    pipeline.select_asset_take(project_id, "location", "town", 1, step="set")
    assert says(pipeline, project_id, scene)[0] == "done"


def test_whoever_a_run_kept_is_judged_by_the_set_they_were_placed_for(pipeline, project_id, kit, scene):
    seat_ada(pipeline, project_id, scene)
    staging = pipeline.staging_of(project_id, scene)
    # Hero stands by the counter, and still does, just, when Ada's bench goes and she's placed again.
    hero = Person(character="hero", position=(1.3, 3.0), facing=270)
    pipeline.edit_staging(project_id, scene, staging.model_copy(update={"cast": [hero, staging.cast[1]]}))
    moved = changed(pipeline.set_of(project_id, "town"), "long counter", center=(0.1, 4.0, 0.525))
    pipeline.edit_set(project_id, "town", without(moved, "bench, right"))
    assert says(pipeline, project_id, scene)[1] == "Ada has no seat there any more"
    pipeline.run(project_id, scene, "staging")
    kept = pipeline.slot(project_id, scene, "staging").takes[-1].based_on.kept
    assert {piece: each.take for piece, each in kept.items()} == {
        "cast/hero": 1, "extras/passer-by": 1, "shots/shot_03": 1}
    assert says(pipeline, project_id, scene)[0] == "done"

    # A camera moved by hand leaves Hero, and what he was placed for, as he is.
    staging = pipeline.staging_of(project_id, scene)
    pipeline.edit_staging(project_id, scene, with_camera(staging, "shot_03", position=(3.4, 0.4, 1.5)))
    kept = pipeline.slot(project_id, scene, "staging").takes[-1].based_on.kept
    assert {piece: each.take for piece, each in kept.items()} == {"cast/hero": 1, "extras/passer-by": 1}

    move(pipeline, project_id, "long counter", center=(5.4, 4.0, 0.525))
    assert says(pipeline, project_id, scene)[1] == "Hero isn't by the long counter any more"
    # What they're kept as from then on, by hand, they're judged by.
    pipeline.accept(project_id, scene, "staging")
    assert pipeline.slot(project_id, scene, "staging").takes[-1].based_on.kept == {}
    assert says(pipeline, project_id, scene)[0] == "done"


def test_a_shot_is_judged_by_the_set_someone_in_it_was_moved_in(pipeline, project_id, kit, scene):
    pipeline.edit_set(project_id, "town", with_shape(pipeline.set_of(project_id, "town"), **SHELF, center=(5, 1.5, 1)))
    staging = pipeline.staging_of(project_id, scene)
    # Hero is half hidden by the new shelf, as the person wants him, in the one shot that shows him.
    hero = staging.cast[0].model_copy(update={"position": (5.6, 2.1)})
    pipeline.edit_staging(project_id, scene, staging.model_copy(update={"cast": [hero, staging.cast[1]]}))
    kept = pipeline.slot(project_id, scene, "staging").takes[-1].based_on.kept
    assert set(kept) == {"cast/ada", "extras/passer-by", "shots/shot_02", "shots/shot_03"}

    script = pipeline.script(project_id, scene)
    pipeline.edit_script(project_id, scene, script.model_copy(update={"summary": "Another summary"}))
    assert says(pipeline, project_id, scene)[:2] == ("done", None)
    # Nor is another take of it, all of it, only a part.
    kit.calls.clear()
    pipeline.redo(project_id, scene, "staging")
    [asked] = stagings_asked(kit)
    assert STAGED_HEADING not in asked and shots_asked(asked) == list(SHOTS)


def test_a_change_in_words_keeps_what_it_leaves_as_it_was(pipeline, project_id, kit, scene):
    move(pipeline, project_id, "back door", center=(1.8, 7.96, 1.05))
    staging = pipeline.staging_of(project_id, scene).model_dump(mode="json")
    staging["cast"][0]["position"] = [1.6, 3.0]
    staging["shots"]["shot_03"]["camera"]["vertical_fov"] = 30
    write = kit.handlers[ModelType.TEXT]
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(staging)
    action = Action("staging", Target.for_place(scene, "town"))
    pipeline.change_take(project_id, scene, action, take=1, change="Hero steps left")
    kit.handlers[ModelType.TEXT] = write
    kept = pipeline.slot(project_id, scene, "staging").takes[-1].based_on.kept
    # Not Hero, nor the shot he's seen in, nor the one whose camera changed.
    assert {piece: each.take for piece, each in kept.items()} == {
        "cast/ada": 1, "extras/passer-by": 1, "shots/shot_02": 1}


def test_what_a_part_left_from_an_earlier_set_is_to_be_looked_at_again(pipeline, project_id, scene):
    seat_ada(pipeline, project_id, scene)
    set_ = changed(pipeline.set_of(project_id, "town"), "back door", center=(1.8, 7.96, 1.05))
    pipeline.edit_set(project_id, "town", without(set_, "bench, right"))
    pipeline.run(project_id, scene, "staging")
    the_set = [Action("set", Target.for_asset("location", "town"))]
    status = staging_status(pipeline, project_id, scene)
    # The third shot, Hero and the passer-by are as they were staged in the set with the door on the other side.
    assert (status.state, status.made_before) == ("done", the_set)
    # Another change by hand leaves it so, until nothing is left of what that set was for.
    staging = pipeline.staging_of(project_id, scene)
    pipeline.edit_staging(project_id, scene, with_camera(staging, "shot_02", position=(3.4, 0.4, 1.5)))
    assert staging_status(pipeline, project_id, scene).made_before == the_set
    pipeline.accept(project_id, scene, "staging")
    assert staging_status(pipeline, project_id, scene).made_before == []


def test_a_shot_taken_out_leaves_the_staging(pipeline, project_id, kit, scene):
    staging = pipeline.staging_of(project_id, scene)
    kit.calls.clear()

    script = pipeline.script(project_id, scene).model_copy(deep=True)
    del script.shots[2]
    pipeline.edit_script(project_id, scene, script)

    assert staging_status(pipeline, project_id, scene).state == "done"
    pipeline.run_all(project_id, scene)
    assert stagings_asked(kit) == []
    assert pipeline.staging_of(project_id, scene) == staging
    # What it says of the shot that's gone doesn't keep it from being saved by hand, as the cameras' page sends it.
    moved = with_camera(staging, "shot_02", position=(3.4, 0.4, 1.5))
    assert pipeline.staging_check(project_id, scene, moved)[0] == []
    pipeline.edit_staging(project_id, scene, moved)
    assert pipeline.staging_of(project_id, scene) == moved
    assert staging_status(pipeline, project_id, scene).state == "done"
    # A shot there never was is still refused.
    unknown = moved.model_copy(update={"shots": moved.shots | {"shot_99": moved.shots["shot_01"]}})
    with pytest.raises(ValueError, match="There's no shot 'shot_99' in the script"):
        pipeline.edit_staging(project_id, scene, unknown)


def test_a_shot_taken_out_and_put_back_counts_as_new(pipeline, project_id, scene):
    before = pipeline.script(project_id, scene)
    script = before.model_copy(deep=True)
    del script.shots[2]
    pipeline.edit_script(project_id, scene, script)
    staging = pipeline.staging_of(project_id, scene)
    pipeline.edit_staging(project_id, scene, with_camera(staging, "shot_02", position=(3.4, 0.4, 1.5)))
    # The staging by hand still has the third shot's camera, though it wasn't made from a script with it.
    pipeline.edit_script(project_id, scene, before)
    assert says(pipeline, project_id, scene) == (
        "stale", "Shot 3 is new",
        "A run stages Shot 3 again and leaves the rest as it is. Take 2 keeps it as you left it.")


def test_words_that_arent_a_shots_leave_it(pipeline, project_id, kit, scene):
    kit.calls.clear()
    script = pipeline.script(project_id, scene)
    pipeline.edit_script(project_id, scene, script.model_copy(update={"summary": "Another summary"}))
    pipeline.update_character(project_id, "ada", description="A tall innkeeper")
    pipeline.update_character(project_id, "hero", name="Heron")
    assert staging_status(pipeline, project_id, scene).state == "done"
    pipeline.run_all(project_id, scene)
    assert stagings_asked(kit) == []


def test_a_staging_that_doesnt_say_what_its_based_on_goes_by_its_hash(pipeline, project_id, kit, scene, db_sessions):
    with db_sessions.begin() as session:
        session.execute(update(TakeRow).values(based_on=None))
    [whole] = stagings_asked(kit)
    assert staging_status(pipeline, project_id, scene).state == "done"

    script = pipeline.script(project_id, scene)
    pipeline.edit_script(project_id, scene, script.model_copy(update={"summary": "Another summary"}))
    assert says(pipeline, project_id, scene) == (
        "stale", "What it was staged from has changed", "A run stages all of it again.")
    kit.calls.clear()
    pipeline.run(project_id, scene, "staging")

    # All of it is staged anew, with the prompt it always was.
    assert stagings_asked(kit) == [whole.replace(script.summary, "Another summary")]
    assert staging_status(pipeline, project_id, scene).state == "done"


def test_a_part_stays_when_its_own_seed_is_pinned(pipeline, project_id, kit, store):
    store.add_model(Model("kit", "kit-text-seeded", ModelType.TEXT, supports_seed=True))
    pipeline.set_model(project_id, "staging", "kit", "kit-text-seeded")
    scene = staged(pipeline, project_id, staged_project(pipeline, project_id, kit))
    seat_ada(pipeline, project_id, scene)
    rewrite_shot(pipeline, project_id, scene, 1, visual="Ada turns away")
    pipeline.run(project_id, scene, "staging")
    take = pipeline.slot(project_id, scene, "staging").takes[-1]
    assert take.source == "changed"
    pipeline.set_seed(project_id, scene, "staging", take.seed)
    assert says(pipeline, project_id, scene)[0] == "done"


def test_a_new_seed_puts_a_staging_out_of_date(pipeline, project_id, kit, store):
    store.add_model(Model("kit", "kit-text-seeded", ModelType.TEXT, supports_seed=True))
    pipeline.set_model(project_id, "staging", "kit", "kit-text-seeded")
    pipeline.set_project_seed(project_id, ModelType.TEXT, 7)
    scene = staged(pipeline, project_id, staged_project(pipeline, project_id, kit))
    move(pipeline, project_id, "bench, left", center=(2.1, 5.0, 0.225))
    assert says(pipeline, project_id, scene)[0] == "done"

    # The seed it was made with, pinned, changes nothing; another is another request, for all of it.
    pipeline.set_seed(project_id, scene, "staging", 7)
    assert says(pipeline, project_id, scene)[0] == "done"
    pipeline.set_seed(project_id, scene, "staging", 8)
    assert says(pipeline, project_id, scene) == ("stale", "Its seed has changed", "A run stages all of it again.")
    kit.calls.clear()
    pipeline.run(project_id, scene, "staging")
    [asked] = stagings_asked(kit)
    assert STAGED_HEADING not in asked and shots_asked(asked) == list(SHOTS)


def test_a_part_asked_for_again_gets_a_seed_of_its_own(pipeline, project_id, kit, store, monkeypatch):
    monkeypatch.setattr("server.production.pipeline.random.randint", lambda first, last: 11)
    store.add_model(Model("kit", "kit-text-seeded", ModelType.TEXT, supports_seed=True))
    pipeline.set_model(project_id, "staging", "kit", "kit-text-seeded")
    pipeline.set_project_seed(project_id, ModelType.TEXT, 7)
    scene = staged(pipeline, project_id, staged_project(pipeline, project_id, kit))
    seat_ada(pipeline, project_id, scene)
    rewrite_shot(pipeline, project_id, scene, 1, visual="Ada turns away")
    kit.seeds.clear()
    pipeline.run(project_id, scene, "staging")
    # The one by hand is put back in use, and its part asked for again: the same seed would only make the same take.
    pipeline.select_take(project_id, scene, "staging", 2)
    pipeline.run(project_id, scene, "staging")
    assert kit.seeds == [(ModelType.TEXT, 7), (ModelType.TEXT, 11)]
    assert [take.seed for take in pipeline.slot(project_id, scene, "staging").takes] == [7, None, 7, 11]


def test_a_place_deleted_and_added_again_isnt_the_one_it_was_staged_in(pipeline, project_id, kit, scene):
    pipeline.delete_entry(project_id, "location", "town")
    pipeline.add_location(project_id, "Town", "Another square", location_id="town")
    # Its set's first take, like the one there was, in which a staging by the take's number alone would still fit.
    make_references(pipeline, project_id, scene)
    move(pipeline, project_id, "bench, left", center=(2.1, 5.0, 0.225))
    pipeline.select_asset_take(project_id, "location", "town", 2, step="set")
    taken = pipeline.slot(project_id, scene, "staging").takes[0].based_on.takes
    assert [(each.output, each.take) for each in taken] == [("script", 1), ("set/location/town", 1)]
    assert says(pipeline, project_id, scene)[0] == "done"

    pipeline.delete_entry(project_id, "location", "town")
    pipeline.add_location(project_id, "Town", "A third square", location_id="town")
    write = kit.handlers[ModelType.TEXT]
    third = changed(ROOM, "bench, left", center=(2.0, 5.0, 0.225)).model_dump(mode="json")
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(third)
    make_references(pipeline, project_id, scene)
    kit.handlers[ModelType.TEXT] = write
    assert says(pipeline, project_id, scene)[:2] == ("stale", "What it was staged from has changed")


# What a run stages again


def test_someone_whose_seat_is_gone_is_placed_again_and_the_rest_stays(pipeline, project_id, kit, scene):
    seat_ada(pipeline, project_id, scene)
    before = pipeline.staging_of(project_id, scene)
    move(pipeline, project_id, "bench, right", center=(5.4, 1.5, 0.225))
    assert says(pipeline, project_id, scene) == (
        "stale", "Ada has no seat there any more",
        "A run places Ada again, stages Shots 1 and 2 again and leaves the rest as it is. "
        "Take 2 keeps it as you left it.")

    reply = everything_else(before)
    answer(kit, reply)
    kit.calls.clear()
    pipeline.run(project_id, scene, "staging")

    [asked] = stagings_asked(kit)
    assert (shots_asked(asked), placed_again(asked)) == (
        ["shot_01", "shot_02"], {"cast": ["ada"], "extras": [], "props": []})
    assert "Only part of it is staged again: Ada has no seat there any more." in asked
    now, written = pipeline.staging_of(project_id, scene), Staging.model_validate(reply)
    assert now.cast == [before.cast[0], written.cast[1]]
    assert now.shots == {"shot_01": written.shots["shot_01"], "shot_02": written.shots["shot_02"],
                         "shot_03": before.shots["shot_03"]}
    assert (now.extras, now.props) == (before.extras, before.props)
    assert says(pipeline, project_id, scene)[0] == "done"
    # The person had a hand in it, so it goes on counting as one another model's isn't made in place of.
    take = pipeline.slot(project_id, scene, "staging").takes[-1]
    assert (take.source, take.model) == ("changed", "kit/kit-text")
    assert take.inputs == [
        TakeInput(output="staging/location/town", take=2), TakeInput(output="set/location/town", take=2)]


def test_a_shot_that_moves_whoever_is_placed_again_keeps_its_camera(pipeline, project_id, kit, scene):
    seat_ada(pipeline, project_id, scene)
    staging = pipeline.staging_of(project_id, scene)
    up = staging.shots["shot_02"].model_copy(update={"moved": [Person(character="ada", position=(3.0, 2.0))]})
    pipeline.edit_staging(project_id, scene,
                          staging.model_copy(update={"shots": staging.shots | {"shot_02": up}}))
    pipeline.edit_set(project_id, "town", without(pipeline.set_of(project_id, "town"), "bench, right"))
    kit.calls.clear()
    pipeline.run(project_id, scene, "staging")
    [asked] = stagings_asked(kit)
    assert (shots_asked(asked), placed_again(asked)["cast"]) == (["shot_01"], ["ada"])
    assert pipeline.staging_of(project_id, scene).shots["shot_02"] == up


def test_who_a_shot_shows_counts_for_whether_its_camera_fits(pipeline, project_id, scene):
    # A shelf between the second shot's camera and where Hero stands, whom it doesn't show; the first looks past it.
    staging = pipeline.staging_of(project_id, scene)
    pipeline.edit_staging(project_id, scene, with_camera(staging, "shot_01", position=(5.0, 0.4, 1.5)))
    shelf = with_shape(pipeline.set_of(project_id, "town"), **SHELF, center=(2.4, 1.6, 1.0))
    pipeline.edit_set(project_id, "town", shelf)
    assert says(pipeline, project_id, scene)[0] == "done"
    rewrite_shot(pipeline, project_id, scene, 1, characters=["ada", "hero"])
    assert says(pipeline, project_id, scene)[1] == (
        "Shot 2 says something else now; Shot 2's camera has the tall shelf in its way now")


def test_two_of_one_prop_are_told_apart(pipeline, project_id, kit, scene):
    pipeline.add_prop(project_id, "Lantern", "An old lantern", prop_id="lantern")
    on_table, on_counter = (PlacedProp(prop="lantern", size=(0.3, 0.2, 0.3), center=center)
                            for center in ((3.0, 5.0, 0.905), (0.6, 4.0, 1.2)))
    for lanterns in ([on_table, on_counter], [on_counter, on_table]):
        staging = pipeline.staging_of(project_id, scene)
        pipeline.edit_staging(project_id, scene, staging.model_copy(update={"props": lanterns}))
        set_ = pipeline.set_of(project_id, "town")
        # Only the table's has nothing under it now.
        pipeline.edit_set(project_id, "town", changed(set_, "wooden table", center=(5.0, 2.0, 0.73)))
        assert says(pipeline, project_id, scene)[1] == "Lantern has nothing under it any more"
        moved = on_table.model_copy(update={"center": (5.0, 2.0, 0.905)})
        # The model writes the one it was asked for, or both of them.
        for written in ([moved], [on_counter, moved]):
            reply = {"location": "town", "props": [each.model_dump(mode="json") for each in written]}
            answer(kit, reply)
            kit.calls.clear()
            pipeline.run(project_id, scene, "staging")
            [asked] = stagings_asked(kit)
            assert placed_again(asked)["props"] == ["lantern"]
            assert "placed more than once, that's 'lantern' at [3.0, 5.0, 0.905]" in asked
            assert pipeline.staging_of(project_id, scene).props == [
                moved if each == on_table else each for each in lanterns]
            pipeline.select_take(project_id, scene, "staging", pipeline.slot(project_id, scene, "staging").selected - 1)
        pipeline.edit_set(project_id, "town", set_)


def test_an_extra_and_a_prop_are_placed_again_and_every_shot_is_said_to_be_drawn_with_them(
    pipeline, project_id, kit, scene
):
    pipeline.add_prop(project_id, "Radio", "An old radio", prop_id="radio")
    staging = pipeline.staging_of(project_id, scene)
    sitting = Extra(name="patron", position=(3.8, 5.0), facing=270, pose="sitting", seat_height=0.45)
    radio = PlacedProp(prop="radio", size=(0.3, 0.2, 0.3), center=(3.8, 4.5, 0.6))
    before = staging.model_copy(update={"extras": [*staging.extras, sitting], "props": [radio]})
    pipeline.edit_staging(project_id, scene, before)
    pipeline.edit_set(project_id, "town", without(pipeline.set_of(project_id, "town"), "bench, right"))
    assert says(pipeline, project_id, scene) == (
        "stale", "patron has no seat there any more; Radio has nothing under it any more",
        "A run places patron and Radio again and leaves the rest as it is. Every shot is drawn with patron and Radio, "
        "so they all go out of date. Take 2 keeps it as you left it.")

    reply = everything_else(before) | {"props": [radio.model_copy(update={"center": (3, 5, 0.9)}).model_dump()]}
    answer(kit, reply)
    kit.calls.clear()
    pipeline.run(project_id, scene, "staging")

    [asked] = stagings_asked(kit)
    assert (shots_asked(asked), placed_again(asked)) == (
        [], {"cast": [], "extras": ["patron"], "props": ["radio"]})
    now, written = pipeline.staging_of(project_id, scene), Staging.model_validate(reply)
    assert now == before.model_copy(update={"extras": [before.extras[0], written.extras[1]], "props": written.props})


def test_only_the_shot_whose_words_changed_is_staged_again(pipeline, project_id, kit, scene):
    produce(pipeline, project_id, scene)
    before = pipeline.staging_of(project_id, scene)
    rewrite_shot(pipeline, project_id, scene, 1, visual="Ada turns away")
    assert says(pipeline, project_id, scene) == (
        "stale", "Shot 2 says something else now", "A run stages Shot 2 again and leaves the rest as it is.")
    answer(kit, everything_else(before))
    kit.calls.clear()
    produce(pipeline, project_id, scene)

    [asked] = stagings_asked(kit)
    assert shots_asked(asked) == ["shot_02"] and "Ada turns away" in asked
    now = pipeline.staging_of(project_id, scene)
    assert now.shots["shot_02"].add == "A cat"
    assert now == before.model_copy(update={"shots": before.shots | {"shot_02": now.shots["shot_02"]}})
    # A plate, the extras, Ada and the finishing pass, of one shot.
    assert len(kit.calls_of(ModelType.IMAGE)) == 4
    assert [request.prompt.split("\n")[0] for request in kit.calls_of(ModelType.VIDEO)] == ["Ada turns away"]
    # One the model made all of still counts as one it made.
    assert pipeline.slot(project_id, scene, "staging").takes[-1].source == "generated"


def test_a_new_shot_gets_its_camera_and_the_others_keep_theirs(pipeline, project_id, kit, scene):
    pipeline.add_character(project_id, "Bo", "A stable boy", character_id="bo")
    before, colours = pipeline.staging_of(project_id, scene), pipeline.staging_parts(project_id, scene).shots
    script = pipeline.script(project_id, scene).model_dump(mode="json")
    script["shots"].insert(1, shot("Bo comes in", characters=["bo", "hero"], location="town"))
    pipeline.edit_script(project_id, scene, type(pipeline.script(project_id, scene)).model_validate(script))
    assert says(pipeline, project_id, scene) == (
        "stale", "Shot 2 is new",
        "A run gives Bo a place, stages Shot 2 again and leaves the rest as it is.")
    kit.calls.clear()
    pipeline.run(project_id, scene, "staging")

    [asked] = stagings_asked(kit)
    assert (shots_asked(asked), placed_again(asked)["cast"]) == (["shot_04"], ["bo"])
    now = pipeline.staging_of(project_id, scene)
    assert now.cast[:2] == before.cast and now.cast[2].character == "bo"
    assert {shot_id: now.shots[shot_id] for shot_id in SHOTS} == before.shots
    parts = pipeline.staging_parts(project_id, scene).shots
    assert {shot_id: parts[shot_id] for shot_id in SHOTS} == colours
    assert says(pipeline, project_id, scene)[0] == "done"


def test_a_script_written_again_is_staged_anew_and_says_what_is_lost(pipeline, project_id, kit, scene):
    seat_ada(pipeline, project_id, scene)
    pipeline.redo(project_id, scene, "script")
    state, _, changes = says(pipeline, project_id, scene)
    assert (state, changes) == ("stale", "A run stages all of it again, what you changed in it too. Take 2 keeps that.")
    kit.calls.clear()
    pipeline.run(project_id, scene, "staging")
    [asked] = stagings_asked(kit)
    assert STAGED_HEADING not in asked
    now = pipeline.slot(project_id, scene, "staging")
    assert (now.selected, now.takes[-1].source) == (3, "generated")
    assert pipeline.staging_of(project_id, scene).cast[1].pose == "standing"


def test_a_staging_kept_as_it_is_counts_from_there(pipeline, project_id, kit, scene):
    rewrite_shot(pipeline, project_id, scene, 1, visual="Ada turns away")
    pipeline.accept(project_id, scene, "staging")
    assert says(pipeline, project_id, scene)[0] == "done"
    rewrite_shot(pipeline, project_id, scene, 2, visual="The room, dark")
    assert says(pipeline, project_id, scene)[1] == "Shot 3 says something else now"
    kit.calls.clear()
    pipeline.run(project_id, scene, "staging")
    [asked] = stagings_asked(kit)
    assert shots_asked(asked) == ["shot_03"]


def test_one_kept_as_it_is_without_a_new_shots_camera_says_so(pipeline, project_id, scene):
    script = pipeline.script(project_id, scene).model_dump(mode="json")
    script["shots"].append(shot("Ada looks up", characters=["ada"], location="town"))
    pipeline.edit_script(project_id, scene, type(pipeline.script(project_id, scene)).model_validate(script))
    assert says(pipeline, project_id, scene)[1] == "Shot 4 is new"
    pipeline.accept(project_id, scene, "staging")
    assert says(pipeline, project_id, scene)[1] == "Shot 4 has no camera yet"


def test_one_kept_as_it_is_that_lacks_a_shot_is_asked_for_that(pipeline, project_id, scene):
    # Kept, it still has no one for the second shot to show, so it's still out of date, and says so.
    pipeline.add_character(project_id, "Bo", "A stable boy", character_id="bo")
    rewrite_shot(pipeline, project_id, scene, 1, characters=["bo"])
    pipeline.accept(project_id, scene, "staging")
    assert says(pipeline, project_id, scene) == (
        "stale", "Shot 2 isn't staged for what it says",
        "A run gives Bo a place, stages Shot 2 again and leaves the rest as it is.")


def test_another_take_is_written_whole(pipeline, project_id, kit, scene):
    # One the model made is simply made again; what a run goes over of the person's is said.
    assert says(pipeline, project_id, scene) == ("done", None, None)
    seat_ada(pipeline, project_id, scene)
    assert says(pipeline, project_id, scene) == (
        "done", None, "A run stages all of it again, what you changed in it too. Take 2 keeps that.")
    kit.calls.clear()
    pipeline.redo(project_id, scene, "staging")
    [asked] = stagings_asked(kit)
    assert STAGED_HEADING not in asked and shots_asked(asked) == list(SHOTS)
    assert pipeline.slot(project_id, scene, "staging").takes[-1].source == "generated"


@pytest.mark.parametrize(("left_out", "told"), [
    ("ada", "The model didn't place Ada"), ("shot_02", "The model didn't stage Shot 2"),
])
def test_a_model_that_leaves_someone_out_fails(pipeline, project_id, kit, scene, left_out, told):
    seat_ada(pipeline, project_id, scene)
    before = pipeline.staging_of(project_id, scene)
    move(pipeline, project_id, "bench, right", center=(5.4, 1.5, 0.225))
    _, _, changes = says(pipeline, project_id, scene)
    reply = everything_else(before)
    reply["cast"] = [each for each in reply["cast"] if each["character"] != left_out]
    reply["shots"].pop(left_out, None)
    answer(kit, reply)
    with pytest.raises(StepFailedError, match=told):
        pipeline.run(project_id, scene, "staging")
    assert pipeline.staging_of(project_id, scene) == before
    # A failure says why it failed, and what a run changes all the same.
    assert says(pipeline, project_id, scene) == ("failed", told, changes)


def test_a_set_that_is_another_place_now_is_staged_anew(pipeline, project_id, kit, scene):
    other = with_shape(pipeline.set_of(project_id, "town").model_copy(update={"shapes": []}), **SHELF, center=(1, 7, 1))
    pipeline.edit_set(project_id, "town", other)
    assert says(pipeline, project_id, scene) == (
        "stale", "Its set is another place now", "A run stages all of it again.")


# What the script takes out

RADIO = PlacedProp(prop="radio", size=(0.3, 0.2, 0.3), center=(3.0, 5.0, 0.905))
LANTERN = PlacedProp(prop="lantern", size=(0.3, 0.2, 0.3), center=(0.6, 4.0, 1.2))


@pytest.fixture
def with_radio(pipeline, project_id, scene):
    """The scene with a radio on its table, which its third shot has, and a lantern on the counter that no shot has."""
    pipeline.add_prop(project_id, "Radio", "An old radio", prop_id="radio")
    pipeline.add_prop(project_id, "Lantern", "An old lantern", prop_id="lantern")
    rewrite_shot(pipeline, project_id, scene, 2, props=["radio"])
    pipeline.run(project_id, scene, "staging")
    staging = pipeline.staging_of(project_id, scene)
    pipeline.edit_staging(project_id, scene, staging.model_copy(update={"props": [RADIO, LANTERN]}))
    return scene


def without_shot(pipeline, project_id, scene, place):
    script = pipeline.script(project_id, scene).model_copy(deep=True)
    del script.shots[place]
    pipeline.edit_script(project_id, scene, script)


def staging_cost(pipeline, project_id, scene):
    """What another take of the scene's staging costs, and the model it would call."""
    costs = pipeline.scene_costs(project_id, scene)
    [found] = [(each.per_take, each.model) for each in costs.outputs if each.step == "staging"]
    return found


TAKEN_OUT = ("Every shot is drawn with Radio, so they all go out of date. Take 3 keeps it as you left it.")


def test_a_prop_the_script_takes_out_goes_from_the_staging(pipeline, project_id, kit, with_radio):
    scene, before = with_radio, pipeline.staging_of(project_id, with_radio)
    rewrite_shot(pipeline, project_id, scene, 2, props=[])
    assert says(pipeline, project_id, scene) == (
        "stale", "Shot 3 says something else now; Radio is in no shot now",
        f"A run takes Radio out, stages Shot 3 again and leaves the rest as it is. {TAKEN_OUT}")
    answer(kit, everything_else(before))
    kit.calls.clear()
    pipeline.run(project_id, scene, "staging")
    [asked] = stagings_asked(kit)
    assert (shots_asked(asked), placed_again(asked)["props"]) == (["shot_03"], [])
    # It isn't told of a radio at all, which its reply could bring back.
    assert '"radio"' not in asked.split(STAGED_HEADING)[1].split("\n\n")[0]
    now = pipeline.staging_of(project_id, scene)
    assert now == before.model_copy(update={
        "props": [LANTERN], "shots": before.shots | {"shot_03": now.shots["shot_03"]}})
    assert says(pipeline, project_id, scene)[0] == "done"


@pytest.mark.parametrize("seed", [None, 7])
def test_taking_a_prop_out_asks_no_model(pipeline, project_id, kit, store, monkeypatch, with_radio, seed):
    scene, before = with_radio, pipeline.staging_of(project_id, with_radio)
    monkeypatch.setattr(pipeline.settings, "current_prices", lambda: Prices.parse({
        "platforms": {"kit": {"billing": "per_use"}, "mock": {"billing": "fake"}},
        "models": {name: {"input_tokens": 1, "output_tokens": 1} for name in ("kit/kit-text", "kit/kit-text-seeded")},
    }))
    if seed is not None:
        store.add_model(Model("kit", "kit-text-seeded", ModelType.TEXT, supports_seed=True))
        pipeline.set_model(project_id, "staging", "kit", "kit-text-seeded")
        pipeline.set_project_seed(project_id, ModelType.TEXT, seed)
        pipeline.accept(project_id, scene, "staging")
    assert staging_cost(pipeline, project_id, scene)[0] > 0
    without_shot(pipeline, project_id, scene, 2)

    assert says(pipeline, project_id, scene) == (
        "stale", "Radio is in no shot now",
        f"A run takes Radio out and leaves the rest as it is. No model is asked for that. {TAKEN_OUT}")
    assert staging_cost(pipeline, project_id, scene) == (0, None)
    kit.calls.clear()
    pipeline.run(project_id, scene, "staging")
    assert kit.calls == []
    assert pipeline.staging_of(project_id, scene) == before.model_copy(update={"props": [LANTERN]})
    assert says(pipeline, project_id, scene)[:2] == ("done", None)
    take = pipeline.slot(project_id, scene, "staging").takes[-1]
    assert (take.source, take.model, take.seed, take.prompt) == ("changed", None, None, "")
    assert take.inputs[0] == TakeInput(output="staging/location/town", take=3)


def test_a_prop_that_another_shot_still_has_stays(pipeline, project_id, with_radio):
    rewrite_shot(pipeline, project_id, with_radio, 1, props=["radio"])
    pipeline.run(project_id, with_radio, "staging")
    without_shot(pipeline, project_id, with_radio, 2)
    assert says(pipeline, project_id, with_radio)[0] == "done"
    # So does one that only a shot has that's cropped out of another's keyframe: that one shows it.
    rewrite_shot(pipeline, project_id, with_radio, 1, match_shot="shot_01", crop=True)
    assert says(pipeline, project_id, with_radio)[0] == "done"


def test_a_prop_of_a_shot_thats_elsewhere_now_goes_too(pipeline, project_id, with_radio):
    pipeline.add_location(project_id, "Inn", "A low room", location_id="inn")
    rewrite_shot(pipeline, project_id, with_radio, 2, location="inn")
    assert says(pipeline, project_id, with_radio)[1] == "Radio is in no shot at Town now"


def test_a_prop_taken_out_isnt_kept_by_changing_something_else(pipeline, project_id, kit, with_radio):
    scene = with_radio
    without_shot(pipeline, project_id, scene, 2)
    for _ in range(2):
        staging = pipeline.staging_of(project_id, scene)
        x = staging.shots["shot_02"].camera.position[0] + 0.1
        pipeline.edit_staging(project_id, scene, with_camera(staging, "shot_02", position=(x, 0.4, 1.5)))
        assert says(pipeline, project_id, scene)[:2] == ("stale", "Radio is in no shot now")
    # Moved itself, it's the person's own; and so it is once they keep the staging as it is.
    radio = RADIO.model_copy(update={"center": (3.1, 5.0, 0.905)})
    moved = pipeline.staging_of(project_id, scene).model_copy(update={"props": [radio, LANTERN]})
    pipeline.edit_staging(project_id, scene, moved)
    assert says(pipeline, project_id, scene)[0] == "done"
    pipeline.select_take(project_id, scene, "staging", 5)
    assert says(pipeline, project_id, scene)[1] == "Radio is in no shot now"
    pipeline.accept(project_id, scene, "staging")
    assert says(pipeline, project_id, scene)[0] == "done"
    pipeline.select_take(project_id, scene, "staging", 4)
    pipeline.run(project_id, scene, "staging")
    assert pipeline.staging_of(project_id, scene).props == [LANTERN]


def test_a_prop_deleted_from_the_project_goes_and_the_rest_stays(pipeline, project_id, kit, with_radio):
    before = pipeline.staging_of(project_id, with_radio)
    pipeline.delete_entry(project_id, "prop", "lantern")
    assert says(pipeline, project_id, with_radio)[1] == "lantern isn't in the project any more"
    kit.calls.clear()
    pipeline.run(project_id, with_radio, "staging")
    assert kit.calls == []
    assert pipeline.staging_of(project_id, with_radio) == before.model_copy(update={"props": [RADIO]})


def test_the_extras_are_written_anew_once_every_shot_is(pipeline, project_id, kit, scene):
    seat_ada(pipeline, project_id, scene)
    before = pipeline.staging_of(project_id, scene)
    reply = everything_else(before) | {"extras": []}
    answer(kit, reply)
    for place in (0, 1):
        rewrite_shot(pipeline, project_id, scene, place, visual="After closing, nobody else is there")
    # While a shot stays, so do they.
    assert says(pipeline, project_id, scene)[2] == (
        "A run stages Shots 1 and 2 again and leaves the rest as it is. Take 2 keeps it as you left it.")
    rewrite_shot(pipeline, project_id, scene, 2, visual="After closing, nobody is there")
    assert says(pipeline, project_id, scene)[2] == (
        "A run stages Shots 1, 2 and 3 again, writes its extras anew and leaves the rest as it is. "
        "Take 2 keeps it as you left it.")
    kit.calls.clear()
    pipeline.run(project_id, scene, "staging")
    [asked] = stagings_asked(kit)
    assert placed_again(asked) == {"cast": [], "props": []} and "the extras there are go" in asked
    now = pipeline.staging_of(project_id, scene)
    assert (now.extras, now.cast) == ([], before.cast)
    assert now.shots == Staging.model_validate(reply).shots
    assert says(pipeline, project_id, scene)[0] == "done"


def test_the_one_shot_of_a_scene_in_other_words_has_its_extras_written_anew(pipeline, project_id, kit):
    scene = staged(pipeline, project_id, staged_project(pipeline, project_id, kit, shots=1))
    move(pipeline, project_id, "back door", center=(1.8, 7.96, 1.05))
    rewrite_shot(pipeline, project_id, scene, 0, visual="They look up")
    assert says(pipeline, project_id, scene)[2] == (
        "A run stages Shot 1 again, writes its extras anew and leaves the rest as it is.")
    before = pipeline.staging_of(project_id, scene)
    pipeline.run(project_id, scene, "staging")
    # The model wrote the one there was, in the set there is now.
    assert pipeline.staging_of(project_id, scene).extras == before.extras
    assert set(pipeline.slot(project_id, scene, "staging").takes[-1].based_on.kept) == {"cast/hero", "cast/ada"}


def test_extras_placed_by_hand_stay_when_only_a_seat_goes(pipeline, project_id, kit, scene):
    rewrite_shot(pipeline, project_id, scene, 2, characters=["ada"])
    pipeline.run(project_id, scene, "staging")
    seat_ada(pipeline, project_id, scene)
    regulars = [Extra(name=f"regular {each}", position=(1.3, 2 + each), facing=270) for each in range(3)]
    staging = pipeline.staging_of(project_id, scene)
    pipeline.edit_staging(project_id, scene, staging.model_copy(update={"extras": regulars}))
    pipeline.edit_set(project_id, "town", without(pipeline.set_of(project_id, "town"), "bench, right"))
    # Every shot shows Ada, so each is staged again, but none says anything else.
    said = says(pipeline, project_id, scene)[2]
    assert said is not None and "stages Shots 1, 2 and 3 again" in said and "extras" not in said
    pipeline.run(project_id, scene, "staging")
    assert pipeline.staging_of(project_id, scene).extras == regulars


@pytest.fixture
def without_ada(pipeline, project_id, kit, scene):
    """The scene made with Bo in its third shot, after Ada in the cast, and Ada, on her bench, then swapped for Hero in
    the script and made again. Its cameras are where the person put them."""
    pipeline.add_character(project_id, "Bo", "A stable boy", character_id="bo")
    rewrite_shot(pipeline, project_id, scene, 2, characters=["bo"])
    pipeline.run(project_id, scene, "staging")
    seated = pipeline.staging_of(project_id, scene)
    ada = Person(character="ada", position=(3.8, 5.0), facing=270, pose="sitting", seat_height=0.45)
    seated = seated.model_copy(update={"cast": [ada if each.character == "ada" else each for each in seated.cast]})
    pipeline.edit_staging(project_id, scene, with_camera(seated, "shot_03", position=(3.4, 0.4, 1.5)))
    produce(pipeline, project_id, scene)
    for place in (0, 1):
        rewrite_shot(pipeline, project_id, scene, place, characters=["hero"])
    return scene


def test_someone_no_shot_shows_any_more_stays_in_the_cast_for_the_others_colours(
    pipeline, project_id, kit, without_ada
):
    scene, before = without_ada, pipeline.staging_of(project_id, without_ada)
    drawn = pipeline.slot(project_id, scene, "keyframe", shot="shot_03").selected
    produce(pipeline, project_id, scene)
    now = pipeline.staging_of(project_id, scene)
    assert (now.cast, now.shots["shot_03"]) == (before.cast, before.shots["shot_03"])
    assert [each.character for each in now.cast] == ["hero", "ada", "bo"]
    # Bo's keyframe, in his colour, is the one there was.
    assert pipeline.slot(project_id, scene, "keyframe", shot="shot_03").selected == drawn
    assert set(states(pipeline, project_id, scene).values()) <= {"done", "skipped"}


@pytest.mark.parametrize("gone", ["seat", "deleted", "room"])
def test_someone_no_shot_shows_is_passed_over(client, pipeline, project_id, kit, without_ada, gone):
    scene = without_ada
    produce(pipeline, project_id, scene)
    before, drawn = pipeline.staging_of(project_id, scene), states(pipeline, project_id, scene)
    set_ = pipeline.set_of(project_id, "town")
    if gone == "seat":
        pipeline.edit_set(project_id, "town", without(set_, "bench, right"))
    elif gone == "room":
        # A room that ends before her.
        pipeline.edit_set(project_id, "town", with_room(set_, depth=4.0).model_copy(update={"shapes": set_.shapes}))
    else:
        pipeline.delete_entry(project_id, "character", "ada")
        assert states(pipeline, project_id, scene) == drawn
    answer(kit, everything_else(before))
    state, message, _ = says(pipeline, project_id, scene)
    assert "Ada" not in (message or "") and (gone == "room" or state == "done")
    if gone == "room":
        # The passer-by is outside it too, and is all that's placed again.
        assert message == "passer-by is outside the room"
        return

    # It's drawn without her, and saved by hand with her in it.
    path = f"/projects/{project_id}/scenes/{scene}"
    assert client.get(f"{path}/staging/parts").status_code == 200
    assert client.get(f"{path}/shots/shot_01/view").status_code == 200
    moved = with_camera(before, "shot_02", position=(3.2, 0.5, 1.5))
    body = moved.model_dump(mode="json")
    checked = client.post(f"{path}/staging/check", json=body).json()
    assert checked["problems"] == []
    assert client.put(f"{path}/staging", json=body).status_code == 204
    assert pipeline.staging_of(project_id, scene) == moved
    # A run that stages something leaves her in it, and doesn't speak of her.
    rewrite_shot(pipeline, project_id, scene, 1, visual="Hero turns away")
    kit.calls.clear()
    pipeline.run(project_id, scene, "staging")
    [asked] = stagings_asked(kit)
    assert shots_asked(asked) == ["shot_02"] and '"ada"' not in asked.split(STAGED_HEADING)[1].split("\n\n")[0]
    now = pipeline.staging_of(project_id, scene)
    assert now == moved.model_copy(update={"shots": moved.shots | {"shot_02": now.shots["shot_02"]}})


def test_someone_no_shot_shows_isnt_drawn_from_above(pipeline, project_id, without_ada):
    produce(pipeline, project_id, without_ada)
    def view():
        return layers.decode(pipeline.set_view(project_id, "town", without_ada, size=160))

    before, staging = view(), pipeline.staging_of(project_id, without_ada)
    cast = [each for each in staging.cast if each.character != "ada"]
    assert np.array_equal(before, view())
    bare = layers.set_view(pipeline.set_of(project_id, "town"), 160, 160, staging, cast)
    assert np.array_equal(before, bare)
    assert not np.array_equal(before, layers.set_view(pipeline.set_of(project_id, "town"), 160, 160, staging))


def test_deleting_someone_leaves_the_cameras_of_the_shots_without_them(pipeline, project_id, kit, scene):
    pipeline.edit_staging(project_id, scene, with_camera(
        pipeline.staging_of(project_id, scene), "shot_03", position=(3.4, 0.4, 1.5)))
    before = pipeline.staging_of(project_id, scene)
    pipeline.delete_entry(project_id, "character", "ada")
    # The script still names her, which is its to put right, and nothing is drawn of her.
    assert says(pipeline, project_id, scene)[0] == "done"
    assert pipeline.staging_check(project_id, scene, before)[0] == []
    for place, characters in ((0, ["hero"]), (1, [])):
        rewrite_shot(pipeline, project_id, scene, place, characters=characters)
    assert says(pipeline, project_id, scene)[:2] == ("stale", "Shots 1 and 2 say something else now")
    kit.calls.clear()
    pipeline.run(project_id, scene, "staging")
    [asked] = stagings_asked(kit)
    assert shots_asked(asked) == ["shot_01", "shot_02"]
    now = pipeline.staging_of(project_id, scene)
    assert (now.cast, now.shots["shot_03"]) == (before.cast, before.shots["shot_03"])


def test_nobody_who_was_never_in_the_staging_can_be_placed_without_being_in_the_project(pipeline, project_id, scene):
    staging = pipeline.staging_of(project_id, scene)
    stranger = Person(character="nobody", position=(3.0, 3.0))
    up = staging.shots["shot_01"].model_copy(update={"moved": [stranger]})
    for each in ({"cast": [*staging.cast, stranger]}, {"shots": staging.shots | {"shot_01": up}}):
        with pytest.raises(ValueError, match="The character 'nobody' isn't in the bible"):
            pipeline.edit_staging(project_id, scene, staging.model_copy(update=each))


def test_a_shot_that_left_the_place_isnt_drawn_in_it(pipeline, project_id, scene):
    pipeline.add_location(project_id, "Inn", "A low room", location_id="inn")
    rewrite_shot(pipeline, project_id, scene, 1, location="inn")
    assert says(pipeline, project_id, scene)[0] == "done"
    # The staging still has its camera, for when it's back.
    assert set(pipeline.staging_of(project_id, scene).shots) == set(SHOTS)
    assert set(pipeline.staging_parts(project_id, scene).shots) == {"shot_01", "shot_03"}


# Plates and keyframes


def out_of_date(pipeline, project_id, scene) -> set[str]:
    """The shots with something drawn of them that isn't done."""
    now = states(pipeline, project_id, scene)
    return {shot_id for shot_id in SHOTS if {now[step, shot_id] for step in DRAWN} != {"done"}}


def test_a_plate_that_doesnt_see_a_change_stays(pipeline, project_id, kit, scene):
    # The second shot looks at the entrance, from the middle of the room.
    pipeline.edit_staging(project_id, scene, with_camera(
        pipeline.staging_of(project_id, scene), "shot_02", position=(4.0, 5.6, 1.5), look_at=(4.0, 0.0, 1.4)))
    produce(pipeline, project_id, scene)
    assert out_of_date(pipeline, project_id, scene) == set()

    move(pipeline, project_id, "back door", center=(1.8, 7.96, 1.05))
    assert out_of_date(pipeline, project_id, scene) == {"shot_01", "shot_03"}
    kit.calls.clear()
    produce(pipeline, project_id, scene)
    assert out_of_date(pipeline, project_id, scene) == set()
    assert {request.prompt.split("\n")[0] for request in kit.calls_of(ModelType.VIDEO)} == {TWO, EMPTY}

    # What every camera sees, and what every prompt says, puts them all out of date.
    set_ = pipeline.set_of(project_id, "town")
    painted = set_.model_copy(update={"surfaces": set_.surfaces.model_copy(update={"walls": "#ffffff"})})
    for each in (painted, set_.model_copy(update={"look": "a bright room"})):
        pipeline.edit_set(project_id, "town", each)
        assert out_of_date(pipeline, project_id, scene) == set(SHOTS)
        pipeline.select_asset_take(project_id, "location", "town", 2, step="set")
        assert out_of_date(pipeline, project_id, scene) == set()


# At another place


def moved_to(pipeline, project_id, scene, location):
    """Edit the script by hand: every shot at a location."""
    script = pipeline.script(project_id, scene)
    shots = [each.model_copy(update={"location": location}) for each in script.shots]
    pipeline.edit_script(project_id, scene, script.model_copy(update={"shots": shots}))


def test_a_place_keeps_its_staging_while_the_scene_is_elsewhere(pipeline, project_id, kit, scene):
    pipeline.add_location(project_id, "Inn", "A low room", location_id="inn")
    pipeline.generate_asset(project_id, "location", "inn")
    pipeline.generate_asset(project_id, "location", "inn", step="set")
    staging = pipeline.staging_of(project_id, scene)
    edited = with_camera(staging, "shot_02", position=(3.4, 0.4, 1.5))
    pipeline.edit_staging(project_id, scene, edited)

    moved_to(pipeline, project_id, scene, "inn")
    assert (staging_status(pipeline, project_id, scene).target, says(pipeline, project_id, scene)) == (
        Target.for_place(scene, "inn"), ("pending", None, None))
    kit.calls.clear()
    produce(pipeline, project_id, scene)
    assert len(stagings_asked(kit)) == 1
    assert pipeline.staging_of(project_id, scene).location == "inn"
    # The town's is there all along, with both its takes.
    assert [take.number for take in pipeline.slot(project_id, scene, "staging", location="town").takes] == [1, 2]

    moved_to(pipeline, project_id, scene, "town")
    kit.calls.clear()
    assert pipeline.slot(project_id, scene, "staging").selected == 2
    assert says(pipeline, project_id, scene)[0] == "done"
    produce(pipeline, project_id, scene)
    assert pipeline.staging_of(project_id, scene) == edited
    assert stagings_asked(kit) == []


def test_a_reply_for_another_place_is_refused(pipeline, project_id, kit, scene):
    pipeline.add_location(project_id, "Inn", "A low room", location_id="inn")
    reply = pipeline.staging_of(project_id, scene).model_dump(mode="json") | {"location": "inn"}
    answer(kit, reply)
    with pytest.raises(StepFailedError, match="doesn't fit the scene: It's to be staged at Town"):
        pipeline.redo(project_id, scene, "staging")
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(reply)
    action = pipeline.change_action(project_id, scene, "staging", 1, change="To the inn")
    with pytest.raises(StepFailedError, match="doesn't fit the scene: It's to be staged at Town"):
        pipeline.change_take(project_id, scene, action, take=1, change="To the inn")


# What saving a set would do


def test_what_saving_a_set_would_do_is_told_for_every_scene(client, pipeline, project_id, kit, monkeypatch):
    monkeypatch.setattr(pipeline.settings, "current_prices", lambda: Prices.parse({
        "platforms": {"kit": {"billing": "per_use"}, "mock": {"billing": "fake"}},
        "models": {"kit/kit-text": {"input_tokens": 0, "output_tokens": 0}, "kit/kit-image": {"images": 0.04}},
    }))
    scenes = [staged_project(pipeline, project_id, kit) for _ in range(2)]
    for each in scenes:
        staged(pipeline, project_id, each)
    seat_ada(pipeline, project_id, scenes[1])
    for each in scenes:
        for step in ("plate", "keyframe"):
            pipeline.run(project_id, each, step)
    set_ = pipeline.set_of(project_id, "town")
    before = [pipeline.load_scene(project_id, each) for each in scenes], pipeline.load_project(project_id)
    path = f"/projects/{project_id}/locations/town/set"

    def check(now):
        answered = client.post(path + "/check", json=now.model_dump(mode="json"))
        assert answered.status_code == 200, answered.json()
        return answered.json()

    assert check(set_) == {"out_of_date": [], "cost": 0.0, "unknown": 0, "currency": "USD",
                           "take": pipeline.asset_slot(project_id, "location", "town", step="set").selected}
    without_seat = changed(set_, "bench, right", center=(5.4, 1.5, 0.225))
    told = check(without_seat)

    of_scene = {number: {(each["step"], each["target"]["shot"] or each["target"]["asset_id"]): each["why"]
                         for each in told["out_of_date"] if each["target"]["scene"] == number} for number in scenes}
    drawn = {(step, shot_id): None for step in ("plate", "keyframe") for shot_id in SHOTS}
    assert of_scene == {scenes[0]: drawn,
                        scenes[1]: drawn | {("staging", "town"): "Ada has no seat there any more"}}
    # A plate is an image. The staged keyframes make a call for the extras, and one for each of their people.
    assert (told["cost"], told["unknown"]) == (pytest.approx(2 * (3 * 0.04 + 0.04 * (3 + 2 + 1))), 0)
    # Asking saves nothing.
    assert ([pipeline.load_scene(project_id, each) for each in scenes], pipeline.load_project(project_id)) == before

    assert client.put(path, json=without_seat.model_dump(mode="json")).status_code == 204
    for number in scenes:
        now = states(pipeline, project_id, number)
        assert {key for key, state in now.items() if state == "stale"} == set(of_scene[number])
    [status] = [each for each in client.get(f"/projects/{project_id}/scenes/{scenes[1]}/status").json()
                if each["step"] == "staging"]
    assert status["message"] == "Ada has no seat there any more"
    assert status["run_changes"] == ("A run places Ada again, stages Shots 1 and 2 again and leaves the rest as it is. "
                                     "Take 2 keeps it as you left it.")


def test_what_saving_a_set_would_do_is_asked_only_where_there_is_one(client, pipeline, project_id):
    path, body = f"/projects/{project_id}/locations/town/set/check", ROOM.model_dump(mode="json")
    assert client.post(path, json=body).status_code == 400
    pipeline.set_workflow(project_id, "film", {"staging": "three_d"})
    assert client.post(path, json=body).json()["detail"] == "No location 'town' in the bible"
    pipeline.add_location(project_id, "Town", "A square", location_id="town")
    # Without a set there's nothing made from one.
    answered = client.post(path, json=body).json()
    assert (answered["out_of_date"], answered["take"]) == ([], None)


def test_a_set_is_saved_only_over_the_take_it_was_changed_from(client, pipeline, project_id, scene):
    path = f"/projects/{project_id}/locations/town/set"
    set_ = pipeline.set_of(project_id, "town")
    wider, deeper = (with_room(set_, **size).model_dump(mode="json") for size in ({"width": 7.0}, {"depth": 9.0}))
    assert client.post(path + "/check", json=wider).json()["take"] == 1
    assert client.put(path, params={"take": 1}, json=wider).status_code == 204

    # Another tab, which still has the first.
    refused = client.put(path, params={"take": 1}, json=deeper)
    assert (refused.status_code, refused.json()["detail"]) == (
        409, "Nothing was saved: Town's set is take 2 now, and this was changed from take 1")
    assert client.post(path + "/check", json=deeper).json()["take"] == 2
    assert pipeline.set_of(project_id, "town").room.width == 7.0
    assert client.put(path, params={"take": 2}, json=deeper).status_code == 204
    # Without saying which, it's saved over whichever is in use.
    assert client.put(path, json=wider).status_code == 204
    assert pipeline.asset_slot(project_id, "location", "town", step="set").selected == 4

    # One that's turned off has no take in use, so there's nothing to go on from.
    pipeline.set_asset_settings(project_id, "location", "town", {"needed": False}, step="set")
    assert (client.get(path).json(), client.get(path + "/parts").status_code) == (None, 409)
    refused = client.put(path, params={"take": 4}, json=deeper)
    assert (refused.status_code, refused.json()["detail"]) == (
        409, "Nothing was saved: Town has no set now, and this was changed from take 4")


def test_the_newest_takes_alone_can_be_asked_what_they_keep(client, pipeline, project_id, scene):
    for width in (7.0, 8.0, 9.0):
        pipeline.edit_set(project_id, "town", with_room(pipeline.set_of(project_id, "town"), width=width))
    # Back to the one the staging was made in, which goes on fitting each of the others.
    pipeline.select_asset_take(project_id, "location", "town", 1, step="set")
    path = f"/projects/{project_id}/assets/location/town/dependents"
    for asked, kept in (({}, [2, 3, 4]), ({"newest": 2}, [3, 4]), ({"newest": 0}, []), ({"newest": 9}, [2, 3, 4])):
        [staging] = client.get(path, params={"step": "set", **asked}).json()
        assert (staging["step"], staging["kept_by"]) == ("staging", kept)
    assert client.get(path, params={"step": "set", "newest": -1}).status_code == 422

    # The one that what's in use was made from is asked too, however old, since it's the one to go back to.
    pipeline.select_asset_take(project_id, "location", "town", 4, step="set")
    [staging] = client.get(path, params={"step": "set", "newest": 1}).json()
    assert staging["kept_by"] == [1, 3]
    # So it is for one changed by hand, which no model was given anything for.
    pipeline.select_asset_take(project_id, "location", "town", 1, step="set")
    pipeline.edit_staging(project_id, scene, with_camera(
        pipeline.staging_of(project_id, scene), "shot_03", position=(3.4, 0.4, 1.5)))
    pipeline.select_asset_take(project_id, "location", "town", 4, step="set")
    [staging] = client.get(path, params={"step": "set", "newest": 1}).json()
    assert staging["kept_by"] == [1, 3]


def test_as_many_of_the_takes_that_most_was_made_from_are_asked_as_of_the_newest(pipeline, project_id, kit, scene):
    def drawn_in(width, shot_id):
        """A take of the set so wide, with this shot's plate made in it."""
        pipeline.edit_set(project_id, "town", with_room(pipeline.set_of(project_id, "town"), width=width))
        pipeline.redo(project_id, scene, "plate", shot_id)

    pipeline.run(project_id, scene, "plate")
    drawn_in(7.0, "shot_01")
    for width in (8.0, 9.0, 10.0):
        pipeline.edit_set(project_id, "town", with_room(pipeline.set_of(project_id, "town"), width=width))

    def keeps(newest):
        return {number for each in pipeline.asset_dependents(
            project_id, "location", "town", step="set", newest=newest) for number in each.kept_by}

    # The staging and two of the plates were made from the first, and one plate from the second.
    assert (keeps(1), keeps(2), keeps(0)) == ({1, 4}, {1, 2, 3, 4}, set())


def test_a_set_changed_by_hand_says_what_making_it_again_loses(pipeline, project_id, kit, scene):
    def told():
        [status] = [each for each in pipeline.status(project_id, scene) if each.step == "set"]
        return status.state, status.run_changes

    # Another take of one the model made is only that.
    assert told() == ("done", None)
    move(pipeline, project_id, "lamp", center=(3.0, 3.0, 2.6))
    lost = "Making it again loses what you changed in it; take 2 keeps that."
    assert told() == ("done", lost)
    pipeline.update_location(project_id, "town", description="A square after rain")
    assert told() == (
        "stale", f'{lost} To keep it in use, which costs nothing, press "Keep as it is" in its takes.')
    pipeline.accept_asset(project_id, "location", "town", step="set")
    assert told() == ("done", lost)


def test_a_staging_thats_out_of_date_is_told_when_saving_a_set_has_more_of_it_staged_again(
    pipeline, project_id, scene
):
    seat_ada(pipeline, project_id, scene)
    for step in ("plate", "keyframe"):
        pipeline.run(project_id, scene, step)
    rewrite_shot(pipeline, project_id, scene, 2, visual="The room, dark")
    set_ = pipeline.set_of(project_id, "town")

    def told(now):
        return {(each.step, each.target.shot): each.why
                for each in pipeline.set_check(project_id, "town", now).out_of_date}

    # Nothing more of it, so only what sees the door is listed.
    assert ("staging", None) not in told(changed(set_, "back door", center=(1.8, 7.96, 1.05)))
    gone = told(without(set_, "bench, right"))
    both = "Shot 3 says something else now; Ada has no seat there any more"
    assert gone["staging", None] == both
    assert {shot_id for step, shot_id in gone if step == "keyframe"} == set(SHOTS)
    assert says(pipeline, project_id, scene)[1] == "Shot 3 says something else now"
    pipeline.edit_set(project_id, "town", without(set_, "bench, right"))
    assert says(pipeline, project_id, scene)[1] == both
    # Out of date for that already, another set without the bench changes nothing of it.
    assert ("staging", None) not in told(without(without(set_, "bench, right"), "lamp"))


def test_a_price_known_in_part_counts_as_unknown(pipeline, project_id, monkeypatch, scene):
    seat_ada(pipeline, project_id, scene)
    without_seat = without(pipeline.set_of(project_id, "town"), "bench, right")
    for output_price, unknown in ((1, 1), (0, 0)):
        monkeypatch.setattr(pipeline.settings, "current_prices", lambda price=output_price: Prices.parse({
            "platforms": {"kit": {"billing": "per_use"}, "mock": {"billing": "fake"}},
            "models": {"kit/kit-text": {"input_tokens": 1, "output_tokens": price}},
        }))
        # How long the model's reply is isn't known before there's been one, which matters where it costs something.
        found = pipeline.set_check(project_id, "town", without_seat)
        assert [each.step for each in found.out_of_date] == ["staging"]
        assert (found.cost > 0, found.unknown) == (True, unknown)


def test_a_prop_that_only_a_cropped_shot_had_goes_too(pipeline, project_id, kit, with_radio):
    scene = with_radio
    rewrite_shot(pipeline, project_id, scene, 2, match_shot="shot_01", crop=True, characters=["ada"])
    # The staging is based on the script that has it cropped from here on.
    rewrite_shot(pipeline, project_id, scene, 1, visual="Ada turns away")
    pipeline.run(project_id, scene, "staging")
    assert says(pipeline, project_id, scene)[0] == "done"
    rewrite_shot(pipeline, project_id, scene, 2, props=[])
    assert says(pipeline, project_id, scene)[1] == "Radio is in no shot now"
    pipeline.run(project_id, scene, "staging")
    assert pipeline.staging_of(project_id, scene).props == [LANTERN]


def test_a_prop_taken_out_isnt_kept_by_changing_a_staging_that_was_to_be_made_anew(
    pipeline, project_id, kit, with_radio
):
    scene = with_radio
    without_shot(pipeline, project_id, scene, 2)
    set_ = pipeline.set_of(project_id, "town")
    desk = Shape(name="desk", size=(1, 1, 0.755), center=(3.0, 5.0, 0.3775), colour="#777777")
    pipeline.edit_set(project_id, "town", set_.model_copy(update={"shapes": [desk]}))
    assert says(pipeline, project_id, scene)[1] == "Its set is another place now"
    staging = pipeline.staging_of(project_id, scene)
    pipeline.edit_staging(project_id, scene, with_camera(staging, "shot_02", position=(3.3, 0.4, 1.5)))
    assert says(pipeline, project_id, scene)[:2] == ("stale", "Radio is in no shot now")


@pytest.mark.parametrize("name, size, center, larger", [
    ("stage", (5.0, 1.6, 0.4), (3.0, 2.8, 0.2), (5.0, 2.0, 0.4)),
    ("lift cabin", (5.0, 1.6, 2.4), (3.0, 2.8, 1.2), (5.0, 2.2, 2.4)),
])
def test_whoever_is_on_or_in_a_thing_stays_however_large_its_made(
    pipeline, project_id, scene, name, size, center, larger
):
    set_ = with_shape(pipeline.set_of(project_id, "town"), name=name, size=size, center=center)
    pipeline.edit_set(project_id, "town", set_)
    pipeline.accept(project_id, scene, "staging")
    pipeline.edit_set(project_id, "town", changed(set_, name, size=larger))
    assert says(pipeline, project_id, scene)[0] == "done"


def test_a_counter_cleared_of_its_bottles_is_the_same_place(pipeline, project_id, scene):
    set_ = pipeline.set_of(project_id, "town")
    for each in range(20):
        set_ = with_shape(set_, name="bottle", size=(0.08, 0.08, 0.3), center=(0.45, 1.8 + each * 0.2, 1.2))
    pipeline.edit_set(project_id, "town", set_)
    pipeline.accept(project_id, scene, "staging")
    pipeline.edit_set(project_id, "town", without(set_, "bottle"))
    assert says(pipeline, project_id, scene)[0] == "done"


def test_a_check_of_a_set_prices_the_staging_as_it_would_be_made_then(pipeline, project_id, with_radio):
    scene = with_radio
    seat_ada(pipeline, project_id, scene)
    without_shot(pipeline, project_id, scene, 2)
    # Taking the radio out asks no model; placing Ada, whose bench the set would lose, does.
    set_ = without(pipeline.set_of(project_id, "town"), "bench, right")
    check = pipeline.set_check(project_id, "town", set_)
    assert "staging" in [each.step for each in check.out_of_date]
    assert check.unknown == len(check.out_of_date)


def test_a_staging_to_be_made_anew_isnt_told_of_a_set_that_would_have_less_of_it_made(pipeline, project_id, scene):
    set_ = pipeline.set_of(project_id, "town")
    desk = Shape(name="desk", size=(1, 1, 0.755), center=(3.0, 5.0, 0.3775), colour="#777777")
    pipeline.edit_set(project_id, "town", set_.model_copy(update={"shapes": [desk]}))
    assert says(pipeline, project_id, scene)[1] == "Its set is another place now"
    check = pipeline.set_check(project_id, "town", without(set_, "back door"))
    assert "staging" not in [each.step for each in check.out_of_date]
