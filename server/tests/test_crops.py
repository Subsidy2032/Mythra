"""Cropping a keyframe: where the box is placed around faces, how a box is cut and enlarged, and telling a shot's
characters apart on the picture they're cropped from."""

import cv2
import numpy as np
import pytest

from server.clients.mock_client.mock_mp4 import png_color
from server.production import crops
from server.production.speaker_faces import Face, characters_in
from server.production.steps.base_step import StepError

WIDE = 16 / 9


def test_one_face_is_framed_half_the_picture_wide_with_it_a_third_of_the_way_down():
    x, y, width = crops.frame([(604, 324, 676, 396)], 1280, 720, WIDE)

    assert (x, y, width) == (320 / 1280, 240 / 720, 0.5)


def test_faces_far_apart_are_all_framed():
    faces = [(100, 300, 160, 360), (1000, 280, 1060, 340)]

    x, y, width = crops.frame(faces, 1280, 720, WIDE)

    left, top, right, bottom = crops.pixel_box((x, y, width), 1280, 720, WIDE)
    assert left <= 100 - 60 and right >= 1060 + 60
    assert top <= 280 and bottom >= 360
    assert (right - left) / (bottom - top) == pytest.approx(WIDE, abs=0.01)


def test_a_box_near_an_edge_stays_inside_the_picture():
    x, y, width = crops.frame([(10, 5, 60, 55)], 1280, 720, WIDE)

    assert (x, y) == (0, 0)
    assert width == 0.5


def test_faces_too_big_for_any_crop_frame_the_whole_picture():
    assert crops.frame([(200, 100, 1000, 700)], 1280, 720, WIDE) == (0, 0, 1)


def test_a_picture_of_another_shape_keeps_the_boxes_shape():
    # A square picture, cropped at 16:9: no wider than the picture.
    x, y, width = crops.frame([(400, 400, 600, 600)], 1000, 1000, WIDE)

    left, top, right, bottom = crops.pixel_box((x, y, width), 1000, 1000, WIDE)
    assert right - left == 1000
    assert bottom - top == round(1000 / WIDE)


def quadrants(width: int = 1280, height: int = 720) -> bytes:
    """A PNG whose four quarters are red, green, blue and white, from the top left, clockwise."""
    image = np.zeros((height, width, 3), np.uint8)
    image[: height // 2, : width // 2] = (0, 0, 255)
    image[: height // 2, width // 2 :] = (0, 255, 0)
    image[height // 2 :, width // 2 :] = (255, 0, 0)
    image[height // 2 :, : width // 2] = (255, 255, 255)
    return cv2.imencode(".png", image)[1].tobytes()


def decoded(png: bytes) -> np.ndarray:
    image = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    assert image is not None
    return image


def test_a_crop_is_enlarged_to_the_pictures_size():
    cropped = crops.crop_keyframe(quadrants(), (0.5, 0.5, 0.5), WIDE)

    image = decoded(cropped)
    assert image.shape[:2] == (720, 1280)
    # The bottom right quarter: all blue.
    assert png_color(cropped) == (0, 0, 255)
    assert tuple(image[719, 1279]) == (255, 0, 0)


def test_a_crop_of_a_picture_of_another_shape_comes_out_at_the_projects():
    cropped = crops.crop_keyframe(quadrants(1000, 1000), (0, 0, 0.5), WIDE)

    image = decoded(cropped)
    assert image.shape[:2] == (562, 1000)


def test_an_unreadable_keyframe_fails_saying_so():
    with pytest.raises(StepError, match="isn't an image that can be read"):
        crops.crop_keyframe(b"not a picture", (0, 0, 0.5), WIDE)


def person(*weights: float) -> np.ndarray:
    vector = np.array(weights + (0.0,) * (4 - len(weights)), dtype=np.float32)
    return vector / np.linalg.norm(vector)


HERO, STRANGER, BARMAN = person(1), person(0, 1), person(0, 0, 1)


def face(x: float, who: np.ndarray) -> Face:
    return Face(x, 100, 40, 40, 0.95, who)


def test_each_character_is_found_by_the_face_most_like_them():
    faces = [face(100, STRANGER), face(500, HERO), face(900, BARMAN)]

    found = characters_in(faces, {"hero": [HERO]}, [[STRANGER], [BARMAN]], 1280, 720)

    assert found == {"hero": (500, 100, 540, 140)}


def test_a_face_more_like_someone_else_isnt_taken_for_a_character():
    # Somewhat like the hero, but more like the stranger.
    faces = [face(100, person(0.6, 0.8))]

    assert characters_in(faces, {"hero": [HERO]}, [[STRANGER]], 1280, 720) == {}


def test_a_character_with_two_faces_like_them_gets_the_one_most_like_them():
    faces = [face(100, person(1, 0.5)), face(500, HERO)]

    assert characters_in(faces, {"hero": [HERO]}, [], 1280, 720) == {"hero": (500, 100, 540, 140)}
