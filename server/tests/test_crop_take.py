"""Cropping a take of a shot's keyframe or end frame into a new take of the same output (Pipeline.crop_take), to frame
it tighter, without calling the image model.

The fake image model draws a picture of 80-pixel blocks, each its own colour (blocks, from test_cropped_shots), so a
crop's top-left pixel says where it was cut from.
"""

import json

import pytest
from conftest import produce, script_dict, shot, states
from test_cropped_shots import HEIGHT, WIDTH, block_at, blocks, size_of

from server.clients.mock_client.mock_mp4 import png_color
from server.constants.ai_platforms import ModelType
from server.production.crops import Crop
from server.production.models import TakeInput

HALF = Crop(x=0.5, y=0.5, width=0.5)


@pytest.fixture
def produced(pipeline, project_id, kit):
    """Scene 1, made whole with the default script (the town, then the hero saying a line), its pictures blocks."""
    kit.handlers[ModelType.IMAGE] = lambda request: blocks()
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene, marked=True)
    return scene


def test_a_keyframe_take_is_cropped_into_a_new_take_in_use(pipeline, project_id, kit, produced):
    kit.calls.clear()

    pipeline.crop_take(project_id, produced, "keyframe", 1, HALF, shot="shot_02")

    assert kit.calls_of(ModelType.IMAGE) == []
    slot = pipeline.slot(project_id, produced, "keyframe", shot="shot_02")
    new = slot.takes[-1]
    assert (slot.selected, new.number, new.source, new.seed, new.model, new.prompt) == (2, 2, "cropped", None, None, "")
    assert new.inputs == [TakeInput(output="keyframe/shot_02", take=1)]
    data = pipeline.read_take(project_id, produced, "keyframe", shot="shot_02")
    # The piece from the middle, enlarged back to the take's size.
    assert size_of(data) == (WIDTH, HEIGHT)
    assert png_color(data) == block_at(640, 360)
    # The take it was cut out of is as it was.
    assert png_color(pipeline.read_take(project_id, produced, "keyframe", shot="shot_02", take=1)) == block_at(0, 0)


def test_a_cropped_take_is_done_and_puts_what_its_made_into_out_of_date(pipeline, project_id, produced):
    pipeline.crop_take(project_id, produced, "keyframe", 1, HALF, shot="shot_02")

    shot_states = states(pipeline, project_id, produced)
    assert (shot_states[("keyframe", "shot_02")], shot_states[("video", "shot_02")]) == ("done", "stale")
    # The speaker was marked on the take it was cut out of.
    lipsync = next(status for status in pipeline.status(project_id, produced)
                   if (status.step, status.target.shot) == ("lipsync", "shot_02"))
    assert "mark it again" in lipsync.needs


def test_a_cropped_take_can_be_cropped_again(pipeline, project_id, produced):
    pipeline.crop_take(project_id, produced, "keyframe", 1, HALF, shot="shot_02")
    pipeline.crop_take(project_id, produced, "keyframe", 2, Crop(x=0, y=0, width=0.5), shot="shot_02")

    new = pipeline.slot(project_id, produced, "keyframe", shot="shot_02").takes[-1]
    assert new.inputs == [TakeInput(output="keyframe/shot_02", take=2)]
    # The top left quarter of the middle piece.
    assert png_color(pipeline.read_take(project_id, produced, "keyframe", shot="shot_02")) == block_at(640, 360)


def test_an_end_frame_take_is_cropped_too(pipeline, project_id, kit):
    script = script_dict(shots=[shot("The hero walks in", characters=["hero"], location="town",
                                     last_frame="The hero at the bar")])
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    kit.handlers[ModelType.IMAGE] = lambda request: blocks()
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene)

    pipeline.crop_take(project_id, scene, "end_frame", 1, HALF, shot="shot_01")

    new = pipeline.slot(project_id, scene, "end_frame", shot="shot_01").selected_take()
    assert (new.number, new.source, new.inputs) == (2, "cropped", [TakeInput(output="end_frame/shot_01", take=1)])
    assert png_color(pipeline.read_take(project_id, scene, "end_frame", shot="shot_01")) == block_at(640, 360)


def test_only_a_shots_stills_are_cropped(pipeline, project_id, produced):
    with pytest.raises(ValueError, match="only a shot's keyframe and end frame"):
        pipeline.crop_take(project_id, produced, "voice", 1, HALF, shot="shot_02")
    with pytest.raises(LookupError, match="no take 9"):
        pipeline.crop_take(project_id, produced, "keyframe", 9, HALF, shot="shot_02")


def test_a_take_that_isnt_a_picture_isnt_cropped(pipeline, project_id, produced):
    # As a take uploaded before uploads were checked can be.
    pipeline.take_path(project_id, produced, "keyframe", shot="shot_02").write_bytes(b"not a picture")

    with pytest.raises(ValueError, match="isn't an image that can be read"):
        pipeline.crop_take(project_id, produced, "keyframe", 1, HALF, shot="shot_02")
    assert pipeline.slot(project_id, produced, "keyframe", shot="shot_02").selected == 1


def test_a_crop_runs_inside_the_picture():
    with pytest.raises(ValueError, match="right edge of the picture"):
        Crop(x=0.6, y=0, width=0.5)
