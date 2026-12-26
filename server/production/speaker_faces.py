"""Finds a shot's speaker in its video, frame by frame, so lip sync moves their mouth wherever they're seen; and a
shot's characters in a still, so a keyframe cropped out of another shot's is framed around them (find_characters).

A point marked on the first frame isn't enough: the speaker's face may be too small there for the lip sync model to
follow, or the clip may cut to a closer shot of them (video models sometimes cut within a clip). So every frame's
faces are found, linked into tracks (the same face from one frame to the next; a cut starts new tracks), and each
track is compared with what the speaker looks like: the face marked on the first frame, or else the speaker's
reference images, against the other characters' in the shot. The speaker's box in each frame is the track that looks
most like them; a frame where they aren't found has none.

A face is compared by its embedding (OpenCV's SFace), whose cosine similarity is high for the same person. A track is
judged by its best views (the mean of the better half of its faces' similarities), since a face turned away or looking
down hardly resembles anyone. Faces are found with OpenCV's YuNet. Both models are files in the server's image
(server/Dockerfile, FACE_DETECTOR_FILE and FACE_RECOGNIZER_FILE in server/paths.py), and run on the CPU: a 4-second
720p clip takes about a second.
"""

import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

import cv2
import numpy as np

from server.clients.media_files import open_media
from server.paths import FACE_DETECTOR_FILE, FACE_RECOGNIZER_FILE

# How sure the detector must be that it's a face. Lower finds smaller faces in crowded frames, and more that aren't.
MIN_DETECTION_SCORE = 0.8
# How sure it must be of a face in a reference image, which may be a sheet of several views and close-ups: a lower
# score there takes a strip of eyes for a face.
MIN_REFERENCE_SCORE = 0.9
# How much a face must overlap the same face in the frame before (intersection over union) to continue its track.
MIN_OVERLAP = 0.3
# How much a face must look like the same face in the frame before (cosine similarity) to continue its track: the
# same face from frame to frame scores 0.6 or more even at 36 pixels, so a cut to another face where the last one was
# starts a new track.
MIN_CONTINUITY = 0.4
# How many frames a face can go missing (a blink of the detector) and still continue its track.
MAX_GAP_FRAMES = 2
# How much a track must look like the speaker to be theirs (cosine similarity of its best views). The same person
# drawn by two models scores about 0.3 to 0.7; someone else about 0.2 or less.
MIN_SIMILARITY = 0.25
# How far outside a face's box a mark can fall and still pick it, as a fraction of the box's size.
MARK_MARGIN = 0.25


@dataclass(frozen=True)
class Face:
    """A face found in a frame: its box in pixels (left, top, width, height), how sure the detector is, and its
    embedding (a unit vector)."""

    x: float
    y: float
    width: float
    height: float
    score: float
    feature: np.ndarray = field(repr=False, compare=False)

    def contains(self, x: float, y: float, margin: float = 0) -> bool:
        """Whether the point (in pixels) falls in the box, grown by margin of its size on each side."""
        grow_x, grow_y = self.width * margin, self.height * margin
        return (self.x - grow_x <= x <= self.x + self.width + grow_x
                and self.y - grow_y <= y <= self.y + self.height + grow_y)

    def overlap(self, other: "Face") -> float:
        """Intersection over union of the two boxes."""
        width = min(self.x + self.width, other.x + other.width) - max(self.x, other.x)
        height = min(self.y + self.height, other.y + other.height) - max(self.y, other.y)
        if width <= 0 or height <= 0:
            return 0.0
        both = width * height
        return both / (self.width * self.height + other.width * other.height - both)


@dataclass(frozen=True)
class Frames:
    """The faces found in each frame of a video, and the frames' size in pixels."""

    faces: list[list[Face]]
    width: int
    height: int


# A face's box in a frame, in pixels: left, top, right and bottom.
Box = tuple[int, int, int, int]


@dataclass(frozen=True)
class Found:
    """Where the speaker is in each frame (None where they aren't found), and the frames' size in pixels."""

    boxes: list[Box | None]
    width: int
    height: int


@dataclass(frozen=True)
class Seen:
    """Where each character looked for is in an image, by character ID (one not found is left out), and the image's
    size in pixels."""

    boxes: dict[str, Box]
    width: int
    height: int


class NoReferenceFace(ValueError):
    """None of the speaker's reference images shows a face to look for."""


