"""Staging in 3D: a location's set, a scene's staging, each staged shot's plate, and its keyframe drawn in layers (see
Staging in docs/api.md). The renderer and the layers are checked on small fixed sets and synthetic pictures; a whole
staged scene is made on the kit platform, whose text model answers as the mock does and whose image model gives back
the picture it's asked to work on, as an image model that edits keeps what it isn't asked to change."""

import dataclasses
import itertools
import json
import logging
import struct
import threading
from decimal import Decimal

import numpy as np
import pytest
from conftest import (
    ClockedWorker,
    kit_video,
    make_references,
    produce,
    rate_limited,
    script_dict,
    shot,
    states,
)
from sqlalchemy import select, update
from test_replies import logged, records  # noqa: F401 (a fixture)

from server.clients.errors import ProviderError
from server.clients.mock_client.mock_text_client import _SET, SET_PROMPT_OPENING, STAGING_PROMPT_OPENING, staging_for
from server.constants.ai_platforms import Model, ModelType
from server.db.tables import ChargeRow, TakeRow
from server.production import layers, render
from server.production.context import ModelUse, OtherModelError
from server.production.models import Project, Script
from server.production.pipeline import STEPS_BY_NAME, StepFailedError, StepPutOffError
from server.production.staging import (
    Camera,
    Person,
    PlacedProp,
    Placement,
    Room,
    Set,
    Shape,
    ShotStaging,
    Sign,
    Staging,
    check_staging,
    describe_set,
    look_picture,
    seen_from,
)
from server.production.steps import plate_step, set_step, staging_step
from server.production.steps.base_step import StepError
from server.production.target import Action, Target

# A small room with one red box in the middle, and a camera by the entrance looking at it.
ROOM = Set(room=Room(width=4, depth=6, height=3),
           shapes=[Shape(name="red box", size=(1, 1, 1), center=(2, 3, 0.5), colour="#ff0000")])
CAMERA = Camera(position=(2, 0.2, 0.5), look_at=(2, 3, 0.5), vertical_fov=40)


def red(picture: np.ndarray) -> np.ndarray:
    return (picture[..., 0] > 150) & (picture[..., 1] < 80) & (picture[..., 2] < 80)


# The renderer


def test_a_box_is_drawn_where_the_camera_sees_it():
    lens = render.Lens.through(CAMERA, 160, 90)
    picture = render.picture(render.cast(render.set_parts(ROOM), lens))
    rows, columns = np.where(red(picture))
    # Its front face is 1 m wide at 2.3 m, through a 40-degree lens 90 pixels high: about 54 pixels across (less its
    # dark edge lines), in the middle.
    assert 48 <= np.ptp(columns) + 1 <= 56
    assert abs((columns.min() + columns.max()) / 2 - 80) <= 1
    assert abs((rows.min() + rows.max()) / 2 - 45) <= 1
    # The room around it, with its edges lined.
    assert not (picture == 0).all(axis=2).any()


def test_a_turned_box_shows_two_faces():
    turned = ROOM.model_copy(update={"shapes": [ROOM.shapes[0].model_copy(update={"turn": 45})]})
    lens = render.Lens.through(CAMERA, 160, 90)

    def halves(set_):
        """How bright the box is left and right of its middle."""
        picture = render.picture(render.cast(render.set_parts(set_), lens))
        rows, columns = np.where(red(picture))
        middle = (columns.min() + columns.max()) / 2
        shade = picture[rows, columns, 0].astype(int)
        return shade[columns < middle - 2].mean(), shade[columns > middle + 2].mean()

    # Straight on, one face, evenly lit; turned, a corner between two faces lit from different sides.
    left, right = halves(ROOM)
    assert abs(left - right) < 2
    left, right = halves(turned)
    assert abs(left - right) > 20


def test_a_person_in_front_hides_the_box():
    lens = render.Lens.through(CAMERA, 160, 90)
    empty = render.cast(render.set_parts(ROOM), lens)
    person = render.cast(render.figure_parts(render.Figure("hero", Placement(position=(2, 1.5)), "#1f62ff")), lens)
    together = render.picture(render.nearest(empty, person))
    assert red(together).sum() < red(render.picture(empty)).sum()
    # The figure faces away (0 faces the back wall), so its nose isn't seen, and it stands on the floor.
    assert person.hit.any()


def test_the_set_from_above_has_the_back_wall_at_the_top():
    back = ROOM.model_copy(update={"shapes": [Shape(name="shelf", size=(4, 0.4, 2), center=(2, 5.8, 1),
                                                   colour="#ff0000")]})
    picture = layers.set_view(back, 200, 200)
    rows, _ = np.where(red(picture))
    assert rows.max() < 100


# How someone is seen, and the look picture


@pytest.mark.parametrize(("facing", "words"), [
    (180, "from the front"),
    (0, "from behind, so the back of the head shows and no face"),
    (90, "from the side, facing the right of the picture"),
    (270, "from the side, facing the left of the picture"),
    (135, "at three quarters from the front, turned towards the right of the picture"),
])
def test_how_someone_is_seen(facing, words):
    assert seen_from(CAMERA, Placement(position=(2, 3), facing=facing)) == words


def test_the_look_comes_from_a_picture_taken_far_enough_round():
    side = Camera(position=(0.2, 3, 1.5), look_at=(4, 3, 1))
    near = Camera(position=(2.5, 0.2, 1.5), look_at=(2.2, 3, 1))
    assert look_picture(CAMERA, [("near", near), ("side", side)]) == "side"
    assert look_picture(CAMERA, [("near", near)]) is None


# What a script is told of a set


def test_a_set_is_told_in_words_as_seen_from_the_entrance():
    stool = Shape(name="bar stool", kind="cylinder", size=(0.4, 0.4, 0.8), center=(3.3, 1.0, 0.4), colour="#8e1f22")
    bar = ROOM.model_copy(update={
        "shapes": [
            Shape(name="long counter", size=(0.6, 5.0, 1.05), center=(0.6, 3.0, 0.5), colour="#5f3a1e"),
            # A booth bench turned across the room, at the back.
            Shape(name="booth bench", size=(0.5, 3.0, 0.45), center=(2.0, 5.5, 0.2), turn=90, colour="#8e2a24"),
            stool, stool.model_copy(update={"center": (3.3, 1.6, 0.4)}),
            stool.model_copy(update={"center": (3.3, 3.0, 0.4)}),
        ],
        "signs": [Sign(name="beer neon", wall="right", at=(4.0, 5.2, 2.0), size=(0.9, 0.6), crop=(0, 0, 0.5, 0.5))],
    })
    assert describe_set(bar) == [
        "4 m wide, 6 m deep and 3 m high",
        "long counter: on the left, from the entrance to the back wall",
        "booth bench: across the room, at the back",
        "bar stool: 2 on the right, near the entrance; 1 on the right, halfway back",
        "beer neon (a sign): on the right wall, at the back",
    ]


