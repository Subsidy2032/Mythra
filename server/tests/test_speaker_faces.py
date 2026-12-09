"""Finding a shot's speaker in its video: linking faces into tracks, telling the speaker apart, and the face models.

The faces here are made up, with embeddings chosen to be alike or not, since the fake platforms' pictures have no
faces; one test runs the real models on a picture without any.
"""

import struct
import zlib

import numpy as np
import pytest

from server.clients.mock_client.mock_mp4 import mp4, panning
from server.production import speaker_faces
from server.production.speaker_faces import Face, Found, Frames, NoReferenceFace

# The real one: conftest replaces it in every test with one that finds the speaker in the middle of every frame.
find_speaker = speaker_faces.find_speaker


def person(*weights: float) -> np.ndarray:
    """An embedding: a unit vector, so people with the same weights are alike (cosine 1) and others less so."""
    vector = np.array(weights + (0.0,) * (4 - len(weights)), dtype=np.float32)
    return vector / np.linalg.norm(vector)


PRIYA, MARGARET, THOMAS = person(1), person(0, 1), person(0, 0, 1)


def face(x: float, y: float, size: float, who: np.ndarray, score: float = 0.95) -> Face:
    return Face(x, y, size, size, score, who)


def frames(*faces_by_frame: list[Face], width: int = 1280, height: int = 720) -> Frames:
    return Frames(list(faces_by_frame), width, height)


# Tracks


def test_a_face_that_moves_a_little_is_one_track():
    found = frames([face(100, 100, 40, PRIYA)], [face(104, 102, 40, PRIYA)], [face(108, 104, 40, PRIYA)])

    [track] = speaker_faces.tracks(found)

    assert [number for number, _ in track] == [0, 1, 2]


def test_a_face_missed_for_a_frame_or_two_continues_its_track():
    found = frames([face(100, 100, 40, PRIYA)], [], [], [face(102, 100, 40, PRIYA)])

    assert [[number for number, _ in track] for track in speaker_faces.tracks(found)] == [[0, 3]]


def test_a_cut_to_another_face_in_the_same_place_starts_a_new_track():
    # Thomas in the wide shot, then Margaret's close-up after a cut, overlapping where he was.
    found = frames([face(343, 147, 47, THOMAS)], [face(329, 149, 72, MARGARET)])

    assert len(speaker_faces.tracks(found)) == 2


def test_faces_far_apart_are_separate_tracks():
    found = frames([face(100, 100, 40, PRIYA), face(800, 100, 40, MARGARET)],
                   [face(102, 100, 40, PRIYA), face(802, 100, 40, MARGARET)])

    tracks = speaker_faces.tracks(found)

    assert sorted(len(track) for track in tracks) == [2, 2]
    assert {track[0][1].x for track in tracks} == {100, 800}


# Likeness


def test_a_track_is_judged_by_its_better_views():
    # Turned away for half the shot: those views look like no one.
    faces = [face(0, 0, 40, PRIYA)] * 3 + [face(0, 0, 40, person(0, 0, 0, 1))] * 3

    assert speaker_faces.likeness(faces, [PRIYA]) == pytest.approx(1.0)


def test_likeness_takes_the_closest_of_several_references():
    assert speaker_faces.likeness([face(0, 0, 40, PRIYA)], [MARGARET, PRIYA]) == pytest.approx(1.0)
    assert speaker_faces.likeness([face(0, 0, 40, PRIYA)], []) == -1.0


# Choosing the speaker


def test_the_speaker_is_the_track_most_like_their_references_in_each_frame():
    found = frames(
        [face(100, 100, 40, PRIYA), face(800, 100, 40, MARGARET)],
        [face(101, 100, 40, PRIYA), face(801, 100, 40, MARGARET)],
    )

    assert speaker_faces.speaker_boxes(found, [PRIYA], [[MARGARET]]) == [(100, 100, 140, 140), (101, 100, 141, 140)]
    assert speaker_faces.speaker_boxes(found, [MARGARET], [[PRIYA]]) == [(800, 100, 840, 140), (801, 100, 841, 140)]


def test_the_speaker_is_followed_across_a_cut():
    # A wide shot of everyone, then a two-shot where Priya is closer.
    wide = [face(853, 168, 36, PRIYA), face(232, 210, 45, MARGARET), face(358, 146, 38, THOMAS)]
    close = [face(822, 83, 124, PRIYA), face(329, 149, 72, MARGARET)]

    boxes = speaker_faces.speaker_boxes(frames(wide, wide, close, close), [PRIYA], [[MARGARET]])

    assert boxes == [(853, 168, 889, 204)] * 2 + [(822, 83, 946, 207)] * 2


def test_a_face_more_like_another_character_isnt_the_speaker():
    # Somewhat like Priya, but more like Margaret.
    margaret_ish = person(0.5, 1)
    found = frames([face(100, 100, 40, margaret_ish)])

    assert speaker_faces.speaker_boxes(found, [PRIYA], [[MARGARET]]) == [None]
    assert speaker_faces.speaker_boxes(found, [PRIYA]) == [(100, 100, 140, 140)]


