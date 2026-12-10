"""Cropped shots: a shot that matches an earlier one can have its keyframe cut out of that shot's keyframe, the same
moment from nearer, without calling the image model.

The fake image model draws a picture of 80-pixel blocks, each its own colour, so a crop's top-left pixel says where
it was cut from; the faces it's placed around are the ones found_characters (conftest) says are there.
"""

import json
import struct

import cv2
import numpy as np
import pytest
from conftest import produce, script_dict, shot, states

from server.clients.mock_client.mock_mp4 import png_color
from server.constants.ai_platforms import ModelType
from server.production.models import TakeInput
from server.production.pipeline import StepFailedError
from server.production.steps.base_step import StepError

WIDE = "The hero and the stranger at the bar"
CLOSE = "The hero lifts his glass"
WIDTH, HEIGHT, BLOCK = 1280, 720, 80


def blocks(width: int = WIDTH, height: int = HEIGHT) -> bytes:
    """A PNG of BLOCK-pixel squares, the one at column x and row y coloured (16x, 16y, 200) in RGB."""
    rows, columns = np.indices((height, width)) // BLOCK
    image = np.stack([np.full((height, width), 200), rows * 16, columns * 16], axis=-1).astype(np.uint8)
    return cv2.imencode(".png", image)[1].tobytes()


def block_at(x: int, y: int) -> tuple[int, int, int]:
    """The colour of the block a pixel of blocks() is in."""
    return x // BLOCK * 16, y // BLOCK * 16, 200


def size_of(png: bytes) -> tuple[int, int]:
    return struct.unpack(">II", png[16:24])


def two_shots(*, crop=True, close_characters=("hero",), **close):
    """A wide shot of the hero and the stranger, and a closer one cropped out of it, as the script model writes it."""
    return (
        shot(WIDE, characters=["hero", "stranger"], location="town"),
        shot(CLOSE, characters=list(close_characters), location="town", match_shot=1, crop=crop, **close),
    )


def scripted(kit, *shots):
    stranger = {"id": "stranger", "name": "Stranger", "description": "A man in a long coat"}
    hero = {"id": "hero", "name": "Hero", "description": "A tired traveller"}
    script = script_dict(shots=list(shots), new_characters=[hero, stranger])
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    kit.handlers[ModelType.IMAGE] = lambda request: blocks()


@pytest.fixture
def made(pipeline, project_id, kit):
    """Scene 1 with the wide shot and the one cropped out of it, made whole."""
    scripted(kit, *two_shots())
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene)
    return scene


def keyframe(pipeline, project_id, scene, shot_id="shot_02"):
    take = pipeline.slot(project_id, scene, "keyframe", shot=shot_id).selected_take()
    return take, pipeline.read_take(project_id, scene, "keyframe", shot=shot_id)


def test_a_cropped_keyframe_is_cut_out_of_the_matched_one_around_its_characters(
    pipeline, project_id, kit, made, found_characters
):
    take, data = keyframe(pipeline, project_id, made)

    # The image model drew the wide shot's keyframe, and not this one.
    drawn = [request.prompt.split("\n")[0] for request in kit.calls_of(ModelType.IMAGE)]
    assert WIDE in drawn
    assert CLOSE not in drawn
    assert (take.source, take.seed, take.model, take.prompt) == ("cropped", None, None, "")
    assert take.inputs[0] == TakeInput(output="keyframe/shot_01", take=1)
    # The hero's face is 72 pixels in the middle: the box is half the picture wide, the face a third of the way
    # down, enlarged back to the picture's size.
    assert size_of(data) == (WIDTH, HEIGHT)
    assert png_color(data) == block_at(320, 240)
    # The hero was looked for against the stranger, who's in the wide shot.
    [call] = found_characters.calls
    assert list(call.looked_for) == ["hero"]
    assert len(call.others) == 1


def test_a_cropped_keyframe_waits_for_the_keyframe_its_cut_from_and_goes_stale_with_it(pipeline, project_id, made):
    dependents = pipeline.dependents(project_id, made, "keyframe", shot="shot_01")
    assert ("keyframe", "shot_02") in [(action.step, action.target.shot) for action in dependents]

    pipeline.upload(project_id, made, "keyframe", blocks(1920, 1080), shot="shot_01")

    assert states(pipeline, project_id, made, "keyframe")[("keyframe", "shot_02")] == "stale"
    pipeline.run(project_id, made, "keyframe", shot="shot_02")
    take, _ = keyframe(pipeline, project_id, made)
    assert take.inputs[0] == TakeInput(output="keyframe/shot_01", take=2)


def test_a_drawn_crop_is_cut_where_its_drawn(pipeline, project_id, made, found_characters):
    pipeline.set_settings(project_id, made, "keyframe", {"crop": {"x": 0.5, "y": 0.5, "width": 0.5}}, shot="shot_02")

    assert states(pipeline, project_id, made, "keyframe")[("keyframe", "shot_02")] == "stale"
    found_characters.calls.clear()
    pipeline.run(project_id, made, "keyframe", shot="shot_02")

    take, data = keyframe(pipeline, project_id, made)
    assert take.number == 2
    assert png_color(data) == block_at(640, 360)
    assert size_of(data) == (WIDTH, HEIGHT)
    # A drawn crop isn't placed by anyone's face, nor made from their reference images.
    assert found_characters.calls == []
    assert [each.output for each in take.inputs] == ["keyframe/shot_01"]


def test_a_crop_drawn_past_the_bottom_is_moved_inside(pipeline, project_id, made):
    pipeline.set_settings(project_id, made, "keyframe", {"crop": {"x": 0.0, "y": 0.9, "width": 0.5}}, shot="shot_02")
    pipeline.run(project_id, made, "keyframe", shot="shot_02")

    _, data = keyframe(pipeline, project_id, made)
    assert png_color(data) == block_at(0, HEIGHT - 360)