def find_speaker(
    media: bytes,
    speaker: Sequence[bytes] = (),
    others: Sequence[Sequence[bytes]] = (),
    *,
    mark: tuple[float, float] | None = None,
    video: bool = True,
    frames: int | None = None,
) -> Found | None:
    """Where the speaker is in each frame of a video (or in an image, video False; or only the first frames).

    speaker: the speaker's reference images; others: each other character's in the shot, so a face more like one of
    them isn't taken for the speaker; mark: where the user marked the speaker's face on the first frame, as fractions of
    its width and height, which makes that face theirs whatever it looks like. None when a mark falls on no face found.
    Raises NoReferenceFace when nothing is marked and the speaker's images show no face.
    """
    found = faces_in_video(media, limit=frames) if video else faces_in_image(media)
    references = _features(speaker)
    marked = None
    if mark is not None:
        first = found.faces[0] if found.faces else []
        marked = face_at(first, mark[0] * found.width, mark[1] * found.height)
        if marked is None:
            return None
        references.append(marked.feature)
    elif not references:
        raise NoReferenceFace("No face was found in the speaker's reference images")
    other_references = [_features(images) for images in others]
    boxes = speaker_boxes(found, references, [each for each in other_references if each], marked=marked)
    return Found(boxes, found.width, found.height)


def find_characters(
    image: bytes, looked_for: Mapping[str, Sequence[bytes]], others: Sequence[Sequence[bytes]] = ()
) -> Seen:
    """Where the characters looked for are in an image, by their reference images (looked_for, by character ID).

    others: the reference images of each other character who may be in it, so a face more like one of them isn't
    taken for one looked for. A character whose images show no face isn't looked for.
    """
    found = faces_in_image(image)
    wanted = {character: features for character, images in looked_for.items() if (features := _features(images))}
    rest = [features for images in others if (features := _features(images))]
    faces = found.faces[0] if found.faces else []
    return Seen(characters_in(faces, wanted, rest, found.width, found.height), found.width, found.height)


def _features(images: Sequence[bytes]) -> list[np.ndarray]:
    """The embeddings of the faces reference images show their character by."""
    return [face.feature for face in map(reference_face, map(faces_in_image, images)) if face is not None]


# Finding faces (OpenCV)

_models = threading.local()


def _detector() -> cv2.FaceDetectorYN:
    # OpenCV's networks can't be shared between threads, and a worker runs several.
    if not hasattr(_models, "detector"):
        _models.detector = cv2.FaceDetectorYN.create(str(FACE_DETECTOR_FILE), "", (320, 320), MIN_DETECTION_SCORE)
        _models.recognizer = cv2.FaceRecognizerSF.create(str(FACE_RECOGNIZER_FILE), "")
    return _models.detector


def _recognizer() -> cv2.FaceRecognizerSF:
    _detector()
    return _models.recognizer


def faces_in(image: np.ndarray) -> list[Face]:
    """The faces in an image (BGR, as OpenCV reads it), with their embeddings."""
    height, width = image.shape[:2]
    detector = _detector()
    detector.setInputSize((width, height))
    _, found = detector.detect(image)
    if found is None:
        return []
    faces = []
    for row in found:
        feature = _recognizer().feature(_recognizer().alignCrop(image, row)).flatten()
        norm = float(np.linalg.norm(feature))
        faces.append(Face(*(float(value) for value in row[:4]), score=float(row[14]),
                          feature=feature / norm if norm else feature))
    return faces


def faces_in_image(data: bytes) -> Frames:
    """The faces in an image file (PNG, JPEG or WebP), as one frame."""
    image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("The image couldn't be read")
    height, width = image.shape[:2]
    return Frames([faces_in(image)], width, height)


def faces_in_video(data: bytes, *, limit: int | None = None) -> Frames:
    """The faces in every frame of a video file, in order: as many lists as the video has frames (or its first limit
    frames)."""
    faces: list[list[Face]] = []
    width = height = 0
    with open_media(data) as container:
        for frame in container.decode(video=0):
            if limit is not None and len(faces) >= limit:
                break
            image = frame.to_ndarray(format="bgr24")
            height, width = image.shape[:2]
            faces.append(faces_in(image))
    return Frames(faces, width, height)


# Choosing the speaker (no OpenCV from here on)


def reference_face(frames: Frames) -> Face | None:
    """The face a reference image shows its character by: the largest the detector is sure of, which on a character
    sheet is the close-up. None when it has none."""
    sure = [face for face in frames.faces[0] if face.score >= MIN_REFERENCE_SCORE] if frames.faces else []
    return max(sure, key=lambda face: face.width * face.height, default=None)


def face_at(faces: Sequence[Face], x: float, y: float) -> Face | None:
    """The face a point (in pixels) marks: the one it falls in, or near (MARK_MARGIN); the nearest centre among those.
    None when it marks none."""
    near = [face for face in faces if face.contains(x, y, MARK_MARGIN)]
    return min(near, key=lambda f: (f.x + f.width / 2 - x) ** 2 + (f.y + f.height / 2 - y) ** 2, default=None)