def test_a_face_hardly_like_the_speaker_isnt_theirs():
    # Cosine 0.2 to Priya: someone else, not in the shot's list of characters.
    stranger = person(0.2, 0, 0, (1 - 0.2**2) ** 0.5)
    found = frames([face(100, 100, 40, stranger)])

    assert speaker_faces.speaker_boxes(found, [PRIYA], [[MARGARET]]) == [None]


def test_the_marked_face_is_the_speakers_whatever_it_looks_like():
    marked = face(100, 100, 40, THOMAS)
    found = frames([marked, face(800, 100, 40, PRIYA)], [face(101, 100, 40, THOMAS), face(801, 100, 40, PRIYA)])

    assert speaker_faces.speaker_boxes(found, [PRIYA], marked=marked) == [(100, 100, 140, 140), (101, 100, 141, 140)]


def test_a_box_stays_inside_the_frame():
    found = frames([face(1260, 700, 40, PRIYA)], width=1280, height=720)

    assert speaker_faces.speaker_boxes(found, [PRIYA]) == [(1260, 700, 1279, 719)]


def test_a_mark_picks_the_face_it_falls_in_or_near():
    left, right = face(100, 100, 40, PRIYA), face(800, 100, 40, MARGARET)

    assert speaker_faces.face_at([left, right], 120, 120) is left
    # Within a quarter of the face's size outside it.
    assert speaker_faces.face_at([left, right], 845, 120) is right
    assert speaker_faces.face_at([left, right], 500, 500) is None


def test_a_reference_image_shows_its_character_by_its_largest_sure_face():
    close_up = face(600, 80, 150, PRIYA, score=0.94)
    # A strip of eyes the detector is less sure of, larger still.
    eyes = face(570, 220, 350, MARGARET, score=0.87)
    small = face(190, 60, 70, PRIYA, score=0.94)

    assert speaker_faces.reference_face(frames([close_up, eyes, small])) is close_up
    assert speaker_faces.reference_face(frames([eyes])) is None


# Finding the speaker in a video


@pytest.fixture
def detected(monkeypatch):
    """Replaces the detector: each picture's faces, by the picture's bytes; a video's frames all show the same."""
    faces: dict[bytes, list[Face]] = {}
    video_faces: list[Face] = []

    def faces_in_image(data):
        return Frames([faces[data]], 1000, 1000)

    def faces_in_video(data, *, limit=None):
        count = 3 if limit is None else min(3, limit)
        return Frames([video_faces] * count, 1280, 720)

    monkeypatch.setattr(speaker_faces, "faces_in_image", faces_in_image)
    monkeypatch.setattr(speaker_faces, "faces_in_video", faces_in_video)
    return faces, video_faces


def test_the_speaker_is_found_by_their_reference_images_against_the_others(detected):
    faces, video_faces = detected
    faces[b"priya"] = [face(400, 40, 100, PRIYA)]
    faces[b"margaret"] = [face(400, 40, 100, MARGARET)]
    video_faces += [face(100, 100, 50, MARGARET), face(800, 100, 50, PRIYA)]

    found = find_speaker(b"video", [b"priya"], [[b"margaret"]])

    assert found == Found([(800, 100, 850, 150)] * 3, 1280, 720)


def test_a_mark_finds_the_face_under_it_and_that_face_elsewhere(detected):
    _, video_faces = detected
    video_faces += [face(100, 100, 50, MARGARET), face(800, 100, 50, PRIYA)]

    found = find_speaker(b"video", mark=(110 / 1280, 120 / 720))

    assert found == Found([(100, 100, 150, 150)] * 3, 1280, 720)
    # A mark on no face finds nothing to follow.
    assert find_speaker(b"video", mark=(0.5, 0.9)) is None


def test_without_a_face_in_the_speakers_images_there_is_nothing_to_look_for(detected):
    faces, _ = detected
    faces[b"priya"] = []

    with pytest.raises(NoReferenceFace):
        find_speaker(b"video", [b"priya"])


def test_an_image_is_searched_as_one_frame(detected):
    faces, _ = detected
    faces[b"priya"] = [face(400, 40, 100, PRIYA)]
    faces[b"keyframe"] = [face(300, 300, 60, PRIYA)]

    assert find_speaker(b"keyframe", [b"priya"], video=False) == Found([(300, 300, 360, 360)], 1000, 1000)


# The face models


def test_the_face_models_load_and_find_no_face_in_a_plain_picture():
    width, height = 64, 36
    rows = b"".join(b"\x00" + bytes((90, 90, 90)) * width for _ in range(height))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))

    assert speaker_faces.faces_in_image(png) == Frames([[]], width, height)
    video = speaker_faces.faces_in_video(mp4(width, height, (90, 90, 90), panning(width, height, 1)))
    assert (video.width, video.height) == (width, height)
    assert video.faces and all(each == [] for each in video.faces)