def test_a_crop_can_only_be_drawn_on_a_cropped_shot(pipeline, project_id, made):
    with pytest.raises(ValueError, match="isn't cropped out of another shot's keyframe"):
        pipeline.set_settings(project_id, made, "keyframe", {"crop": {"x": 0, "y": 0, "width": 0.5}}, shot="shot_01")


def test_a_crop_whose_characters_arent_found_fails_saying_so(pipeline, project_id, kit, found_characters):
    found_characters.boxes = {}
    scripted(kit, *two_shots())
    scene = pipeline.new_scene(project_id)

    with pytest.raises(StepFailedError, match="Hero wasn't found on Shot 1's keyframe; draw the crop on it"):
        produce(pipeline, project_id, scene)


def test_a_cropped_shot_without_anyone_in_it_needs_the_crop_drawn(pipeline, project_id, kit):
    scripted(kit, *two_shots(close_characters=()))
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene)

    [status] = [each for each in pipeline.status(project_id, scene)
                if each.step == "keyframe" and each.target.shot == "shot_02"]
    assert status.needs == "Draw the crop on Shot 1's keyframe: the shot has no one to frame"
    assert status.state == "pending"


def test_a_seed_set_for_the_image_model_doesnt_make_a_crop_stale(pipeline, project_id, made):
    pipeline.set_seed(project_id, made, "keyframe", 7, shot="shot_02")

    assert states(pipeline, project_id, made, "keyframe")[("keyframe", "shot_02")] == "done"


def test_a_cropped_take_can_be_changed_by_the_image_model(pipeline, project_id, kit, made):
    _, cropped = keyframe(pipeline, project_id, made)
    action = pipeline.change_action(project_id, made, "keyframe", 1, shot="shot_02")
    before = len(kit.calls_of(ModelType.IMAGE))

    pipeline.change_take(project_id, made, action, take=1, change="Sharpen it")

    request = kit.calls_of(ModelType.IMAGE)[before]
    assert request.reference_images[0] == cropped
    assert request.aspect_ratio == "16:9"
    take, _ = keyframe(pipeline, project_id, made)
    assert take.source == "changed"


def test_a_cropped_keyframe_costs_nothing(priced, project_id, kit):
    scripted(kit, *two_shots())
    scene = priced.new_scene(project_id)
    produce(priced, project_id, scene)

    costs = priced.output_costs(project_id, scene, "keyframe", "shot_02")
    assert costs.output.spent.cost == 0
    assert costs.output.per_take in (None, 0)


def test_where_a_crop_is_placed_is_said_before_it_runs(pipeline, project_id, made):
    found = pipeline.found_crop(project_id, made, "shot_02")

    assert (found.source, found.take, found.message) == ("shot_01", 1, None)
    assert found.box == (0.25, 240 / HEIGHT, 0.5, 0.5)
    with pytest.raises(ValueError, match="isn't cropped"):
        pipeline.found_crop(project_id, made, "shot_01")


def test_a_cropped_shot_needs_a_shot_to_crop_from(pipeline, project_id, kit):
    scripted(kit, *two_shots())
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    script = pipeline.script(project_id, scene).model_copy(deep=True)
    script.shots[1].match_shot = None

    with pytest.raises(StepError, match="Shot 2 is cropped, so it needs a shot to crop from"):
        pipeline.edit_script(project_id, scene, script)


def test_the_script_is_asked_whether_a_matched_shot_is_cropped(pipeline, project_id, kit):
    scripted(kit, *two_shots())
    pipeline.run(project_id, pipeline.new_scene(project_id), "script")

    [prompt] = kit.calls_of(ModelType.TEXT)
    assert '"crop": false' in prompt
    assert "Set crop to true as well" in prompt
    # It's told how close a crop can come, and to prefer one where it fits.
    assert "at most about twice as close as the earlier picture" in prompt
    assert "prefer that shot's angle and crop it" in prompt
    # It matches the latest shot like the picture it opens on, so a crop isn't ruled out by an earlier moment.
    assert "match the latest whose picture is most like the one this shot opens on" in prompt
    assert "what happens after it is acted out by the video" in prompt


def test_the_api_says_where_a_crop_is_placed_and_takes_one_drawn(client, made):
    scene = f"/projects/test-movie/scenes/{made}"

    found = client.get(scene + "/slots/keyframe/crop", params={"shot": "shot_02"}).json()
    assert found == {"source": "shot_01", "take": 1, "box": [0.25, 240 / HEIGHT, 0.5, 0.5], "message": None}
    drawn = client.get(scene + "/slots/keyframe/crop", params={"shot": "shot_01"})
    assert drawn.status_code == 400

    path = scene + "/slots/keyframe/settings"
    too_narrow = client.put(path, params={"shot": "shot_02"}, json={"crop": {"x": 0, "y": 0, "width": 0.1}})
    past_the_edge = client.put(path, params={"shot": "shot_02"}, json={"crop": {"x": 0.8, "y": 0, "width": 0.5}})
    assert (too_narrow.status_code, past_the_edge.status_code) == (400, 400)
    moved = client.put(path, params={"shot": "shot_02"}, json={"crop": {"x": 0.1, "y": 0, "width": 0.5}})
    assert moved.status_code == 204
    settings = client.get(scene + "/slots/keyframe", params={"shot": "shot_02"}).json()["settings"]
    assert settings == {"crop": {"x": 0.1, "y": 0, "width": 0.5}}
    assert client.put(path, params={"shot": "shot_02"}, json={}).status_code == 204
    assert client.get("/project-rules").json()["min_crop_width"] == 0.2
