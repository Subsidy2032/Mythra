"""Staging in 3D: a location's set, a scene's staging, each staged shot's plate, and its keyframe drawn in layers (see
Staging in docs/api.md). The renderer and the layers are checked on small fixed sets and synthetic pictures; a whole
staged scene is made on the kit platform, whose text model answers as the mock does and whose image model gives back
the picture it's asked to work on, as an image model that edits keeps what it isn't asked to change."""

import json

import numpy as np
import pytest
from conftest import produce, script_dict, shot, states

from server.clients.mock_client.mock_text_client import _SET, SET_PROMPT_OPENING, STAGING_PROMPT_OPENING, staging_for
from server.constants.ai_platforms import ModelType
from server.production import layers, render
from server.production.models import Project, Script
from server.production.pipeline import StepFailedError
from server.production.staging import (
    Camera,
    Person,
    Placement,
    Room,
    Set,
    Shape,
    ShotStaging,
    Staging,
    check_staging,
    look_picture,
    seen_from,
)
from server.production.steps import set_step, staging_step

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
    picture = layers.set_view(back, {}, 200, 200)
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


def staged_project(pipeline, project_id, kit, *, staging=staging_for):
    """Stage the project in 3D, with a scene of three shots in one place: two people, one, and no one."""
    pipeline.set_workflow(project_id, "film", {"staging": "three_d"})
    script = script_dict(
        shots=[shot(TWO, characters=["hero", "ada"], location="town"), shot(ADA, characters=["ada"], location="town"),
               shot(EMPTY, location="town")],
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
    assert current[("set", "town")] == current[("staging", None)] == "done"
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


def test_moving_someone_puts_their_keyframes_out_of_date_but_not_the_plates(pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    produce(pipeline, project_id, scene)
    staging = pipeline.staging_of(project_id, scene)
    moved = Person(character="ada", position=(1.5, 3.0), facing=180)
    shots = dict(staging.shots) | {"shot_02": staging.shots["shot_02"].model_copy(update={"moved": [moved]})}
    pipeline.edit_staging(project_id, scene, staging.model_copy(update={"shots": shots}))

    current = states(pipeline, project_id, scene)
    assert current[("staging", None)] == "done"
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


def test_a_place_without_a_set_is_drawn_as_without_staging(pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    pipeline.run(project_id, scene, "script")
    pipeline.set_asset_settings(project_id, "location", "town", {"needed": False}, step="set")
    produce(pipeline, project_id, scene)

    current = states(pipeline, project_id, scene)
    assert ("staging", None) not in current and ("plate", "shot_01") not in current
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
    # The staging is made from the set, so it's out of date now.
    assert states(pipeline, project_id, scene)[("staging", None)] == "stale"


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

    # A place that needs no set: its scenes aren't staged, and its set is skipped.
    assert client.put(town + "/settings", params={"step": "set"}, json={"needed": False}).status_code == 204
    assert client.get(town, params={"step": "set"}).json()["status"]["state"] == "skipped"
    assert client.put(town + "/settings", params={"step": "set"}, json={"needed": "maybe"}).status_code == 400