@dataclass
class _Track:
    """The same face from frame to frame: each frame it's in, with the face there."""

    faces: dict[int, Face]

    @property
    def last(self) -> int:
        return max(self.faces)


def tracks(frames: Frames) -> list[list[tuple[int, Face]]]:
    """The faces linked from frame to frame into tracks, each a list of (frame, face) in order. A face continues the
    track whose last face, at most MAX_GAP_FRAMES before, it overlaps most (by MIN_OVERLAP at least) and looks like
    (by MIN_CONTINUITY); any other starts a new one, as every face does after a cut."""
    linked: list[_Track] = []
    for number, faces in enumerate(frames.faces):
        open_tracks = [track for track in linked if number - track.last <= MAX_GAP_FRAMES + 1]
        pairs = sorted(
            ((track.faces[track.last].overlap(face), index, track) for index, face in enumerate(faces)
             for track in open_tracks
             if float(track.faces[track.last].feature @ face.feature) >= MIN_CONTINUITY),
            key=lambda pair: -pair[0],
        )
        taken_faces: set[int] = set()
        taken_tracks: set[int] = set()
        for overlap, index, track in pairs:
            if overlap < MIN_OVERLAP:
                break
            if index in taken_faces or id(track) in taken_tracks:
                continue
            track.faces[number] = faces[index]
            taken_faces.add(index)
            taken_tracks.add(id(track))
        linked += [_Track({number: face}) for index, face in enumerate(faces) if index not in taken_faces]
    return [sorted(track.faces.items()) for track in linked]


def likeness(faces: Sequence[Face], references: Sequence[np.ndarray]) -> float:
    """How much a track's faces look like someone, by their references: the mean of the better half of the faces'
    similarities to them (each face's best). -1 without references."""
    if not references or not faces:
        return -1.0
    matrix = np.stack(list(references))
    similarities = sorted((float(np.max(matrix @ face.feature)) for face in faces), reverse=True)
    best = similarities[: max(1, (len(similarities) + 1) // 2)]
    return float(np.mean(best))


def speaker_boxes(
    frames: Frames,
    speaker: Sequence[np.ndarray],
    others: Sequence[Sequence[np.ndarray]] = (),
    *,
    marked: Face | None = None,
) -> list[Box | None]:
    """The speaker's box in each frame, or None where they aren't found.

    speaker: embeddings of what the speaker looks like (their reference images', or the marked face's); others: those
    of each other character in the shot, so a track more like one of them isn't taken for the speaker; marked: the face
    the user marked on the first frame, whose track is the speaker's whatever it looks like. A track is the speaker's
    when it looks like them by MIN_SIMILARITY and more than like anyone else; where two are, the one more like them.
    """
    chosen: list[tuple[float, list[tuple[int, Face]]]] = []
    for track in tracks(frames):
        faces = [face for _, face in track]
        if marked is not None and track[0][0] == 0 and track[0][1] is marked:
            chosen.append((float("inf"), track))
            continue
        score = likeness(faces, speaker)
        if score < MIN_SIMILARITY or any(likeness(faces, other) >= score for other in others):
            continue
        chosen.append((score, track))
    boxes: list[Box | None] = [None] * len(frames.faces)
    best: list[float] = [float("-inf")] * len(frames.faces)
    for score, track in chosen:
        for number, face in track:
            if score > best[number]:
                best[number] = score
                boxes[number] = _box(face, frames.width, frames.height)
    return boxes


def characters_in(
    faces: Sequence[Face],
    wanted: Mapping[str, Sequence[np.ndarray]],
    others: Sequence[Sequence[np.ndarray]],
    width: int,
    height: int,
) -> dict[str, Box]:
    """The box of each character wanted among the faces of an image, by character ID.

    wanted: embeddings of what each character looks like; others: those of other characters who may be in the image.
    A face is a character's when it looks like them by MIN_SIMILARITY, more than like anyone else wanted or not; a
    character with several such faces gets the one most like them.
    """
    best: dict[str, tuple[float, Face]] = {}
    for face in faces:
        scores = [(likeness([face], references), character) for character, references in wanted.items()]
        if not scores:
            break
        score, character = max(scores)
        if score < MIN_SIMILARITY or any(likeness([face], other) >= score for other in others):
            continue
        if character not in best or score > best[character][0]:
            best[character] = (score, face)
    return {character: _box(face, width, height) for character, (_, face) in best.items()}


def _box(face: Face, width: int, height: int) -> Box:
    """A face's box in whole pixels, inside the frame."""
    left, top = max(0, round(face.x)), max(0, round(face.y))
    right = min(width - 1, round(face.x + face.width))
    bottom = min(height - 1, round(face.y + face.height))
    return left, top, right, bottom