def test_scripts_and_their_changes_are_told_the_set(pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    pipeline.run(project_id, scene, "script")
    # The first script is written before the place has a set.
    [first] = kit.calls_of(ModelType.TEXT)
    assert "Its set" not in first
    produce(pipeline, project_id, scene)

    kit.calls.clear()
    pipeline.redo(project_id, scene, "script")
    [again] = kit.calls_of(ModelType.TEXT)
    assert ("- town: Town, A dusty town square\n  - Its set, seen from the entrance:\n  - 6 m wide, 8 m deep and 3 m "
            "high\n") in again
    assert "  - long counter: on the left, from the entrance to the back wall\n" in again
    assert "A location listed with its set has its pictures drawn in that 3D model" in again
    # The set is context, as the bible is: a script written before it isn't out of date.
    assert states(pipeline, project_id, scene)[("script", None)] == "done"

    kit.calls.clear()
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(
        {"shots": [{"number": 3, **shot("The room, empty, the counter on the left", location="town")}]}
    )
    words = "Keep the counter where the set has it"
    action = pipeline.change_action(project_id, scene, "script", 2, change=words)
    pipeline.change_take(project_id, scene, action, take=2, change=words)
    [changed] = kit.calls_of(ModelType.TEXT)
    assert "  - long counter: on the left, from the entrance to the back wall\n" in changed


def test_a_set_turned_off_isnt_told(pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    produce(pipeline, project_id, scene)
    pipeline.set_asset_settings(project_id, "location", "town", {"needed": False}, step="set")
    kit.calls.clear()
    pipeline.redo(project_id, scene, "script")
    [again] = kit.calls_of(ModelType.TEXT)
    assert "Its set" not in again


# A script written before its place's set

FIT = ("Make the shots at a place with a set fit it: where a shot puts something on another side than that shot's "
       "camera sees it in the set, say it as the set has it, everywhere the shot says it.")
# The town's set, as a script's status names it, and as a script records being told of it.
TOWNS_SET = [Action("set", Target.for_asset("location", "town"))]
IN_WORDS = describe_set(Set.model_validate(_SET))


@pytest.fixture
def written_first(pipeline, project_id, kit):
    """A scene staged in the town, whose script was written before the town had a set, which it has now; nothing else
    is made of it."""
    return with_a_set(pipeline, project_id, staged_project(pipeline, project_id, kit))


def with_a_set(pipeline, project_id, scene):
    """The scene, once its script is written, and then its places' images and the set of the one it's staged in."""
    pipeline.run(project_id, scene, "script")
    make_references(pipeline, project_id, scene)
    return scene


def script_status(pipeline, project_id, scene):
    [status] = [each for each in pipeline.status(project_id, scene) if each.step == "script"]
    return status


def made_before(pipeline, project_id, scene):
    return script_status(pipeline, project_id, scene).made_before


def fit(pipeline, project_id, scene, kit, words="", *, take=None, shots=None) -> str:
    """Change the script in use, without words unless some are given; the text model, asked with the prompt returned,
    finds nothing to rewrite."""
    write, kit.handlers[ModelType.TEXT] = kit.handlers[ModelType.TEXT], lambda prompt: json.dumps({"shots": []})
    kit.calls.clear()
    take = take or pipeline.slot(project_id, scene, "script").selected
    action = pipeline.change_action(project_id, scene, "script", take, change=words, shots=shots)
    pipeline.change_take(project_id, scene, action, take=take, change=words, shots=shots)
    kit.handlers[ModelType.TEXT] = write
    [prompt] = kit.calls_of(ModelType.TEXT)
    return prompt


def move_counter(pipeline, project_id, across):
    """Change the town's set by hand: its counter stands across metres from the left wall of its 6."""
    set_ = Set.model_validate(_SET)
    [counter] = [shape for shape in set_.shapes if shape.name == "long counter"]
    counter.center = (across, *counter.center[1:])
    pipeline.edit_set(project_id, "town", set_)


def test_a_script_says_which_set_it_was_written_before(pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    pipeline.run(project_id, scene, "script")
    assert pipeline.script(project_id, scene).sets == {}
    assert made_before(pipeline, project_id, scene) == []

    make_references(pipeline, project_id, scene)
    status = script_status(pipeline, project_id, scene)
    assert (status.state, status.made_before) == ("done", TOWNS_SET)

    pipeline.redo(project_id, scene, "script")
    assert pipeline.script(project_id, scene).sets == {"town": IN_WORDS}
    assert made_before(pipeline, project_id, scene) == []
    # The first take is put in use again, as it was written.
    pipeline.select_take(project_id, scene, "script", 1)
    assert made_before(pipeline, project_id, scene) == TOWNS_SET


def test_a_script_that_is_out_of_date_isnt_said_to_be_before_the_set(pipeline, project_id, written_first):
    pipeline.set_direction(project_id, written_first, "At dusk")
    status = script_status(pipeline, project_id, written_first)
    # Written again, it's told the set.
    assert (status.state, status.made_before) == ("stale", [])


def test_a_change_without_words_fits_a_script_to_its_set(pipeline, project_id, kit, written_first):
    prompt = fit(pipeline, project_id, written_first, kit)

    assert f"\n{FIT}\nRewrite every shot to make it" in prompt
    assert "  - long counter: on the left, from the entrance to the back wall\n" in prompt
    # What the server keeps of the sets isn't the model's to read or write.
    assert '"sets"' not in prompt
    assert pipeline.script(project_id, written_first).sets == {"town": IN_WORDS}
    assert made_before(pipeline, project_id, written_first) == []
    # There's nothing left to change it for without words.
    with pytest.raises(ValueError, match="Describe the change to make"):
        pipeline.change_action(project_id, written_first, "script", 2)
    # The first take still needs it, whichever is in use.
    pipeline.change_action(project_id, written_first, "script", 1)


def test_a_change_without_words_applies_the_rules_and_fits_the_set(pipeline, project_id, kit, written_first):
    pipeline.set_rules(project_id, ["Ada never smiles."])
    asked = "Make the shots keep to the project's rules."
    assert f"\n{asked} {FIT}\nRewrite every shot to make it" in fit(pipeline, project_id, written_first, kit)

    # One that fits its set already is asked to keep to the rules alone, in the words it always was.
    assert f"\n{asked}\nRewrite every shot to make it" in fit(pipeline, project_id, written_first, kit)
    # What's asked for in words is asked for alone.
    told = fit(pipeline, project_id, written_first, kit, "Brighter", take=1)
    assert "\nThe change to make: Brighter\nRewrite every shot to make it" in told and FIT not in told


def test_a_change_of_some_of_the_shots_there_leaves_it_said(pipeline, project_id, kit):
    pipeline.add_location(project_id, "Inn", "A low room", location_id="inn")
    scene = with_a_set(pipeline, project_id, staged_project(
        pipeline, project_id, kit, more=[shot("Ada comes in", characters=["ada"], location="inn")]))

    fit(pipeline, project_id, scene, kit, shots=["shot_01", "shot_02", "shot_04"])
    # The third shot can still have the counter on the other side.
    assert pipeline.script(project_id, scene).sets == {}
    assert made_before(pipeline, project_id, scene) == TOWNS_SET

    fit(pipeline, project_id, scene, kit, shots=["shot_01", "shot_02", "shot_03"])
    assert pipeline.script(project_id, scene).sets == {"town": IN_WORDS}
    assert made_before(pipeline, project_id, scene) == []

    # Once the set has something elsewhere, a change of some of them keeps what the script was told before.
    move_counter(pipeline, project_id, 5.2)
    fit(pipeline, project_id, scene, kit, shots=["shot_01"])
    assert pipeline.script(project_id, scene).sets == {"town": IN_WORDS}
    assert made_before(pipeline, project_id, scene) == TOWNS_SET


def test_only_a_set_told_in_other_words_counts(pipeline, project_id, kit, written_first):
    fit(pipeline, project_id, written_first, kit)
    # Moved by 10 cm, the counter is still on the left, and so it is in a set made again as it was.
    move_counter(pipeline, project_id, 0.7)
    assert made_before(pipeline, project_id, written_first) == []

    move_counter(pipeline, project_id, 5.2)
    assert made_before(pipeline, project_id, written_first) == TOWNS_SET
    # Moved back, it's where the script was told it is.
    move_counter(pipeline, project_id, 0.6)
    assert made_before(pipeline, project_id, written_first) == []


def test_a_set_that_differs_without_moving_anything_says_nothing(pipeline, project_id, kit, written_first):
    fit(pipeline, project_id, written_first, kit)
    told = pipeline.set_of(project_id, "town")

    def said(**changes):
        pipeline.edit_set(project_id, "town", told.model_copy(update=changes, deep=True))
        return made_before(pipeline, project_id, written_first)

    first, *others = told.shapes
    corner = (told.room.width - 0.5, 0.6, 0.5)
    another = first.model_copy(update={"name": "jukebox", "center": corner, "size": (0.5, 0.5, 1)})
    assert said(room=told.room.model_copy(update={"height": told.room.height + 0.05})) == []
    assert said(shapes=[*others, first]) == []
    assert said(shapes=[first.model_copy(update={"name": "the long bar"}), *others]) == []
    # Something the script wasn't told of can be where it has something else.
    assert said(shapes=[*told.shapes, another]) == TOWNS_SET
    pipeline.edit_set(project_id, "town", told.model_copy(update={"shapes": [*told.shapes, another]}))
    fit(pipeline, project_id, written_first, kit)
    # Two that have changed places are where the other was.
    swapped = [*others, first.model_copy(update={"name": "jukebox"}), another.model_copy(update={"name": first.name})]
    assert said(shapes=swapped) == TOWNS_SET


def test_shots_that_arent_in_the_set_have_nothing_to_fit(pipeline, project_id, kit):
    pipeline.add_location(project_id, "Inn", "A low room", location_id="inn")
    scene = with_a_set(pipeline, project_id, staged_project(
        pipeline, project_id, kit, more=[shot("Ada comes in", characters=["ada"], location="inn")]))
    assert made_before(pipeline, project_id, scene) == TOWNS_SET
    with pytest.raises(ValueError, match="no rules to apply, and these shots have no set to be fitted to"):
        pipeline.change_action(project_id, scene, "script", 1, shots=["shot_04"])
    pipeline.change_action(project_id, scene, "script", 1, shots=["shot_03", "shot_04"])

    # With rules there's something to do there, which isn't fitting it.
    pipeline.set_rules(project_id, ["Ada never smiles."])
    assert FIT not in fit(pipeline, project_id, scene, kit, shots=["shot_04"])


def test_a_set_that_was_off_while_a_script_was_changed_isnt_one_it_was_told(pipeline, project_id, kit, written_first):
    fit(pipeline, project_id, written_first, kit)
    pipeline.set_asset_settings(project_id, "location", "town", {"needed": False}, step="set")
    fit(pipeline, project_id, written_first, kit, "Brighter")
    assert pipeline.script(project_id, written_first).sets == {}
    pipeline.set_asset_settings(project_id, "location", "town", {"needed": True}, step="set")
    assert made_before(pipeline, project_id, written_first) == TOWNS_SET


def test_a_change_is_told_by_the_place_of_the_take_its_made_from(pipeline, project_id, kit, written_first):
    pipeline.add_location(project_id, "Inn", "A low room", location_id="inn")
    script = pipeline.script(project_id, written_first).model_dump(mode="json")
    for each in script["shots"]:
        each["location"] = "inn"
    pipeline.edit_script(project_id, written_first, Script.model_validate(script))
    # The one in use is at a place without a set; the first was written before the town's.
    assert made_before(pipeline, project_id, written_first) == []
    assert FIT in fit(pipeline, project_id, written_first, kit, take=1)


def test_an_edit_by_hand_keeps_what_a_script_was_told(pipeline, project_id, kit, written_first):
    def edited(**fields):
        script = pipeline.script(project_id, written_first).model_dump(mode="json") | fields
        pipeline.edit_script(project_id, written_first, Script.model_validate(script))
        return pipeline.script(project_id, written_first).sets

    # Whatever's sent with it: only the server knows what a script was told.
    assert edited(summary="Edited", sets={"town": IN_WORDS}) == {}
    assert made_before(pipeline, project_id, written_first) == TOWNS_SET
    fit(pipeline, project_id, written_first, kit)
    assert edited(summary="Edited again", sets=None) == {"town": IN_WORDS}
    assert made_before(pipeline, project_id, written_first) == []


def test_a_script_first_written_by_hand_is_written_with_the_sets_there_are(pipeline, project_id, written_first):
    later = pipeline.new_scene(project_id)
    pipeline.edit_script(project_id, later, Script.model_validate(
        {"summary": "Later", "shots": [{"visual": "The counter", "location": "town"}]}))
    assert pipeline.script(project_id, later).sets == {"town": IN_WORDS}
    assert made_before(pipeline, project_id, later) == []


def test_a_script_from_before_sets_were_recorded_says_nothing(
    pipeline, project_id, kit, written_first, db_sessions
):
    assert made_before(pipeline, project_id, written_first) == TOWNS_SET
    [take] = pipeline.slot(project_id, written_first, "script").takes
    old = {key: value for key, value in take.content.items() if key != "sets"}
    with db_sessions.begin() as session:
        session.execute(update(TakeRow).where(TakeRow.content_hash == take.content_hash).values(content=old))

    assert pipeline.script(project_id, written_first).sets is None
    status = script_status(pipeline, project_id, written_first)
    assert (status.state, status.made_before) == ("done", [])
    with pytest.raises(ValueError, match="Describe the change to make"):
        pipeline.change_action(project_id, written_first, "script", 1)
    # The rules applied to it fit it too, since it may have been written before its set, and says afterwards it wasn't.
    pipeline.set_rules(project_id, ["Ada never smiles."])
    assert FIT in fit(pipeline, project_id, written_first, kit)
    assert pipeline.script(project_id, written_first).sets == {"town": IN_WORDS}
    pipeline.set_rules(project_id, [])
    pipeline.select_take(project_id, written_first, "script", 1)

    # It goes on saying nothing until every shot is written with what's told now.
    fit(pipeline, project_id, written_first, kit, "Brighter", shots=["shot_01"])
    assert pipeline.script(project_id, written_first).sets is None
    fit(pipeline, project_id, written_first, kit, "Brighter")
    assert pipeline.script(project_id, written_first).sets == {"town": IN_WORDS}


def test_a_set_turned_off_isnt_named(pipeline, project_id, kit, written_first):
    assert made_before(pipeline, project_id, written_first) == TOWNS_SET
    pipeline.set_asset_settings(project_id, "location", "town", {"needed": False}, step="set")
    assert made_before(pipeline, project_id, written_first) == []
    with pytest.raises(ValueError, match="Describe the change to make"):
        pipeline.change_action(project_id, written_first, "script", 1)

    # Written without it, and turned on again, it's a set the script wasn't told of.
    pipeline.redo(project_id, written_first, "script")
    pipeline.set_asset_settings(project_id, "location", "town", {"needed": True}, step="set")
    assert made_before(pipeline, project_id, written_first) == TOWNS_SET


def test_a_script_written_before_the_project_was_staged_is_before_its_set(pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    pipeline.set_workflow(project_id, "film", {})
    with_a_set(pipeline, project_id, scene)
    assert made_before(pipeline, project_id, scene) == []

    pipeline.set_workflow(project_id, "film", {"staging": "three_d"})
    make_references(pipeline, project_id, scene)
    assert made_before(pipeline, project_id, scene) == TOWNS_SET


def test_a_reply_cant_say_which_sets_it_was_told(pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    write = kit.handlers[ModelType.TEXT]
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(json.loads(write(prompt)) | {"sets": {"town": ["Empty"]}})
    pipeline.run(project_id, scene, "script")
    assert pipeline.script(project_id, scene).sets == {}


def test_the_api_says_a_script_was_written_before_its_set_and_fits_it(
    client, worker, pipeline, project_id, kit, written_first
):
    path = f"/projects/{project_id}/scenes/{written_first}"

    def told():
        [status] = [each for each in client.get(path + "/status").json() if each["step"] == "script"]
        return status["made_before"], client.get(path + "/script").json()["sets"]

    [named], sets = told()
    assert (named["step"], named["target"]["asset_kind"], named["target"]["asset_id"]) == ("set", "location", "town")
    assert sets == {}
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps({"shots": []})
    job = client.post(path + "/slots/script/changes", json={"take": 1})
    assert job.status_code == 202
    worker.run_once()
    assert client.get(f"/jobs/{job.json()['id']}").json()["status"] == "succeeded"
    assert told() == ([], {"town": IN_WORDS})

    # Without a set to fit, or rules, it needs words.
    pipeline.set_workflow(project_id, "film", {})
    assert client.post(path + "/slots/script/changes", json={"take": 1}).status_code == 400


# Laying a person in


def test_a_small_person_gets_a_piece_of_the_picture_around_them():
    mask = np.zeros((864, 1536), np.float32)
    mask[400:500, 1000:1040] = 1
    left, top, width, height = layers.crop_box(mask)
    assert (width, height) == (711, 400)
    assert left <= 1000 and left + width >= 1040 and top <= 400 and top + height >= 500
    mask[100:800] = 1
    assert layers.crop_box(mask) == (0, 0, 1536, 864)


def test_only_the_area_around_the_person_is_kept():
    before = np.full((90, 160, 3), 100, np.uint8)
    after = before.copy()
    mask = np.zeros((90, 160), np.float32)
    mask[30:60, 70:90] = 1
    after[25:65, 65:95] = 200
    # A change far from them, which isn't theirs.
    after[0:10, 0:10] = 200
    front = np.zeros((90, 160), np.uint8)
    front[50:60] = 255
    zone = layers.kept(before, after, mask, front)
    assert zone[40, 80] > 0.99 and zone[5, 5] == 0
    # What stands in front of them is put back over them.
    assert zone[55, 80] < 0.01


def test_an_answer_that_redraws_everything_is_noticed():
    given = np.full((90, 160, 3), 100, np.uint8)
    mask = np.zeros((90, 160), np.float32)
    mask[40:50, 75:85] = 1
    drawn_in = given.copy()
    drawn_in[38:52, 73:87] = 220
    assert layers.drift(given, drawn_in, mask) == 0
    assert layers.drift(given, np.full_like(given, 220), mask) > layers.MAX_DRIFT


# Checking a staging


def test_a_staging_is_checked_against_the_script_and_the_set():
    project = Project.model_validate({
        "id": "p", "title": "P", "premise": "", "characters": [{"id": "hero", "name": "Hero", "description": ""}],
        "locations": [{"id": "town", "name": "Town", "description": ""}],
    })
    script = Script.model_validate({"summary": "", "shots": [
        {"id": "shot_01", "visual": "a", "location": "town", "characters": ["hero"]},
        {"id": "shot_02", "visual": "b", "location": "town"},
    ]})
    staging = Staging(location="town", cast=[Person(character="hero", position=(9, 1))], shots={
        "shot_01": ShotStaging(camera=CAMERA, doing={"ghost": "Waves"}),
        "shot_03": ShotStaging(camera=CAMERA),
    })
    assert check_staging(staging, project, script, ROOM) == [
        "Shot 1 says what 'ghost' is doing, who isn't in it",
        "There's no shot 'shot_03' in the script",
        "Shot 2 has no camera",
        "Hero is outside the room",
    ]


# A staged scene


def png(width: int, height: int, colour: tuple[int, int, int]) -> bytes:
    return layers.encode(np.full((height, width, 3), colour, np.uint8))


TWO = "Hero and Ada stand by the table"
ADA = "Close on Ada"
EMPTY = "The room, empty"


def staged_project(pipeline, project_id, kit, *, staging=staging_for, shots=3, opening="", more=()):
    """Stage the project in 3D, with a scene of three shots in one place: two people, one, and no one; or only the
    first few of them. opening: the frame each of them opens on, in the script's words; more: shots after them."""
    pipeline.set_workflow(project_id, "film", {"staging": "three_d"})
    in_town = [shot(TWO, characters=["hero", "ada"]), shot(ADA, characters=["ada"]), shot(EMPTY)][:shots]
    script = script_dict(
        shots=[*({**each, "location": "town", "first_frame": opening} for each in in_town), *more],
        new_characters=[{"id": "hero", "name": "Hero", "description": "A tired traveller"},
                        {"id": "ada", "name": "Ada", "description": "A sharp innkeeper"}],
    )

    def text(prompt):
        if prompt.startswith(SET_PROMPT_OPENING):
            return json.dumps(_SET)
        if prompt.startswith(STAGING_PROMPT_OPENING):
            return json.dumps(staging(prompt))
        return json.dumps(script)

    def image(request):
        if request.prompt.startswith("Image 1 is") and request.reference_images:
            return request.reference_images[0]
        return png(64, 36, (120, 90, 60))

    kit.handlers[ModelType.TEXT] = text
    kit.handlers[ModelType.IMAGE] = image
    return pipeline.new_scene(project_id)


def image_calls(kit, start):
    return [request for request in kit.calls_of(ModelType.IMAGE) if request.prompt.startswith(start)]


def test_a_staged_scene_is_drawn_in_layers(pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    produce(pipeline, project_id, scene)

    current = states(pipeline, project_id, scene)
    assert current[("set", "town")] == current[("staging", "town")] == "done"
    assert {current[("plate", each)] for each in ("shot_01", "shot_02", "shot_03")} == {"done"}
    assert {current[("keyframe", each)] for each in ("shot_01", "shot_02", "shot_03")} == {"done"}
    # A plate for each shot, from its 3D view, and no keyframe drawn in one go.
    plates = image_calls(kit, "Image 1 is a simple 3D model of a place")
    assert len(plates) == 3
    assert not image_calls(kit, TWO) and not image_calls(kit, ADA)
    # A call for each character seen, with their reference image: Hero and Ada in the first shot (in their colours,
    # by their place in the cast), Ada in the second.
    people = image_calls(kit, "Image 1 is a film still in which")
    assert sorted(request.prompt.split(" dummy with ")[1].split(",")[0] for request in people) == ["Ada", "Ada", "Hero"]
    assert all(len(request.reference_images) == 2 for request in people)
    hero = next(request for request in people if "with Hero," in request.prompt)
    assert "bright blue dummy" in hero.prompt and "We see them from the front." in hero.prompt
    # The keyframe has the plate's size.
    keyframe = layers.decode(pipeline.take_path(project_id, scene, "keyframe", shot="shot_01").read_bytes())
    assert keyframe.shape == (864, 1536, 3)


def test_a_staged_keyframe_refused_after_its_first_layer_isnt_started_over(pipeline, queue, project_id, kit, clock):
    scene = staged_project(pipeline, project_id, kit)
    produce(pipeline, project_id, scene)
    draw, calls = kit.handlers[ModelType.IMAGE], itertools.count()

    def one_layer(request):
        """Draws the first layer asked for, and refuses every one after it."""
        if next(calls) == 0:
            return draw(request)
        raise rate_limited()

    kit.handlers[ModelType.IMAGE] = one_layer
    kit.calls.clear()
    queue.enqueue_run(project_id, scene, "redo", step="keyframe", shot="shot_01")

    finished = ClockedWorker(pipeline, queue, clock).run_job()

    # The layer drawn is paid for, so starting over would pay for it again.
    assert (finished.status, clock.now) == ("failed", 0)
    assert "Kit is busy" in (finished.error or "")
    layers_asked = [request.prompt for request in kit.calls_of(ModelType.IMAGE)]
    assert len(layers_asked) >= 2 and len(layers_asked) == len(set(layers_asked))


def test_a_staged_keyframe_refused_partway_holds_its_model_back(pipeline, queue, project_id, kit, clock):
    scene = staged_project(pipeline, project_id, kit)
    produce(pipeline, project_id, scene)
    draw, calls = kit.handlers[ModelType.IMAGE], itertools.count()

    def one_layer(request):
        if next(calls) == 0:
            return draw(request)
        raise rate_limited()

    kit.handlers[ModelType.IMAGE] = one_layer
    worker = ClockedWorker(pipeline, queue, clock)
    queue.enqueue_run(project_id, scene, "redo", step="keyframe", shot="shot_01")
    assert (worker.run_job().status, clock.now) == ("failed", 0)

    # The next staged keyframe waits rather than pay for layers it could lose the same way.
    asked = []

    def noted(request):
        asked.append(clock.now)
        return draw(request)

    kit.handlers[ModelType.IMAGE] = noted
    job = queue.enqueue_run(project_id, scene, "redo", step="keyframe", shot="shot_02")
    reasons = []
    worker.while_waiting = lambda: reasons.extend(each["reason"] for each in queue.get(job.id).waiting)

    assert (worker.run_job().status, clock.now) == ("succeeded", 10)
    assert asked and set(asked) == {10}
    assert reasons == ["Waits for kit/kit-image: Kit takes no more requests for now, so it's asked again within "
                       "10 seconds"] * 10


# What a staged shot's video is told of the frame it opens on

LEFT = "Ada on the left, by the table"
CLOSER = "Closer on Ada"


def cropped_from_first():
    """A shot of Ada whose keyframe is cropped out of the first shot's."""
    return shot(CLOSER, characters=["ada"], location="town", match_shot=1, crop=True, first_frame=LEFT)


def rewrite_shot(pipeline, project_id, scene, place, **words):
    """Edit the script by hand: the shot at place (from 0) with other words."""
    script = pipeline.script(project_id, scene).model_copy(deep=True)
    script.shots[place] = script.shots[place].model_copy(update=words)
    pipeline.edit_script(project_id, scene, script)


def videos(kit):
    """What the video model was asked for, by the first line of each request's prompt: what happens in the shot."""
    return {request.prompt.split("\n")[0]: request for request in kit.calls_of(ModelType.VIDEO)}


def test_a_staged_clip_isnt_told_the_scripts_opening_frame(pipeline, project_id, kit):
    pipeline.add_location(project_id, "Inn", "A low room", location_id="inn")
    elsewhere = shot("Ada comes in", characters=["ada"], location="inn", first_frame="Ada in the doorway")
    scene = staged_project(pipeline, project_id, kit, opening=LEFT, more=[elsewhere, cropped_from_first()])
    produce(pipeline, project_id, scene)

    # The staged shots' keyframes show where everyone is, and so does one cropped out of a staged shot's.
    asked = videos(kit)
    assert all(asked[visual].first_frame for visual in (TWO, ADA, EMPTY, CLOSER, "Ada comes in"))
    assert not any("It opens on" in asked[visual].prompt or LEFT in asked[visual].prompt
                   for visual in (TWO, ADA, EMPTY, CLOSER))
    # A shot at another place isn't staged: its keyframe is drawn from the script's words.
    assert "\nIt opens on: Ada in the doorway\n" in asked["Ada comes in"].prompt

    # A model that can't start from the keyframe has only the words to go by.
    kit.calls.clear()
    pipeline.set_model(project_id, "video", "kit", "kit-video-basic")
    pipeline.run(project_id, scene, "video", shot="shot_02")
    [basic] = videos(kit).values()
    assert basic.first_frame is None and f"\nIt opens on: {LEFT}\n" in basic.prompt


def test_rewording_an_opening_leaves_a_staged_clip_as_it_is(pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit, opening=LEFT, more=[cropped_from_first()])
    produce(pipeline, project_id, scene)
    kit.calls.clear()

    rewrite_shot(pipeline, project_id, scene, 1, first_frame="Ada on the right")
    rewrite_shot(pipeline, project_id, scene, 3, first_frame="Ada's face, on the right")
    assert set(states(pipeline, project_id, scene, "video").values()) == {"done"}
    produce(pipeline, project_id, scene)

    # The shot is staged again from the new words, and as nobody moves, nothing is drawn or filmed again.
    assert states(pipeline, project_id, scene)["staging", "town"] == "done"
    [staged] = kit.calls_of(ModelType.TEXT)
    assert staged.startswith(STAGING_PROMPT_OPENING) and "Ada on the right" in staged
    assert f'"visual": "{ADA}"' in staged and f'"visual": "{TWO}"' not in staged
    assert not kit.calls_of(ModelType.IMAGE) and not kit.calls_of(ModelType.VIDEO)


@pytest.mark.parametrize("reworded", [{"visual": "Ada turns away"}, {"first_frame": "Ada on the right"}],
                         ids=["another visual", "another opening"])
def test_a_staged_clip_made_while_it_was_told_its_opening_stays_done(pipeline, project_id, kit, reworded):
    scene = staged_project(pipeline, project_id, kit, opening=LEFT, more=[cropped_from_first()])
    produce(pipeline, project_id, scene)
    ctx = pipeline._context(project_id, scene)
    # A staged shot, and one cropped out of a staged one, with the prompts their clips were made from then.
    for made, visual in (("shot_02", ADA), ("shot_04", CLOSER)):
        target = Target.for_shot(scene, made)
        then = dataclasses.replace(ctx.plan(STEPS_BY_NAME["video"], target), prompt=(
            f"{visual}\nIt opens on: {LEFT}\nAda: A sharp innkeeper\nLocation: Town, A dusty town square\n"
            "Style: Muted film look\nReference images, in order:\n1. Ada\n2. Town"
        ))
        ctx.slot("video", target).takes[-1].input_hash = ctx.plan_hash(then)
    ctx.save()

    assert set(states(pipeline, project_id, scene, "video").values()) == {"done"}
    # Another opening puts them out of date too, as they were told the old one.
    rewrite_shot(pipeline, project_id, scene, 1, **reworded)
    rewrite_shot(pipeline, project_id, scene, 3, **reworded)
    clips = states(pipeline, project_id, scene, "video")
    assert clips["video", "shot_02"] == clips["video", "shot_04"] == "stale"


def told_opening(pipeline, project_id, scene, shot_id):
    """Whether the shot's clip would be told the frame it opens on, in the script's words, if it were made now."""
    ctx = pipeline._context(project_id, scene)
    return "\nIt opens on: " in ctx.plan(STEPS_BY_NAME["video"], Target.for_shot(scene, shot_id)).prompt


@pytest.mark.parametrize("unstaged", ["its set is turned off", "the project isn't staged any more"])
def test_a_clip_stays_while_its_keyframe_from_the_staging_is_kept(pipeline, project_id, kit, unstaged):
    # The last is cropped out of the fourth, which is cropped out of the first.
    closest = shot("Closer still", characters=["ada"], location="town", match_shot=4, crop=True, first_frame=LEFT)
    scene = staged_project(pipeline, project_id, kit, opening=LEFT, more=[cropped_from_first(), closest])
    produce(pipeline, project_id, scene)
    kit.calls.clear()

    if unstaged == "its set is turned off":
        pipeline.set_asset_settings(project_id, "location", "town", {"needed": False}, step="set")
    else:
        pipeline.set_workflow(project_id, "film", {})
    drawn = {shot_id: state for (_, shot_id), state in states(pipeline, project_id, scene, "keyframe").items()}
    assert drawn == {"shot_01": "stale", "shot_02": "stale", "shot_03": "stale", "shot_04": "done", "shot_05": "done"}
    # Cropped shots' clips start from the same pictures as before.
    clips = states(pipeline, project_id, scene, "video")
    assert clips["video", "shot_04"] == clips["video", "shot_05"] == "done"
    for shot_id in ("shot_01", "shot_02", "shot_03"):
        pipeline.accept(project_id, scene, "keyframe", shot=shot_id)
    assert set(states(pipeline, project_id, scene, "video").values()) == {"done"}
    assert not told_opening(pipeline, project_id, scene, "shot_02")

    # Drawn again, the keyframe is drawn from the script's words, and the clip is told them too.
    pipeline.redo(project_id, scene, "keyframe", shot="shot_02")
    assert states(pipeline, project_id, scene, "video")["video", "shot_02"] == "stale"
    assert told_opening(pipeline, project_id, scene, "shot_02")


def test_a_shot_that_isnt_staged_is_told_an_opening_it_gets_later(pipeline, project_id, kit):
    pipeline.add_location(project_id, "Inn", "A low room", location_id="inn")
    elsewhere = shot("Ada comes in", characters=["ada"], location="inn")
    closer = shot("Closer at the inn", characters=["ada"], location="inn", match_shot=4, crop=True)
    scene = staged_project(pipeline, project_id, kit, opening=LEFT, more=[elsewhere, closer])
    produce(pipeline, project_id, scene)

    rewrite_shot(pipeline, project_id, scene, 3, first_frame="Ada in the doorway")
    rewrite_shot(pipeline, project_id, scene, 4, first_frame="Ada's face")
    pipeline.accept(project_id, scene, "keyframe", shot="shot_04")
    clips = states(pipeline, project_id, scene, "video")
    assert clips["video", "shot_04"] == clips["video", "shot_05"] == "stale"
    assert clips["video", "shot_01"] == "done"


def test_a_clip_from_an_uploaded_keyframe_is_told_the_opening(pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit, opening=LEFT)
    produce(pipeline, project_id, scene)
    picture = pipeline.take_file(project_id, scene, "keyframe", shot="shot_01")
    pipeline.upload(project_id, scene, "keyframe", picture.path.read_bytes(), shot="shot_02")

    # Nothing says that it shows what the staging has.
    assert told_opening(pipeline, project_id, scene, "shot_02")
    assert not told_opening(pipeline, project_id, scene, "shot_01")
    # The very picture that was there is the one from the staging, whoever gives it.
    pipeline.upload(project_id, scene, "keyframe", picture.path.read_bytes(), shot="shot_01")
    assert states(pipeline, project_id, scene, "video")["video", "shot_01"] == "done"


def test_a_clip_goes_by_the_picture_its_keyframe_was_made_from(pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit, opening=LEFT, more=[cropped_from_first()])
    produce(pipeline, project_id, scene)

    # A keyframe changed as described still shows where the staging put everyone.
    action = pipeline.change_action(project_id, scene, "keyframe", 1, shot="shot_02", change="Warmer")
    pipeline.change_take(project_id, scene, action, take=1, change="Warmer")
    assert not told_opening(pipeline, project_id, scene, "shot_02")

    # One cropped out of the first shot's stays what it was when another is put in the first shot's place.
    pipeline.upload(project_id, scene, "keyframe", png(640, 360, (200, 30, 30)), shot="shot_01")
    pipeline.accept(project_id, scene, "keyframe", shot="shot_04")
    assert states(pipeline, project_id, scene, "video")["video", "shot_04"] == "done"


# A shot whose people are drawn at the same time


def without_extras(prompt):
    """A staging with no extras, so the first calls of shot_01's keyframe are Hero's and Ada's, both at once."""
    return staging_for(prompt) | {"extras": []}


def drawn_together(kit, clock, answers) -> dict[str, list[float]]:
    """From now on, have the image model give each person drawn, by name, the next of their answers: an error to raise,
    a picture, or None for what they'd normally get. Hero's and Ada's calls wait for each other first, so neither is
    called off before it starts, and a test fails if they aren't drawn together. Returns when each was asked for."""
    draw, together = kit.handlers[ModelType.IMAGE], threading.Barrier(2, timeout=30)
    left = {name: iter(each) for name, each in answers.items()}
    asked: dict[str, list[float]] = {name: [] for name in answers}

    def image(request):
        if not request.prompt.startswith("Image 1 is a film still in which"):
            return draw(request)
        name = request.prompt.split(" dummy with ")[1].split(",")[0]
        asked[name].append(clock.now)
        together.wait()
        answer = next(left[name])
        if isinstance(answer, Exception):
            raise answer
        return draw(request) if answer is None else answer

    kit.handlers[ModelType.IMAGE] = image
    return asked


@pytest.fixture
def pair(pipeline, project_id, kit):
    """A staged scene that's made, whose one shot's people are drawn at the same time."""
    scene = staged_project(pipeline, project_id, kit, staging=without_extras, shots=1)
    produce(pipeline, project_id, scene)
    return scene


def test_a_staged_keyframe_whose_first_layers_are_all_refused_waits_and_is_then_made(
    pipeline, queue, project_id, kit, clock, db_sessions, pair
):
    before = pipeline.slot(project_id, pair, "keyframe", shot="shot_01")
    charged = select(ChargeRow).where(ChargeRow.step == "keyframe").order_by(ChargeRow.id)
    with db_sessions() as session:
        earlier = len(session.scalars(charged).all())
    asked = drawn_together(kit, clock, {"Hero": [rate_limited(), None], "Ada": [rate_limited(), None]})
    queue.enqueue_run(project_id, pair, "redo", step="keyframe", shot="shot_01")

    finished = ClockedWorker(pipeline, queue, clock).run_job()

    assert (finished.status, finished.error, clock.now) == ("succeeded", None, 10)
    assert asked == {"Hero": [0, 10], "Ada": [0, 10]}
    slot = pipeline.slot(project_id, pair, "keyframe", shot="shot_01")
    assert (len(slot.takes), slot.error) == (len(before.takes) + 1, None)
    with db_sessions() as session:
        charges = session.scalars(charged).all()[earlier:]
    # The refused calls are recorded, and cost nothing.
    assert [(row.succeeded, row.take) for row in charges] == [(False, None)] * 2 + [(True, slot.selected)] * 2
    assert [row.cost for row in charges[:2]] == [Decimal(0)] * 2


def test_a_staged_keyframe_always_refused_fails_after_five_waits(pipeline, queue, project_id, kit, clock, pair):
    before = pipeline.slot(project_id, pair, "keyframe", shot="shot_01")
    asked = drawn_together(kit, clock, {name: itertools.repeat(rate_limited()) for name in ("Hero", "Ada")})
    queue.enqueue_run(project_id, pair, "redo", step="keyframe", shot="shot_01")

    finished = ClockedWorker(pipeline, queue, clock).run_job()

    assert asked == {name: [0, 10, 30, 70, 150, 310] for name in ("Hero", "Ada")}
    busy = "Kit is busy or can't be reached right now. Try again in a few minutes."
    assert (finished.status, finished.error) == ("failed", f"Keyframe failed for scene 1, Shot 1: {busy}")
    slot = pipeline.slot(project_id, pair, "keyframe", shot="shot_01")
    assert (slot.takes, slot.selected, slot.error) == (before.takes, before.selected, busy)


@pytest.mark.parametrize(("refused", "other"), [("Hero", "Ada"), ("Ada", "Hero")], ids=["Hero", "Ada"])
@pytest.mark.parametrize(
    "answer",
    [
        None,
        ProviderError("refused", "Not this", provider="Kit"),
        ProviderError("busy", "HTTP 503", provider="Kit"),
        # About a task already submitted, so it may have been paid for: its 60 seconds aren't the model's to wait.
        rate_limited(60, nothing_made=False),
        b"not an image",
    ],
    ids=["drawn", "refused for its content", "overloaded", "submitted", "not an image"],
)
def test_a_staged_keyframe_refused_beside_a_layer_that_may_be_paid_for_fails_and_holds_its_model_back(
    pipeline, queue, project_id, kit, clock, pair, refused, other, answer
):
    asked = drawn_together(kit, clock, {refused: [rate_limited()], other: [answer]})
    queue.enqueue_run(project_id, pair, "redo", step="keyframe", shot="shot_01")
    worker = ClockedWorker(pipeline, queue, clock)

    finished = worker.run_job()

    assert (finished.status, clock.now) == ("failed", 0)
    assert asked == {"Hero": [0], "Ada": [0]}
    reason = worker.backoff.reason("kit/kit-image")
    assert reason is not None and reason.endswith("within 10 seconds")


@pytest.mark.parametrize(
    ("hero", "ada", "raised"),
    [(1, 2, StepPutOffError), (3600, 2, StepFailedError), (1, 3600, StepFailedError), (3600, 7200, StepFailedError)],
    ids=["both waited out", "Hero's too long", "Ada's too long", "both too long"],
)
def test_every_refusal_of_a_staged_keyframe_is_told(pipeline, project_id, kit, clock, pair, hero, ada, raised):
    before = pipeline.slot(project_id, pair, "keyframe", shot="shot_01")
    drawn_together(kit, clock, {"Hero": [rate_limited(hero)], "Ada": [rate_limited(ada)]})
    told = []

    def refused(error, made_some):
        told.append((error.rate_limit.retry_after, made_some))
        return not error.rate_limit.too_long

    with pytest.raises(raised):
        pipeline.run_target(project_id, pair, Action("keyframe", Target.for_shot(pair, "shot_01")), redo=True,
                            use=ModelUse("kit/kit-image", refused=refused))

    # In the order the two calls ended, which can be either.
    assert sorted(told) == sorted([(hero, False), (ada, False)])
    after = pipeline.slot(project_id, pair, "keyframe", shot="shot_01")
    assert after.takes == before.takes
    if raised is StepPutOffError:
        assert after == before


def test_a_staged_keyframe_started_for_another_model_draws_no_layer(pipeline, project_id, kit, db_sessions, pair):
    before, calls = pipeline.slot(project_id, pair, "keyframe", shot="shot_01"), len(kit.calls)
    made = []
    use = ModelUse("kit/kit-image-2", made=lambda: made.append(True))
    with db_sessions() as session:
        charged = len(session.scalars(select(ChargeRow)).all())

    with pytest.raises(OtherModelError, match="Started for kit/kit-image-2, but it needs kit/kit-image now"):
        pipeline.run_target(project_id, pair, Action("keyframe", Target.for_shot(pair, "shot_01")), redo=True, use=use)

    assert (len(kit.calls), made) == (calls, [])
    assert pipeline.slot(project_id, pair, "keyframe", shot="shot_01") == before
    with db_sessions() as session:
        assert len(session.scalars(select(ChargeRow)).all()) == charged


def test_a_refusal_beside_a_layer_that_was_drawn_is_told_as_such(pipeline, project_id, kit, clock, pair):
    # So partly drawn keyframes don't add up to their model being given up on (see Backoff.refused).
    drawn_together(kit, clock, {"Hero": [rate_limited()], "Ada": [None]})
    told = []

    with pytest.raises(StepFailedError):
        pipeline.run_target(project_id, pair, Action("keyframe", Target.for_shot(pair, "shot_01")), redo=True,
                            use=ModelUse("kit/kit-image", lambda error, made_some: told.append(made_some) or True))

    assert told == [True]


def test_moving_someone_puts_their_keyframes_out_of_date_but_not_the_plates(pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    produce(pipeline, project_id, scene)
    staging = pipeline.staging_of(project_id, scene)
    moved = Person(character="ada", position=(1.5, 3.0), facing=180)
    shots = dict(staging.shots) | {"shot_02": staging.shots["shot_02"].model_copy(update={"moved": [moved]})}
    pipeline.edit_staging(project_id, scene, staging.model_copy(update={"shots": shots}))

    current = states(pipeline, project_id, scene)
    assert current[("staging", "town")] == "done"
    assert current[("keyframe", "shot_02")] == "stale"
    assert current[("keyframe", "shot_01")] == current[("plate", "shot_02")] == "done"


def test_a_staging_that_doesnt_fit_the_scene_is_refused(pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    produce(pipeline, project_id, scene)
    staging = pipeline.staging_of(project_id, scene)
    with pytest.raises(ValueError, match="Shot 2 shows Ada, who isn't placed"):
        pipeline.edit_staging(project_id, scene, staging.model_copy(update={"cast": staging.cast[:1]}))


def test_a_model_staging_that_doesnt_fit_fails(pipeline, project_id, kit):
    def without_cameras(prompt):
        made = staging_for(prompt)
        made["shots"].pop(next(iter(made["shots"])))
        return made

    scene = staged_project(pipeline, project_id, kit, staging=without_cameras)
    with pytest.raises(StepFailedError, match="Shot 1 has no camera"):
        produce(pipeline, project_id, scene)


def test_a_models_set_or_staging_that_isnt_valid_says_where():
    with pytest.raises(StepError) as refused:
        set_step.parse_set(json.dumps(_SET | {"room": {"width": 4.0}}))
    assert (str(refused.value), refused.value.detail) == (
        "The model's set isn't valid: room.depth is missing; room.height is missing",
        "The model's set isn't valid: room.depth: Field required; room.height: Field required",
    )

    lying = {"location": "town", "extras": [{"name": "patron 1", "position": [1, 1], "pose": "lying"}]}
    with pytest.raises(StepError) as refused:
        staging_step.parse_staging(json.dumps(lying))
    assert (str(refused.value), refused.value.detail) == (
        "The model's staging isn't valid: extra 1's pose has to be 'standing' or 'sitting'",
        "The model's staging isn't valid: extras.0.pose: Input should be 'standing' or 'sitting'",
    )


def test_a_set_made_or_a_staging_changed_into_one_that_isnt_valid_fails_with_those_words(
    pipeline, project_id, kit, logged  # noqa: F811 (the fixture)
):
    scene = staged_project(pipeline, project_id, kit)
    pipeline.run(project_id, scene, "script")
    pipeline.generate_asset(project_id, "location", "town")
    answer = kit.handlers[ModelType.TEXT]
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(_SET | {"room": {"width": 4.0}})

    told = "The model's set isn't valid: room.depth is missing; room.height is missing"
    with pytest.raises(StepFailedError) as failed:
        pipeline.generate_asset(project_id, "location", "town", step="set")
    assert str(failed.value) == f"Set failed for location Town: {told}"
    assert pipeline.asset_slot(project_id, "location", "town", step="set").error == told
    [step] = records(logged, "step failed")
    assert (step.levelno, step.fields["error"]) == (
        logging.WARNING, "The model's set isn't valid: room.depth: Field required; room.height: Field required",
    )

    kit.handlers[ModelType.TEXT] = answer
    produce(pipeline, project_id, scene)
    staging = pipeline.staging_of(project_id, scene)
    lying = staging.model_dump(mode="json")
    lying["cast"][0]["pose"] = "lying"
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(lying)
    action = pipeline.change_action(project_id, scene, "staging", 1, change="Hero lies down")
    with pytest.raises(StepFailedError) as failed:
        pipeline.change_take(project_id, scene, action, take=1, change="Hero lies down")
    assert str(failed.value) == (
        "Changing take 1 of the staging for scene 1, Town failed: The model's staging isn't valid: cast 1's pose has "
        "to be 'standing' or 'sitting'"
    )
    assert (failed.value.output, failed.value.reason) == (
        action, "The model's staging isn't valid: cast 1's pose has to be 'standing' or 'sitting'",
    )
    [change] = records(logged, "take change failed")
    assert (change.levelno, change.fields["error"]) == (
        logging.WARNING, "The model's staging isn't valid: cast.0.pose: Input should be 'standing' or 'sitting'",
    )
    assert not change.exc_info and "ref" not in change.fields
    assert pipeline.staging_of(project_id, scene) == staging


def test_a_place_without_a_set_is_drawn_as_without_staging(pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    pipeline.run(project_id, scene, "script")
    pipeline.set_asset_settings(project_id, "location", "town", {"needed": False}, step="set")
    produce(pipeline, project_id, scene)

    current = states(pipeline, project_id, scene)
    assert ("staging", "town") not in current and ("plate", "shot_01") not in current
    assert current[("keyframe", "shot_01")] == "done"
    assert image_calls(kit, TWO)


def test_a_set_and_a_staging_can_be_changed_by_describing_it(pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    produce(pipeline, project_id, scene)
    staging = pipeline.staging_of(project_id, scene)
    turned = staging.model_dump(mode="json")
    turned["cast"][0]["facing"] = 90
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(turned)

    action = pipeline.change_action(project_id, scene, "staging", 1, change="Turn Hero to face the counter")
    pipeline.change_take(project_id, scene, action, take=1, change="Turn Hero to face the counter")
    assert pipeline.staging_of(project_id, scene).cast[0].facing == 90
    prompt = kit.calls_of(ModelType.TEXT)[-1]
    assert "Turn Hero to face the counter" in prompt and '"facing": 180' in prompt
    with pytest.raises(ValueError, match="changed with words alone"):
        pipeline.change_action(project_id, scene, "staging", 1, change="Again",
                               references=[{"output": "keyframe/shot_01", "take": 1}])

    bigger = _SET | {"room": {"width": 7.0, "depth": 8.0, "height": 3.0}}
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(bigger)
    action = pipeline.asset_change_action(project_id, "location", "town", 1, step="set", change="Make it wider")
    pipeline.change_take(project_id, None, action, take=1, change="Make it wider")
    assert pipeline.set_of(project_id, "town").room.width == 7.0
    # Everyone still fits the set, so the staging stays, while what's drawn of the place is out of date.
    current = states(pipeline, project_id, scene)
    assert (current[("staging", "town")], current[("plate", "shot_01")]) == ("done", "stale")


def test_a_shot_and_a_set_can_be_seen_before_anything_is_drawn(pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    pipeline.run(project_id, scene, "script")
    produce(pipeline, project_id, scene)
    view = layers.decode(pipeline.shot_view(project_id, scene, "shot_01"))
    assert view.shape == (864, 1536, 3)
    # Hero in blue, Ada in pink.
    assert (np.abs(view.astype(int) - (0x1F, 0x62, 0xFF)).max(axis=2) < 60).sum() > 500
    above = layers.decode(pipeline.set_view(project_id, "town", scene))
    assert above.shape == (1024, 1024, 3)


def test_a_view_is_drawn_once_until_what_it_shows_changes(pipeline, project_id, kit, monkeypatch):
    scene = staged_project(pipeline, project_id, kit)
    pipeline.run(project_id, scene, "script")
    produce(pipeline, project_id, scene)
    drawn = []
    draw = layers.staged_layers
    monkeypatch.setattr(layers, "staged_layers", lambda *args: drawn.append(args[2]) or draw(*args))

    small = pipeline.shot_view(project_id, scene, "shot_01", size=320)
    assert layers.decode(small).shape == (180, 320, 3)
    assert pipeline.shot_view(project_id, scene, "shot_01", size=320) == small
    assert drawn == ["shot_01"]

    staging = pipeline.staging_of(project_id, scene).model_copy(deep=True)
    camera = staging.shots["shot_01"].camera
    staging.shots["shot_01"].camera = camera.model_copy(update={"vertical_fov": camera.vertical_fov + 10})
    pipeline.edit_staging(project_id, scene, staging)
    assert pipeline.shot_view(project_id, scene, "shot_01", size=320) != small
    assert drawn == ["shot_01", "shot_01"]


def test_the_api_says_what_there_is_to_draw(client, pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    path = f"/projects/{project_id}/scenes/{scene}/staging/parts"
    pipeline.run(project_id, scene, "script")
    refused = client.get(path)
    assert (refused.status_code, refused.json()["detail"]) == (409, "Scene 1 has no staging yet")
    produce(pipeline, project_id, scene)

    found = client.get(path).json()

    assert found["take"] == 1
    assert found["room"] == {"size": [6, 8, 3], "walls": "#7a6a58", "ceiling": "#4a4440", "floor": "#55504a"}
    assert [part["name"] for part in found["parts"]] == [shape["name"] for shape in _SET["shapes"]]
    assert {part["kind"] for part in found["parts"]} == {"box", "cylinder"}
    # Everyone stands. There's a body for every seat too, for a client that has someone sit down.
    assert [(body["pose"], body["seat_height"]) for body in found["bodies"]] == [
        ("standing", 0), ("sitting", 0.45), ("sitting", 0.755), ("sitting", 1.05)]
    assert {each["body"] for people in found["shots"].values() for each in people} == {0}
    names = [part["name"] for part in found["parts"]]
    assert [(names[seat["part"]], seat["height"]) for seat in found["seats"]] == [
        ("wooden table", 0.755), ("bench, left", 0.45), ("bench, right", 0.45), ("long counter", 1.05)]
    assert found["chair_height"] == 0.45
    hero, ada, extra = ("hero", "Hero", "#1f62ff"), ("ada", "Ada", "#ff3fb4"), (None, "passer-by", "#a6a6a6")
    assert {shot: [(each["character"], each["name"], each["colour"]) for each in people]
            for shot, people in found["shots"].items()} == {
        "shot_01": [hero, ada, extra], "shot_02": [ada, extra], "shot_03": [extra]}
    assert found["shots"]["shot_03"][0]["position"] == [4.8, 6.4]
    assert found["look"]["edges"] == {"degrees": 25, "colour": "#3a3a3a", "room_colour": "#555555"}


def test_the_parts_name_the_take_of_each_picture_on_a_wall(client, pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    pipeline.run(project_id, scene, "script")
    extra = pipeline.add_extra_image(project_id, "location", "town", "Seen from the bar")
    produce(pipeline, project_id, scene)
    set_ = pipeline.set_of(project_id, "town")
    signs = [Sign(name="neon", wall="back", at=(2, 8, 2), size=(1, 1), crop=(0, 0, 1, 1)),
             Sign(name="poster", wall="left", at=(0, 4, 2), size=(1, 1), crop=(0, 0, 1, 1), image=extra.id)]
    pipeline.edit_set(project_id, "town", set_.model_copy(update={"signs": signs}))
    path = f"/projects/{project_id}/scenes/{scene}/staging/parts"

    def pictures():
        return [(part["name"], part["image"], part["take"]) for part in client.get(path).json()["parts"]
                if part["kind"] == "picture"]

    # The extra image isn't made, so there's nothing to cut its sign out of.
    assert pictures() == [("neon", None, 1)]
    pipeline.generate_asset(project_id, "location", "town", image=extra.id)
    pipeline.generate_asset(project_id, "location", "town")
    assert pictures() == [("neon", None, 2), ("poster", extra.id, 1)]


# Checking a staging changed by hand, before it's saved


def with_camera(staging, shot_id, **camera):
    """The staging with one shot's camera changed."""
    moved = staging.shots[shot_id].camera.model_copy(update=camera)
    return staging.model_copy(update={
        "shots": dict(staging.shots) | {shot_id: staging.shots[shot_id].model_copy(update={"camera": moved})}})


def put_out_by_saving(client, project_id, scene, staging) -> set[tuple[str, str | None]]:
    """What the API says saving a staging puts out of date, as (step, shot), having found nothing wrong with it."""
    answer = client.post(f"/projects/{project_id}/scenes/{scene}/staging/check", json=staging.model_dump(mode="json"))
    assert answer.status_code == 200, answer.json()
    assert answer.json()["problems"] == []
    # Which other takes keep an output says nothing of one that isn't saved.
    assert all(each["kept_by"] == [] for each in answer.json()["out_of_date"])
    return {(each["step"], each["target"]["shot"]) for each in answer.json()["out_of_date"]}


def test_a_moved_camera_is_told_as_its_shots_plate_and_what_is_made_from_it(client, pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    produce(pipeline, project_id, scene)
    before = pipeline.load_scene(project_id, scene)
    stood = states(pipeline, project_id, scene)
    moved = with_camera(pipeline.staging_of(project_id, scene), "shot_02", position=(3.4, 0.4, 1.5))

    told = put_out_by_saving(client, project_id, scene, moved)

    assert {("plate", "shot_02"), ("keyframe", "shot_02"), ("video", "shot_02"), ("assembly", None)} <= told
    assert {shot_id for _, shot_id in told} == {"shot_02", None}
    # Asking changes nothing.
    assert pipeline.load_scene(project_id, scene) == before
    assert states(pipeline, project_id, scene) == stood

    pipeline.edit_staging(project_id, scene, moved)
    current = states(pipeline, project_id, scene)
    assert current[("plate", "shot_02")] == "stale"
    assert current[("plate", "shot_01")] == current[("keyframe", "shot_01")] == "done"


def test_a_moved_person_is_told_without_their_plate(client, pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    produce(pipeline, project_id, scene)
    staging = pipeline.staging_of(project_id, scene)
    ada = Person(character="ada", position=(1.5, 3.0), facing=180)
    shots = dict(staging.shots) | {"shot_02": staging.shots["shot_02"].model_copy(update={"moved": [ada]})}

    told = put_out_by_saving(client, project_id, scene, staging.model_copy(update={"shots": shots}))

    assert {("keyframe", "shot_02"), ("video", "shot_02")} <= told
    assert "plate" not in {step for step, _ in told}


def test_an_extra_is_told_as_every_keyframe_and_a_prop_as_every_plate_too(client, pipeline, project_id, kit):
    """They're the scene's, in every staged shot; what the extras do is said shot by shot."""
    scene = staged_project(pipeline, project_id, kit)
    pipeline.add_prop(project_id, "Lantern", "Brass")
    produce(pipeline, project_id, scene)
    staging = pipeline.staging_of(project_id, scene)
    every = {"shot_01", "shot_02", "shot_03"}

    def told(**changes):
        found = put_out_by_saving(client, project_id, scene, staging.model_copy(update=changes))
        return {step: {shot for each, shot in found if each == step} for step in ("plate", "keyframe")}

    extras = [staging.extras[0].model_copy(update={"position": (4.7, 6.4)})]
    assert told(extras=extras) == {"plate": set(), "keyframe": every}
    lantern = PlacedProp(prop="lantern", size=(0.3, 0.3, 0.3), center=(3, 4, 0.15))
    assert told(props=[lantern]) == {"plate": every, "keyframe": every}
    waiting = staging.shots["shot_02"].model_copy(update={"extras": "Waves at the door"})
    assert told(shots=dict(staging.shots) | {"shot_02": waiting}) == {"plate": set(), "keyframe": {"shot_02"}}


def test_a_camera_turned_away_is_told_with_the_later_plates_that_take_its_look(client, pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    produce(pipeline, project_id, scene)
    # Every camera looks the way the location's main image does, so no plate takes its look from a picture. Turned
    # far enough round, the first shot's is what the plates after it take theirs from.
    turned = with_camera(pipeline.staging_of(project_id, scene), "shot_01", position=(5.5, 4, 1.5), look_at=(1, 4, 1.4))

    told = put_out_by_saving(client, project_id, scene, turned)

    assert {each for each in told if each[0] == "plate"} == {
        ("plate", "shot_01"), ("plate", "shot_02"), ("plate", "shot_03")}
    pipeline.edit_staging(project_id, scene, turned)
    current = states(pipeline, project_id, scene)
    assert {current[("plate", each)] for each in ("shot_01", "shot_02", "shot_03")} == {"stale"}


def test_what_is_out_of_date_already_isnt_told_again(client, pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    produce(pipeline, project_id, scene)
    staging = pipeline.staging_of(project_id, scene)
    assert put_out_by_saving(client, project_id, scene, staging) == set()

    moved = with_camera(staging, "shot_02", position=(3.4, 0.4, 1.5))
    pipeline.edit_staging(project_id, scene, moved)
    assert put_out_by_saving(client, project_id, scene, moved) == set()
    # The second shot's are to be made again as it is.
    both = with_camera(moved, "shot_01", position=(2.6, 0.4, 1.5))
    told = put_out_by_saving(client, project_id, scene, with_camera(both, "shot_02", position=(3.2, 0.4, 1.5)))
    assert ("plate", "shot_01") in told
    assert {shot_id for _, shot_id in told} == {"shot_01", None}


@pytest.fixture
def own_takes(kit, monkeypatch):
    """Gives every picture that's drawn from nothing a colour of its own, and every video bytes of its own, as a model's
    are, so what's made from one that's made again isn't the same; and draws the views a tenth as wide, so a scene is
    made in a few seconds. Called once the scene's handlers are set (staged_project)."""
    monkeypatch.setattr(plate_step, "VIEW_WIDTH", 160)

    def start():
        given, colours, videos = kit.handlers[ModelType.IMAGE], itertools.count(1), itertools.count(1)

        def image(request):
            drawn = given(request)
            return png(64, 36, (next(colours), 90, 60)) if drawn == png(64, 36, (120, 90, 60)) else drawn

        kit.handlers[ModelType.IMAGE] = image
        # Its number in a part of the file that players skip.
        kit.handlers[ModelType.VIDEO] = lambda request: kit_video(request) + struct.pack(
            ">I4sI", 12, b"free", next(videos))

    return start


def up_to_date(pipeline, project_id, scene) -> dict[tuple[str, str | None], int]:
    """The scene's outputs whose take in use is still what their step would make, by (step, shot), with its number: also
    one that failed when it was made again."""
    return {(each.step, each.target.shot): each.selected for each in pipeline.status(project_id, scene)
            if each.selected is not None and (each.state == "done" or each.failed_again)}


def lost_by_saving(pipeline, project_id, scene, staging) -> set[tuple[str, str | None]]:
    """What's up to date until the staging is saved, and then out of date or made again by a run."""
    before = up_to_date(pipeline, project_id, scene)
    pipeline.edit_staging(project_id, scene, staging)
    saved = up_to_date(pipeline, project_id, scene)
    produce(pipeline, project_id, scene)
    made = up_to_date(pipeline, project_id, scene)
    return {each for each in before.keys() - {("staging", None)}
            if each not in saved or made.get(each) != before[each]}


@pytest.mark.parametrize("step", ["plate", "keyframe"])
def test_what_failed_when_made_again_is_told_with_what_is_made_from_it(
    client, pipeline, project_id, kit, own_takes, step
):
    scene = staged_project(pipeline, project_id, kit)
    own_takes()
    produce(pipeline, project_id, scene)
    answer = kit.handlers[ModelType.IMAGE]
    kit.handlers[ModelType.IMAGE] = lambda request: (_ for _ in ()).throw(
        ProviderError("refused", "Not this", provider="Kit"))
    with pytest.raises(StepFailedError):
        pipeline.redo(project_id, scene, step, shot="shot_02")
    kit.handlers[ModelType.IMAGE] = answer
    assert states(pipeline, project_id, scene)[(step, "shot_02")] == "failed"
    staging = pipeline.staging_of(project_id, scene)
    # Its take in use is as good as it was, so nothing is out of date as it is.
    assert put_out_by_saving(client, project_id, scene, staging) == set()
    moved = with_camera(staging, "shot_02", position=(3.4, 0.4, 1.5))

    told = put_out_by_saving(client, project_id, scene, moved)

    assert told == {("plate", "shot_02"), ("keyframe", "shot_02"), ("video", "shot_02"), ("assembly", None)}
    assert told == lost_by_saving(pipeline, project_id, scene, moved)


def test_what_is_out_of_date_by_itself_isnt_told(client, pipeline, project_id, kit, own_takes):
    scene = staged_project(pipeline, project_id, kit)
    own_takes()
    produce(pipeline, project_id, scene)
    script = pipeline.script(project_id, scene).model_dump(mode="json")
    script["shots"][1]["visual"] = "Close on Ada, who smiles"
    pipeline.edit_script(project_id, scene, Script.model_validate(script))
    assert states(pipeline, project_id, scene)[("video", "shot_02")] == "stale"
    moved = with_camera(pipeline.staging_of(project_id, scene), "shot_02", position=(3.4, 0.4, 1.5))

    told = put_out_by_saving(client, project_id, scene, moved)

    # The video is paid for again whether or not the camera moves.
    assert told == {("plate", "shot_02"), ("keyframe", "shot_02"), ("assembly", None)}
    assert told == lost_by_saving(pipeline, project_id, scene, moved)


def test_what_goes_out_of_date_is_told_behind_an_output_that_is_already(
    client, pipeline, project_id, kit, own_takes
):
    def turned(prompt):
        # Far enough round that the other shots' plates take their look from the first one's.
        staging = staging_for(prompt)
        staging["shots"]["shot_01"]["camera"] = {"position": [5.5, 4, 1.5], "look_at": [1, 4, 1.4], "vertical_fov": 50}
        return staging

    scene = staged_project(pipeline, project_id, kit, staging=turned)
    own_takes()
    produce(pipeline, project_id, scene)
    first = with_camera(pipeline.staging_of(project_id, scene), "shot_01", position=(5.4, 4.2, 1.5))
    pipeline.edit_staging(project_id, scene, first)
    current = states(pipeline, project_id, scene)
    assert (current[("plate", "shot_01")], current[("plate", "shot_02")]) == ("stale", "done")
    moved = with_camera(first, "shot_02", position=(3.4, 0.4, 1.5))

    told = put_out_by_saving(client, project_id, scene, moved)

    assert told == {("plate", "shot_02"), ("keyframe", "shot_02"), ("video", "shot_02"), ("assembly", None)}


def test_whats_to_be_made_again_anyway_isnt_told(client, pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    produce(pipeline, project_id, scene)
    content = pipeline.staging_of(project_id, scene).model_dump(mode="json")
    content["shots"]["shot_02"]["add"] = "Rain on the window."
    reworded = Staging.model_validate(content)
    pipeline.edit_staging(project_id, scene, reworded)
    current = states(pipeline, project_id, scene)
    assert (current[("plate", "shot_02")], current[("keyframe", "shot_02")]) == ("done", "stale")

    # The keyframe is to be drawn again with the words, and the video made of it, whether the camera's moved or not.
    moved = with_camera(reworded, "shot_02", position=(3.4, 0.4, 1.5))
    assert put_out_by_saving(client, project_id, scene, moved) == {("plate", "shot_02")}


def test_a_staging_changed_from_a_take_no_longer_in_use_isnt_saved(client, pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    path = f"/projects/{project_id}/scenes/{scene}/staging"
    produce(pipeline, project_id, scene)
    staging = pipeline.staging_of(project_id, scene)
    one, other = (with_camera(staging, each, position=(3.4, 0.4, 1.5)).model_dump(mode="json")
                  for each in ("shot_01", "shot_02"))
    assert client.post(path + "/check", json=one).json()["take"] == 1
    assert client.put(path, params={"take": 1}, json=one).status_code == 204

    assert client.post(path + "/check", json=other).json()["take"] == 2
    refused = client.put(path, params={"take": 1}, json=other)

    assert (refused.status_code, refused.json()["detail"]) == (
        409, "Nothing was saved: the scene is staged as take 2 now, and this was changed from take 1")
    slot = pipeline.slot(project_id, scene, "staging")
    assert (slot.selected, len(slot.takes)) == (2, 2)
    assert pipeline.staging_of(project_id, scene).model_dump(mode="json") == one
    # From the one in use, or for a client that doesn't say which, it's saved.
    assert client.put(path, params={"take": 2}, json=other).status_code == 204
    assert client.put(path, json=one).status_code == 204
    assert pipeline.slot(project_id, scene, "staging").selected == 4


def test_a_staging_is_checked_as_its_refused_once_the_places_set_is_turned_off(client, pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    path = f"/projects/{project_id}/scenes/{scene}/staging"
    produce(pipeline, project_id, scene)
    moved = with_camera(pipeline.staging_of(project_id, scene), "shot_02", position=(3.4, 0.4, 1.5))
    body = moved.model_dump(mode="json")
    pipeline.set_asset_settings(project_id, "location", "town", {"needed": False}, step="set")

    checked, refused = client.post(path + "/check", json=body), client.put(path, json=body)

    assert (checked.status_code, refused.status_code) == (200, 400)
    assert checked.json()["problems"] == [refused.json()["detail"]]
    assert refused.json()["detail"] == (
        "Staging for scene 1, Town isn't needed: Town needs no set: its shots are drawn as without staging")
    assert checked.json()["out_of_date"] == []


def test_a_staging_is_asked_for_by_its_place(client, pipeline, queue, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    for place, name in (("town", "Town"), ("inn", "Inn")):
        pipeline.add_location(project_id, name, "A place", location_id=place)
    produce(pipeline, project_id, scene)
    path = f"/projects/{project_id}/scenes/{scene}"
    slot = path + "/slots/staging"
    change = {"json": {"take": 1, "change": "Turn Hero round"}}

    # The place it's staged at, whether it's said or not.
    for address in (path + "/staging", path + "/staging/parts", slot, slot + "/costs", slot + "/dependents",
                    slot + "/change-references"):
        by_default, there = client.get(address), client.get(address, params={"location": "town"})
        assert (by_default.status_code, there.json()) == (200, by_default.json()), address
    edits = [("PUT", "/selected", {"json": {"take": 1}}), ("POST", "/accept", {}),
             ("PUT", "/seed", {"json": {"seed": None}}), ("POST", "/changes", change)]
    for method, what, body in edits:
        answer = client.request(method, slot + what, params={"location": "town"}, **body)
        assert answer.status_code in (202, 204), (what, answer.json())
    assert [(job.asset_kind, job.asset_id) for job in queue.for_project(project_id)] == [("location", "town")]

    # Another place has no staging to show or to edit, though its slot can be read; nor has a place there isn't.
    refused = (400, "Staging for scene 1, Inn isn't needed: No shot is drawn at Inn")
    for method, address, body in [("GET", path + "/staging", {}), ("GET", path + "/staging/parts", {}),
                                  *((method, slot + what, body) for method, what, body in edits)]:
        answer = client.request(method, address, params={"location": "inn"}, **body)
        assert (answer.status_code, answer.json()["detail"]) == refused, address
    assert client.get(slot, params={"location": "inn"}).json()["takes"] == []
    assert client.get(slot, params={"location": "nowhere"}).json()["detail"] == "No location 'nowhere' in the bible"
    moved = pipeline.staging_of(project_id, scene).model_copy(update={"location": "inn", "cast": [], "shots": {}})
    answer = client.put(path + "/staging", json=moved.model_dump(mode="json"))
    assert (answer.status_code, answer.json()["detail"]) == refused
    # Nor is any other output a place's.
    answer = client.get(path + "/slots/script", params={"location": "town"})
    assert (answer.status_code, answer.json()["detail"]) == (400, "script isn't per place")


def test_of_several_stagings_the_api_asks_which(client, pipeline, project_id, kit):
    pipeline.add_location(project_id, "Inn", "A low room", location_id="inn")
    scene = staged_project(pipeline, project_id, kit, more=[shot("Ada comes in", characters=["ada"], location="inn")])
    produce(pipeline, project_id, scene)
    path = f"/projects/{project_id}/scenes/{scene}"
    assert client.get(path + "/slots/staging").status_code == 200

    turned_on = client.put(path + "/slots/staging/settings", params={"location": "inn"}, json={"needed": True})

    assert turned_on.status_code == 204
    for address in ("/slots/staging", "/staging", "/staging/parts"):
        answer = client.get(path + address)
        assert (answer.status_code, answer.json()["detail"]) == (
            400, "Scene 1 has a staging at Town and Inn: say which, by its location")


def test_a_staging_is_edited_while_another_places_is_being_made(client, pipeline, queue, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    pipeline.add_location(project_id, "Inn", "A low room", location_id="inn")
    produce(pipeline, project_id, scene)
    path = f"/projects/{project_id}/scenes/{scene}"
    staging = client.get(path + "/staging").json()

    def edited():
        return [client.put(path + "/staging", json=staging).status_code,
                client.put(path + "/slots/staging/seed", params={"location": "town"}, json={"seed": None}).status_code]

    queue.enqueue_run(project_id, scene, "redo", step="staging")
    job = queue.claim("elsewhere")
    inn, town = (Action("staging", Target.for_place(scene, place)) for place in ("inn", "town"))
    assert queue.start_generation(job, inn, None, exclusive=False) is None
    assert edited() == [204, 204]
    # A request that doesn't say which could be about that one. The location can go, as what isn't a staging's can.
    assert client.put(path + "/slots/staging/seed", json={"seed": None}).status_code == 409
    assert client.delete(f"/projects/{project_id}/locations/inn").status_code == 204

    queue.finish_generation(job, inn, done=True)
    assert queue.start_generation(job, town, None, exclusive=False) is None
    assert edited() == [409, 409]

    # A place named for an output that has none doesn't let a file in over the one being made.
    queue.finish_generation(job, town, done=True)
    keyframe = Action("keyframe", Target.for_shot(scene, "shot_01"))
    assert queue.start_generation(job, keyframe, None, exclusive=False) is None
    sent = client.post(path + "/slots/keyframe/takes", params={"shot": "shot_01", "location": "town"},
                       files={"file": ("a.png", png(64, 36, (1, 2, 3)), "image/png")})
    assert sent.status_code == 409


def test_a_staging_that_doesnt_fit_is_told_what_putting_it_would_say(client, pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    path = f"/projects/{project_id}/scenes/{scene}/staging"
    pipeline.run(project_id, scene, "script")
    produce(pipeline, project_id, scene)
    staging = pipeline.staging_of(project_id, scene)
    outside = with_camera(staging, "shot_01", position=(3, -2, 1.5)).model_copy(update={"cast": staging.cast[:1]})
    body = outside.model_dump(mode="json")

    checked = client.post(path + "/check", json=body)

    assert (checked.status_code, checked.json()["out_of_date"]) == (200, [])
    assert "Shot 1's camera is outside the room" in checked.json()["problems"]
    refused = client.put(path, json=body)
    assert refused.status_code == 400
    assert "; ".join(checked.json()["problems"]) == refused.json()["detail"]


def test_a_staging_is_checked_only_where_there_can_be_one(client, pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    path = f"/projects/{project_id}/scenes/{scene}/staging/check"
    refused = client.post(path, json={"location": "town"})
    assert (refused.status_code, refused.json()["detail"]) == (409, "Scene 1 has no script yet")
    # Before the scene is staged there's nothing made from a staging, so nothing to put out of date.
    pipeline.run(project_id, scene, "script")
    assert client.post(path, json={"location": "town"}).json() == {
        "problems": ["Shots 1, 2, 3 have no camera"], "out_of_date": [], "take": None}

    pipeline.set_workflow(project_id, "film", {})
    refused = client.post(path, json={"location": "town"})
    unstaged = client.put(path.removesuffix("/check"), json={"location": "town"})
    assert (refused.status_code, refused.json()) == (unstaged.status_code, unstaged.json())
    assert refused.status_code == 400


def test_more_than_60_props_are_refused(client, pipeline, project_id):
    scene = pipeline.new_scene(project_id)
    path = f"/projects/{project_id}/scenes/{scene}/staging"
    prop = {"prop": "cup", "size": [0.1, 0.1, 0.1], "center": [1, 1, 1]}
    people = [{"character": "hero", "position": [1, 1]}] * 61
    camera = {"position": [1, 1, 1], "look_at": [2, 2, 1]}
    for sent, told in (({"props": [prop] * 61}, "at most 60 items"), ({"cast": people}, "at most 60 items"),
                       ({"shots": {"shot_01": {"camera": camera, "moved": people}}}, "moves at most 60 people")):
        for refused in (client.post(path + "/check", json={"location": "town", **sent}),
                        client.put(path, json={"location": "town", **sent})):
            assert refused.status_code == 422
            assert told in refused.json()["detail"][0]["msg"]


def test_a_saved_staging_with_more_than_60_props_is_still_read(client, pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    pipeline.run(project_id, scene, "script")
    cup = pipeline.add_prop(project_id, name="Cup", description="A tin cup")

    def crowded(prompt):
        placed = {"prop": cup.id, "size": [0.1, 0.1, 0.1], "center": [1, 1, 1]}
        return staging_for(prompt) | {"props": [placed] * 61}

    answer = kit.handlers[ModelType.TEXT]
    kit.handlers[ModelType.TEXT] = lambda prompt: (
        json.dumps(crowded(prompt)) if prompt.startswith(STAGING_PROMPT_OPENING) else answer(prompt))
    produce(pipeline, project_id, scene)

    path = f"/projects/{project_id}/scenes/{scene}/staging"
    for address in (path, path + "/parts", f"/projects/{project_id}/scenes/{scene}/shots/shot_01/view"):
        assert client.get(address).status_code == 200, address
    assert len(client.get(path).json()["props"]) == 61


def test_the_set_prompt_names_the_locations_images(pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    pipeline.run(project_id, scene, "script")
    pipeline.add_extra_image(project_id, "location", "town", "Seen from the bar")
    produce(pipeline, project_id, scene)
    [prompt] = [each for each in kit.calls_of(ModelType.TEXT) if each.startswith(set_step.SET_PROMPT_OPENING)]
    assert "The place: Town. A dusty town square" in prompt
    # The kit's text model reads no images, so the set is built from the words.
    assert "There are no reference images" in prompt
    [staged] = [each for each in kit.calls_of(ModelType.TEXT) if each.startswith(staging_step.STAGING_PROMPT_OPENING)]
    assert "- hero: Hero, A tired traveller" in staged


def test_the_api_makes_and_changes_sets_and_stagings(client, worker, pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    pipeline.run(project_id, scene, "script")
    scene_path = f"/projects/{project_id}/scenes/{scene}"
    town = f"/projects/{project_id}/assets/location/town"
    assert client.get(scene_path + "/staging").json() is None
    assert client.get(f"/projects/{project_id}/locations/town/set").json() is None
    # A set waits for the location's main image; then a job makes it.
    pipeline.generate_asset(project_id, "location", "town")
    job = client.post(town + "/jobs", params={"step": "set"}).json()
    assert job["step"] == "set"
    worker.run_once()
    assert client.get(f"/jobs/{job['id']}").json()["status"] == "succeeded"
    assert client.get(town, params={"step": "set"}).json()["status"]["state"] == "done"
    made = client.get(f"/projects/{project_id}/locations/town/set").json()
    assert made["room"] == _SET["room"]
    above = client.get(f"/projects/{project_id}/locations/town/set/view")
    assert above.headers["content-type"] == "image/png"
    # What the client's take panel asks of a set: its cost, and no images to send with a change, which is in words.
    assert client.get(town + "/costs", params={"step": "set"}).json()["output"]["step"] == "set"
    assert client.get(town + "/change-references", params={"step": "set"}).json() == {
        "max": 0, "suggested": {}, "available": [],
    }
    media = {step["name"]: step["media"] for step in client.get("/project-rules").json()["steps"]}
    assert (media["set"], media["staging"], media["script"]) == ("layout", "layout", "script")

    pipeline.run(project_id, scene, "staging")
    staging = client.get(scene_path + "/staging").json()
    staging["cast"][0]["position"] = [99, 1]
    refused = client.put(scene_path + "/staging", json=staging)
    assert refused.status_code == 400 and "Hero is outside the room" in refused.json()["detail"]
    staging["cast"][0]["position"] = [1.0, 3.0]
    assert client.put(scene_path + "/staging", json=staging).status_code == 204
    assert client.get(scene_path + "/staging").json()["cast"][0]["position"] == [1.0, 3.0]
    view = client.get(scene_path + "/shots/shot_01/view")
    assert view.headers["content-type"] == "image/png" and layers.decode(view.content).shape == (864, 1536, 3)
    small = client.get(scene_path + "/shots/shot_01/view", params={"size": 480})
    assert layers.decode(small.content).shape == (270, 480, 3)
    assert client.get(scene_path + "/shots/shot_01/view", params={"size": 5000}).status_code == 422

    # A place that needs no set: its scenes aren't staged, and its set is skipped.
    assert client.put(town + "/settings", params={"step": "set"}, json={"needed": False}).status_code == 204
    assert client.get(town, params={"step": "set"}).json()["status"]["state"] == "skipped"
    assert client.put(town + "/settings", params={"step": "set"}, json={"needed": "maybe"}).status_code == 400


def test_the_images_a_set_is_made_from_are_listed_with_the_scene(pipeline, project_id, kit, store):
    # The staged shots don't send their place's images, so the scene lists them for its set, which waits for them:
    # otherwise neither the images nor the set could be made from the scene.
    store.add_model(Model("kit", "kit-text-sees", ModelType.TEXT, max_reference_images=4))
    pipeline.set_model(project_id, "set", "kit", "kit-text-sees")
    scene = staged_project(pipeline, project_id, kit)
    pipeline.run(project_id, scene, "script")
    extra = pipeline.add_extra_image(project_id, "location", "town", "Seen from the bar")

    statuses = pipeline.status(project_id, scene)
    listed = [status.target.image for status in statuses
              if status.step == "reference_image" and status.target.asset_ref == ("location", "town")]
    assert listed == [None, extra.id]
    [made] = [status for status in statuses if status.step == "set"]
    assert {(action.step, action.target.image) for action in made.waits_for} == {
        ("reference_image", None), ("reference_image", extra.id)}


# Sets on the project's page


TOWN = "/projects/{}/assets/location/town"


def sets_listed(client, project_id):
    """The sets in the project's list of reference images, by location."""
    return {row["target"]["asset_id"]: row for row in client.get(f"/projects/{project_id}/assets").json()
            if row["step"] == "set"}


def set_for_town(pipeline, project_id, kit, cameras=()):
    """Stage the project in 3D before it has a scene, and make its town's image and its set, with these cameras."""
    pipeline.set_workflow(project_id, "film", {"staging": "three_d"})
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(_SET | {"cameras": list(cameras)})
    pipeline.generate_asset(project_id, "location", "town")
    pipeline.generate_asset(project_id, "location", "town", step="set")


def test_the_assets_list_each_places_set_when_staged(client, pipeline, project_id, kit, store):
    # A text model that reads images, so the set waits for its place's.
    store.add_model(Model("kit", "kit-text-sees", ModelType.TEXT, max_reference_images=4))
    pipeline.set_model(project_id, "set", "kit", "kit-text-sees")
    pipeline.add_location(project_id, "Town", "A dusty town square")
    pipeline.add_location(project_id, "Harbour", "Boats at rest")
    assert sets_listed(client, project_id) == {}

    pipeline.set_workflow(project_id, "film", {"staging": "three_d"})
    listed = client.get(f"/projects/{project_id}/assets").json()
    # No scene is staged yet, in either place; the sets come after every image.
    assert [(row["step"], row["target"]["asset_id"]) for row in listed] == [
        ("reference_image", "town"), ("reference_image", "harbour"), ("set", "town"), ("set", "harbour")]
    town = listed[2]
    assert (town["state"], town["ready"]) == ("pending", False)
    assert [(each["step"], each["target"]["asset_id"]) for each in town["waits_for"]] == [("reference_image", "town")]

    set_for_town(pipeline, project_id, kit)
    listed = sets_listed(client, project_id)
    assert {place: (row["state"], row["selected"]) for place, row in listed.items()} == {
        "town": ("done", 1), "harbour": ("pending", None)}


def test_a_set_turned_off_is_still_listed_and_can_be_turned_on(client, pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    produce(pipeline, project_id, scene)
    settings = TOWN.format(project_id) + "/settings"

    def in_the_scene():
        return [status.step for status in pipeline.status(project_id, scene) if status.step == "set"]

    assert in_the_scene() == ["set"]
    assert client.put(settings, params={"step": "set"}, json={"needed": False}).status_code == 204
    off = sets_listed(client, project_id)["town"]
    assert (off["state"], off["settings"], off["takes"], off["selected"]) == ("skipped", {"needed": False}, 1, None)
    assert in_the_scene() == []

    assert client.put(settings, params={"step": "set"}, json={"needed": True}).status_code == 204
    on = sets_listed(client, project_id)["town"]
    assert (on["state"], on["settings"], on["takes"], on["selected"]) == ("done", {"needed": True}, 1, 1)
    assert in_the_scene() == ["set"]
    # Everything made from it is as it was.
    assert set(states(pipeline, project_id, scene).values()) <= {"done", "skipped"}


def test_a_set_turned_on_again_is_the_one_that_was_in_use(client, pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    produce(pipeline, project_id, scene)
    # Another take, changed by hand, is tried, and the first is chosen again.
    set_ = pipeline.set_of(project_id, "town")
    pipeline.edit_set(project_id, "town", set_.model_copy(update={"look": "another square"}))
    pipeline.select_asset_take(project_id, "location", "town", 1, step="set")
    assert set(states(pipeline, project_id, scene).values()) <= {"done", "skipped"}
    settings = TOWN.format(project_id) + "/settings"

    for needed in (False, True):
        assert client.put(settings, params={"step": "set"}, json={"needed": needed}).status_code == 204

    assert sets_listed(client, project_id)["town"]["selected"] == 1
    assert set(states(pipeline, project_id, scene).values()) <= {"done", "skipped"}


FROM_THE_DOOR = {"position": [3.0, 0.3, 1.6], "look_at": [2.8, 8.0, 1.0], "vertical_fov": 40}


def test_a_set_is_seen_from_where_an_images_camera_stood(client, pipeline, project_id, kit):
    pipeline.add_location(project_id, "Town", "A dusty town square")
    above = pipeline.add_extra_image(project_id, "location", "town", "From above")
    stairs = pipeline.add_extra_image(project_id, "location", "town", "From the stairs")
    kit.handlers[ModelType.IMAGE] = lambda request: png(160, 90, (120, 90, 60))
    cameras = [{"image": image, **FROM_THE_DOOR} for image in ("main", stairs.id)]
    set_for_town(pipeline, project_id, kit, cameras)
    path = f"/projects/{project_id}/locations/town/set/view"

    seen = client.get(path, params={"image": "main"})
    assert (seen.status_code, seen.headers["content-type"]) == (200, "image/png")
    # As wide and high as the image, whatever the project's pictures are.
    drawn = layers.empty_view(pipeline.set_of(project_id, "town"), Camera(**FROM_THE_DOOR), (), {}, 1024, 576)
    assert np.array_equal(layers.decode(seen.content), drawn)
    pipeline.upload_asset(project_id, "location", "town", png(90, 120, (120, 90, 60)))
    assert layers.decode(client.get(path, params={"image": "main"}).content).shape == (1024, 768, 3)
    small = client.get(path, params={"image": "main", "size": 200})
    assert layers.decode(small.content).shape == (200, 150, 3)

    def refused(**params):
        answer = client.get(path, params=params)
        return answer.status_code, answer.json()["detail"]

    assert refused(image=above.id) == (
        404, "The set doesn't say where the camera of location Town, image From above stood")
    assert refused(image="gone") == (404, "Town has no image 'gone'")
    assert refused(image=stairs.id) == (409, "No reference images selected for location Town, image From the stairs")
    scene = pipeline.new_scene(project_id)
    assert refused(image="main", scene=scene)[0] == 400


def test_a_set_can_be_seen_small(client, pipeline, project_id, kit):
    pipeline.add_location(project_id, "Town", "A dusty town square")
    set_for_town(pipeline, project_id, kit)
    path = f"/projects/{project_id}/locations/town/set/view"

    assert layers.decode(client.get(path).content).shape == (1024, 1024, 3)
    assert layers.decode(client.get(path, params={"size": 320}).content).shape == (320, 320, 3)
    assert client.get(path, params={"size": 2000}).status_code == 422


def test_the_api_says_what_there_is_to_draw_of_a_set(client, pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    path = f"/projects/{project_id}/locations/town/set/parts"
    refused = client.get(path)
    assert (refused.status_code, refused.json()["detail"]) == (400, "No location 'town' in the bible")
    pipeline.run(project_id, scene, "script")
    refused = client.get(path)
    assert (refused.status_code, refused.json()["detail"]) == (409, "Town has no set yet")
    produce(pipeline, project_id, scene)
    sign = Sign(name="neon", wall="back", at=(2, 8, 2), size=(1, 1), crop=(0, 0, 1, 1))
    pipeline.edit_set(project_id, "town", pipeline.set_of(project_id, "town").model_copy(update={"signs": [sign]}))

    found = client.get(path).json()

    # A staging there without props has the same, and its people.
    staged = client.get(f"/projects/{project_id}/scenes/{scene}/staging/parts").json()
    assert found["take"] == 2
    assert found["parts"][-1]["name"] == "neon"
    assert {each: found[each] for each in ("room", "parts", "look")} == {
        each: staged[each] for each in ("room", "parts", "look")}
    assert set(found) == {"take", "room", "parts", "look"}
