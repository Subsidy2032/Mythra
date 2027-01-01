"""What there is to draw of a staged scene (server/production/parts.py), said once for the server's renderer and for the
browser, and the scene both are held to (stage_scene.py)."""

import pytest
from pydantic_core import to_jsonable_python
from stage_scene import PROJECT, SCENE, SET, STAGING, current, staging_parts

from server.production.models import Prop
from server.production.parts import (
    COLOURS,
    EXTRA_COLOUR,
    Box,
    Capsule,
    Cylinder,
    Seat,
    WallPicture,
    limbs,
    of_location,
    of_set,
    of_staging,
)
from server.production.staging import CHAIR_HEIGHT, Extra, Person, Set, ShotStaging, Staging

BOTH = {"shot_01": ["mara"], "shot_02": ["mara"]}


def test_the_shared_scene_is_drawn_as_it_says():
    views = current()["views"]

    for drawn, said in zip(views, SCENE["views"], strict=True):
        assert {**drawn, "points": [], "rays": [], "mean": []} == {**said, "points": [], "rays": [], "mean": []}
        assert drawn["mean"] == pytest.approx(said["mean"], abs=0.05)
        for point, place in zip(drawn["points"], said["points"], strict=True):
            assert (point["at"], point["falls"]) == (place["at"], pytest.approx(place["falls"], abs=1e-6))
        for ray, seen in zip(drawn["rays"], said["rays"], strict=True):
            assert (ray["pixel"], ray["sees"]) == (seen["pixel"], seen["sees"])
            assert ray["distance"] == pytest.approx(seen["distance"], abs=1e-6), seen
            assert ray["normal"] == pytest.approx(seen["normal"], abs=1e-6), seen
            # Rounded to a whole colour, and to a pixel of the wall's image, so the last decimals can turn them by one.
            assert ray["drawn"] == pytest.approx(seen["drawn"], abs=1), seen
            assert ray.get("spot") == pytest.approx(seen.get("spot"), abs=1.5 / 256), seen


def test_every_part_of_the_shared_scene_is_seen():
    inputs = SCENE["inputs"]
    there = {"room", *(shape["name"] for shape in inputs["set"]["shapes"]), "Radio", "Mara", "visitor",
             *(sign["name"] for sign in inputs["set"]["signs"])}
    assert {ray["sees"] for view in SCENE["views"] for ray in view["rays"]} == there


def test_the_shared_scenes_parts_are_what_the_api_says():
    assert to_jsonable_python(staging_parts()) == SCENE["parts"]


def test_a_set_alone_has_the_same_parts():
    found = to_jsonable_python(of_location(SET, SCENE["inputs"]["images"], 3))

    # All but the radio, which the staging put there.
    said = SCENE["parts"]
    assert found == {"take": 3, "room": said["room"], "look": said["look"],
                     "parts": [part for part in said["parts"] if part["name"] != "Radio"]}
    assert len(found["parts"]) == len(said["parts"]) - 1


def test_someone_a_shot_moves_is_moved_there_alone():
    shots = staging_parts().shots

    mara = {shot: [(each.position, each.facing) for each in people if each.character == "mara"]
            for shot, people in shots.items()}
    assert mara == {"shot_01": [((1.2, 3.0), 150)], "shot_02": [((1.9, 2.4), 40)]}
    # Someone in no shot isn't drawn, though the staging places them, and extras are in every shot.
    alone = of_staging(PROJECT, SET, STAGING, {"shot_01": []}, {}, 1)
    assert {shot: [each.name for each in people] for shot, people in alone.shots.items()} == {"shot_01": ["visitor"]}


def test_what_can_be_sat_on_comes_with_its_height():
    """Not a bench's back, a table's leg or a stand, which are too narrow, nor what's too high or too low."""
    found = parts_of([
        shape("back", (1, 0.1, 1.1), (1, 0.6, 0.55)),
        shape("bench", (1, 0.4, 0.4504), (1, 1, 0.2252)),
        shape("leg", (0.1, 0.1, 0.7), (3, 3, 0.35)),
        shape("table", (0.8, 0.8, 0.05), (3, 3, 0.725)),
        shape("wardrobe", (1, 0.6, 2), (1, 5, 1)),
        shape("rug", (2, 2, 0.02), (3, 3, 0.01)),
        shape("lamp", (0.4, 0.4, 0.3), (3, 3, 2.5), "cylinder"),
        shape("stand", (0.2, 0.2, 0.9), (3, 5, 0.45), "cylinder"),
        shape("stool", (0.35, 0.35, 0.75), (2, 5, 0.375), "cylinder"),
    ])

    assert found.seats == (Seat(1, 0.45), Seat(3, 0.75), Seat(8, 0.75))
    assert [found.parts[seat.part].name for seat in found.seats] == ["bench", "table", "stool"]


def test_there_is_a_body_for_every_seat():
    """So someone can be put on any of them without asking again."""
    found = parts_of([
        shape("counter", (2, 0.6, 1.1), (2, 1, 0.55)),
        shape("stool", (0.35, 0.35, 0.75), (2, 5, 0.375), "cylinder"),
        shape("other stool", (0.35, 0.35, 0.75), (3, 5, 0.375), "cylinder"),
    ])

    assert [(body.pose, body.seat_height) for body in found.bodies] == [
        ("standing", 0), ("sitting", CHAIR_HEIGHT), ("sitting", 0.75), ("sitting", 1.1)]
    assert [body.parts for body in found.bodies] == [limbs(body.pose, body.seat_height) for body in found.bodies]
    assert (found.chair_height, found.shots) == (CHAIR_HEIGHT, {})


def shape(name, size, center, kind="box"):
    return {"name": name, "kind": kind, "size": size, "center": center, "colour": "#808080"}


def parts_of(shapes):
    """What there is to draw of a staging with no one in it, in a set of these shapes."""
    set_ = Set.model_validate({"room": {"width": 4, "depth": 6, "height": 3}, "shapes": shapes})
    return of_staging(PROJECT, set_, Staging(location="lighthouse"), {}, {}, 1)


def test_people_in_one_pose_share_a_body():
    camera = STAGING.shots["shot_01"].camera
    staging = STAGING.model_copy(update={
        "cast": [Person(character="mara", position=(1, 3)), Person(character="ben", position=(2, 3), facing=90)],
        "extras": [Extra(name="on the bench", position=(3, 2), pose="sitting", seat_height=0.45),
                   Extra(name="on a stool", position=(3, 4), pose="sitting", seat_height=0.75)],
        "shots": {"shot_01": ShotStaging(camera=camera), "shot_02": ShotStaging(camera=camera)},
    })
    found = of_staging(PROJECT, SET, staging, {"shot_01": ["ben", "mara"], "shot_02": ["ben"]}, {}, 1)

    assert [(body.pose, body.seat_height) for body in found.bodies] == [
        ("standing", 0), ("sitting", 0.45), ("sitting", 1.0), ("sitting", 0.75)]
    # Each in the colour of their place in the cast, whichever shot they're in; one the bible doesn't have goes by ID.
    assert [(each.name, each.colour, each.body) for each in found.shots["shot_01"]] == [
        ("ben", "#ff3fb4", 0), ("Mara", "#1f62ff", 0), ("on the bench", "#a6a6a6", 1), ("on a stool", "#a6a6a6", 3)]
    ben = found.shots["shot_02"][0]
    assert (ben.name, ben.colour) == ("ben", "#ff3fb4")


def test_a_placed_prop_says_which_it_is():
    """So a client that moves it by hand can tell it from the set's own shapes."""
    found = [each for each in staging_parts().parts if isinstance(each, Box)]

    assert [(each.name, each.prop) for each in found] == [("cabinet", None), ("bench", None), ("Radio", "radio")]


def test_a_prop_that_isnt_placed_comes_as_its_first_placed():
    """Alone, in the bible's order: what's placed already is among the parts."""
    cup, map_ = Prop(id="cup", name="Cup", description="Tin"), Prop(id="map", name="Map", description="Old")
    project = PROJECT.model_copy(update={"props": [cup, *PROJECT.props, map_]})
    found = of_staging(project, SET, STAGING, BOTH, {}, 1)

    # On the floor, in the middle of the room, in a placed prop's own default colour.
    first = {"center": (2, 3, 0.15), "size": (0.3, 0.3, 0.3), "turn": 0, "colour": "#9a8f80"}
    assert found.unplaced == (Box("Cup", prop="cup", **first), Box("Map", prop="map", **first))
    assert [each.prop for each in found.parts if isinstance(each, Box) and each.prop] == ["radio"]


def test_a_sign_whose_image_isnt_there_is_left_out():
    found = of_staging(PROJECT, SET, STAGING, BOTH, {"main": 4}, 1).parts

    assert [(each.name, each.image, each.take) for each in found if isinstance(each, WallPicture)] == [
        ("poster", None, 4), ("clock", None, 4), ("way out", None, 4)]
    assert [each.name for each in found if isinstance(each, Box | Cylinder)] == [
        "cabinet", "post", "bench", "lamp", "Radio"]


def test_the_colours_people_are_drawn_in_stay_as_they_are():
    # Each is in the plan of every keyframe drawn with it, by its place in the cast, and the extras' is told in words.
    assert COLOURS == (("blue", "#1f62ff"), ("pink", "#ff3fb4"), ("green", "#22d34a"), ("purple", "#8f45ff"),
                       ("cyan", "#00d8d8"), ("orange", "#ff8a1c"), ("yellow", "#ffe11a"), ("red", "#ff2626"))
    assert EXTRA_COLOUR == ("light grey", "#a6a6a6")


def test_a_cylinder_goes_by_its_first_size():
    stool = {"name": "stool", "kind": "cylinder", "size": [0.4, 0.9, 0.7], "center": [1, 1, 0.35], "colour": "#333333"}
    _, parts = of_set(Set.model_validate({"room": {"width": 4, "depth": 4, "height": 3}, "shapes": [stool]}))
    assert parts == (Cylinder("stool", (1, 1, 0.35), 0.2, 0.7, "#333333"),)


def test_someone_on_a_low_seat_keeps_their_feet_over_the_floor():
    def feet(seat_height):
        return [limb.end[2] for limb in limbs("sitting", seat_height) if isinstance(limb, Capsule)][-1]

    assert feet(0.2) == 0.05
    assert feet(0.75) == pytest.approx(0.38)
