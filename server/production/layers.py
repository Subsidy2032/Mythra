"""Putting a staged shot's keyframe together in layers: on the empty place (the shot's plate), the image model draws
one person at a time, each where their plain figure is pasted, and only the area around them is kept from its answer.

Drawing a whole shot in one go put people in the wrong seats however the request was put (1 right in 16 for the two
hardest shots of a test), while drawing them one at a time in their spots got 4 of 4 (see docs/workflows.md). This
module has the pictures' side of it: the shot's layers from its staging (what each person's figure covers, what of the
set stands in front of them, and in what order they're drawn), the piece of the picture the model is given, and how
its answer is laid in. The steps make the calls (server/production/steps/plate_step.py and keyframe_step.py).

Pictures are arrays of height by width by 3 (uint8), in one channel order throughout; masks are height by width.
Sizes in pixels are for a picture BASE_WIDTH wide, scaled to the picture's.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import cv2
import numpy as np

from server.production import render
from server.production.staging import Camera, Extra, PlacedProp, Placement, Set, Staging

# The colours a shot's characters are drawn in, by their place in the scene's cast, so each keeps theirs from shot to
# shot: bright ones that nothing in a room has, each with its name for the prompt. Extras are all light grey.
COLOURS = (
    ("blue", "#1f62ff"),
    ("pink", "#ff3fb4"),
    ("green", "#22d34a"),
    ("purple", "#8f45ff"),
    ("cyan", "#00d8d8"),
    ("orange", "#ff8a1c"),
    ("yellow", "#ffe11a"),
    ("red", "#ff2626"),
)
EXTRA_COLOUR = ("light grey", "#a6a6a6")
BASE_WIDTH = 1536
# Two people whose figures, grown by this, overlap are drawn one after the other: the farther first, so the nearer is
# drawn over them. Others are drawn on the same picture, independently.
OVERLAP_PIXELS = 45
# Someone who covers fewer pixels than this in the shot isn't drawn: hardly seen, they're left out of the picture.
MIN_SEEN_PIXELS = 500
# The piece of the picture around a person who is small in it: this many times the figure's height, at least
# MIN_CROP of the picture's height. One that would be WHOLE_CROP of the picture or more is the whole picture.
CROP_SCALE = 1.75
MIN_CROP = 400 / 864
WHOLE_CROP = 0.8
# What of the model's answer is kept around a person: what changed by more than CHANGED (0 to 255, after blurring by
# BLUR pixels) within REACH of the figure's size of it, in pieces that touch the figure.
CHANGED = 26
BLUR = 3.0
REACH = 0.22
# A mask's pixels count as the figure from this value (0 to 1).
FIGURE = 40 / 255
# What of the set stands in front of a person: what's nearer the camera than they are by more than this, in metres.
IN_FRONT = 0.2
# The share of the picture away from the person the model may change before its answer is refused: the model moved
# or redrew the whole picture rather than drawing the person in.
MAX_DRIFT = 0.25


@dataclass(frozen=True)
class Layer:
    """One of the shot's characters as drawn in: who (character ID), their figure's colour and its name, their plain
    figure drawn whole with nothing in front (figure, over black) and its mask (0 to 1), what of the set stands in
    front of them (front, 0 or 255), how many pixels of them are seen, how far they are from the camera, and their
    level: they're drawn after everyone of a lower level whose figure overlaps theirs."""

    key: str
    colour_name: str
    figure: np.ndarray
    mask: np.ndarray
    front: np.ndarray
    seen: int
    distance: float
    level: int


@dataclass(frozen=True)
class ShotLayers:
    """A staged shot's views at a picture's size: the empty place (the plate's view), the place with everyone in it
    (to check the staging from), the characters who are seen, farthest first, and the extras who are seen as figures
    over the place with their mask (None when none is)."""

    width: int
    height: int
    empty: np.ndarray
    everyone: np.ndarray
    people: list[Layer]
    extras: tuple[np.ndarray, np.ndarray] | None


def colour_of(staging: Staging, character: str) -> tuple[str, str]:
    """A character's figure's colour and its name, by their place in the cast."""
    order = [person.character for person in staging.cast]
    place = order.index(character) if character in order else len(order)
    return COLOURS[place % len(COLOURS)]


def empty_view(set_: Set, camera: Camera, props: Sequence[PlacedProp], signs: Mapping[str, np.ndarray], width: int,
               height: int) -> np.ndarray:
    """The empty place from a camera (RGB), with the staging's placed props: what a shot's plate is drawn from."""
    lens = render.Lens.through(camera, width, height)
    return render.picture(render.cast(render.set_parts(set_, signs, props), lens))


def set_view(set_: Set, signs: Mapping[str, np.ndarray], width: int, height: int,
             staging: Staging | None = None) -> np.ndarray:
    """The set from straight above (RGB), with the staging's people and props where the scene starts, if given."""
    lens = render.Lens.above(set_, width, height)
    frames = [render.cast(render.set_parts(set_, signs, staging.props if staging else ()), lens)]
    if staging is not None:
        frames += [render.cast(render.figure_parts(figure, owner), lens)
                   for owner, figure in enumerate(_figures(staging), start=1)]
    return render.picture(render.nearest(*frames), background=(255, 255, 255))


def shot_layers(set_: Set, camera: Camera, people: Mapping[str, Placement], colours: Mapping[str, tuple[str, str]],
                extras: Sequence[Extra], props: Sequence[PlacedProp], width: int, height: int,
                signs: Mapping[str, np.ndarray] | None = None) -> ShotLayers:
    """A shot's layers at width by height (RGB), from its camera: of the people (by character, each with their colour
    and its name) those seen, farthest first, and every extra who's seen. The signs (pictures by name) are only for
    the views: the layers are laid on the plate, which has them."""
    lens = render.Lens.through(camera, width, height)
    empty = render.cast(render.set_parts(set_, signs, props), lens)
    depth = np.where(empty.hit & (empty.owner != render.ROOM), empty.depth, np.inf)
    frames = {key: render.cast(render.figure_parts(render.Figure(key, placement, colours[key][1]), owner), lens)
              for owner, (key, placement) in enumerate(people.items(), start=1)}
    scale = width / BASE_WIDTH
    grow = np.ones((_odd(OVERLAP_PIXELS * scale),) * 2, np.uint8)
    position = np.array(camera.position)

    found: list[Layer] = []
    areas: list[np.ndarray] = []
    by_distance = sorted(people, key=lambda key: -float(np.linalg.norm(render.figure_middle(people[key]) - position)))
    for key in by_distance:
        frame = frames[key]
        seen = int((frame.hit & (frame.distance < empty.distance)).sum())
        if seen < MIN_SEEN_PIXELS * scale * scale:
            continue
        area = cv2.dilate(frame.hit.astype(np.uint8), grow) > 0
        level = 1 + max((layer.level for layer, other in zip(found, areas, strict=True) if (other & area).any()),
                        default=0)
        middle = render.figure_middle(people[key])
        limit = float((middle - position) @ lens.forward) - IN_FRONT
        front = ((depth < limit) * 255).astype(np.uint8)
        found.append(Layer(key, colours[key][0], render.picture(frame), frame.hit.astype(np.float32), front, seen,
                           float(np.linalg.norm(middle - position)), level))
        areas.append(area)

    extra_frames = [render.cast(render.figure_parts(render.Figure(extra.name, extra, EXTRA_COLOUR[1]), owner), lens)
                    for owner, extra in enumerate(extras, start=len(people) + 1)]
    seen_extras = None
    if extra_frames:
        together = render.nearest(*extra_frames)
        visible = together.hit & (together.distance < empty.distance)
        if visible.sum() >= MIN_SEEN_PIXELS * scale * scale:
            seen_extras = (render.picture(render.nearest(empty, together)), visible.astype(np.float32))
    everyone = render.picture(render.nearest(empty, *frames.values(), *extra_frames))
    return ShotLayers(width, height, render.picture(empty), everyone, found, seen_extras)


def staged_layers(set_: Set, staging: Staging, shot_id: str, characters: Sequence[str], width: int,
                  height: int, signs: Mapping[str, np.ndarray] | None = None) -> ShotLayers:
    """A staged shot's layers: of its characters (by ID, as the script lists them) those the staging places, in their
    colours."""
    placed = staging.placed(shot_id)
    people = {key: placed[key] for key in dict.fromkeys(characters) if key in placed}
    colours = {key: colour_of(staging, key) for key in people}
    return shot_layers(set_, staging.shots[shot_id].camera, people, colours, staging.extras, staging.props, width,
                       height, signs)


def _figures(staging: Staging) -> list[render.Figure]:
    """The staging's people as figures where the scene starts: the cast in their colours, then the extras in grey."""
    cast = [render.Figure(person.character, person, colour_of(staging, person.character)[1]) for person in staging.cast]
    return cast + [render.Figure(extra.name, extra, EXTRA_COLOUR[1]) for extra in staging.extras]


# Laying a person in


def paste(picture: np.ndarray, figure: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """The picture with a plain figure laid over it where its mask is."""
    alpha = mask[..., None]
    return (picture * (1 - alpha) + figure * alpha).astype(np.uint8)


def crop_box(mask: np.ndarray) -> tuple[int, int, int, int]:
    """The piece of the picture (left, top, width, height) the model is given to draw a person in, at the picture's
    shape: around a person who is small in it, else the whole picture."""
    height, width = mask.shape
    rows, columns = np.where(mask > FIGURE)
    if not len(rows):
        return 0, 0, width, height
    tall = max(MIN_CROP * height, CROP_SCALE * (rows.max() - rows.min()))
    if tall >= WHOLE_CROP * height:
        return 0, 0, width, height
    crop_height = round(tall)
    crop_width = round(crop_height * width / height)
    left = int(np.clip((columns.min() + columns.max()) / 2 - crop_width / 2, 0, width - crop_width))
    top = int(np.clip((rows.min() + rows.max()) / 2 - crop_height / 2, 0, height - crop_height))
    return left, top, crop_width, crop_height


def cut(picture: np.ndarray, box: tuple[int, int, int, int]) -> np.ndarray:
    """The piece of the picture in box, enlarged to the picture's size."""
    left, top, width, height = box
    size = (picture.shape[1], picture.shape[0])
    piece = picture[top:top + height, left:left + width]
    return piece if piece.shape[:2] == picture.shape[:2] else cv2.resize(piece, size, interpolation=cv2.INTER_CUBIC)


def put_back(before: np.ndarray, answer: np.ndarray, box: tuple[int, int, int, int]) -> np.ndarray:
    """The picture with the model's answer for a piece of it put back where the piece was, at its size."""
    left, top, width, height = box
    after = before.copy()
    after[top:top + height, left:left + width] = cv2.resize(answer, (width, height), interpolation=cv2.INTER_AREA)
    return after


def kept(before: np.ndarray, after: np.ndarray, mask: np.ndarray, front: np.ndarray) -> np.ndarray:
    """Where the model's answer is laid in (0 to 1): the person, with the hair, clothes and shadow that go past the
    plain figure (what changed near it, in pieces that touch it), softened at its edge, less what of the set stands in
    front of them."""
    scale = before.shape[1] / BASE_WIDTH
    figure = (mask > FIGURE).astype(np.uint8)
    rows, columns = np.where(figure)
    if not len(rows):
        return np.zeros(mask.shape, np.float32)
    size = max(np.ptp(rows), np.ptp(columns))
    blur = BLUR * scale
    a, b = (cv2.GaussianBlur(each, (0, 0), blur).astype(np.int16) for each in (before, after))
    changed = ((np.abs(a - b).max(2) > CHANGED) & (_grow(figure, REACH * size) > 0)).astype(np.uint8)
    changed = cv2.morphologyEx(changed, cv2.MORPH_OPEN, np.ones((_odd(5 * scale),) * 2, np.uint8))
    either = np.logical_or(changed, figure).astype(np.uint8)
    joined = cv2.morphologyEx(either, cv2.MORPH_CLOSE, np.ones((_odd(9 * scale),) * 2, np.uint8))
    _, labels = cv2.connectedComponents(joined)
    touching = [label for label in np.unique(labels[figure > 0]) if label]
    keep = np.isin(labels, touching).astype(np.uint8)
    soft = np.clip(cv2.GaussianBlur(_grow(keep, 0.012 * size + 3 * scale) * 255.0, (0, 0), blur) / 255, 0, 1)
    return (soft * (1 - cv2.GaussianBlur(front.astype(np.float32), (0, 0), 0.7 * max(scale, 0.5)) / 255)).astype(
        np.float32)


def blend(picture: np.ndarray, after: np.ndarray, zone: np.ndarray) -> np.ndarray:
    """The picture with what's in zone taken from after."""
    alpha = zone[..., None]
    return np.round(picture * (1 - alpha) + after * alpha).astype(np.uint8)


def drift(given: np.ndarray, answer: np.ndarray, mask: np.ndarray) -> float:
    """The share of the picture away from a person that the model changed, given the piece it was sent with their
    figure (mask, at the piece's size): near 0 when it drew only them in, as it should."""
    answer = cv2.resize(answer, (given.shape[1], given.shape[0]), interpolation=cv2.INTER_AREA)
    figure = (mask > FIGURE).astype(np.uint8)
    rows, columns = np.where(figure)
    size = max(np.ptp(rows), np.ptp(columns)) if len(rows) else 0
    away = _grow(figure, 0.5 * size + 20) == 0
    if not away.any():
        return 0.0
    blur = BLUR * given.shape[1] / BASE_WIDTH
    a, b = (cv2.GaussianBlur(each, (0, 0), blur).astype(np.int16) for each in (given, answer))
    return float((np.abs(a - b).max(2) > CHANGED)[away].mean())


def _grow(mask: np.ndarray, radius: float) -> np.ndarray:
    size = 2 * int(radius) + 1
    return cv2.dilate(mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size)))


def _odd(pixels: float) -> int:
    """A kernel's size near pixels, odd and at least 3."""
    size = max(3, round(pixels))
    return size if size % 2 else size + 1


# Pictures as files


def decode(data: bytes) -> np.ndarray:
    """A PNG, JPEG or WebP as a picture (RGB). Raises ValueError for one that can't be read."""
    image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Not an image that can be read")
    return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)


def encode(picture: np.ndarray, longest: int | None = None) -> bytes:
    """A picture (RGB) as a PNG, made smaller first to at most longest pixels on its longer side, if given."""
    if longest is not None and max(picture.shape[:2]) > longest:
        factor = longest / max(picture.shape[:2])
        picture = cv2.resize(picture, None, fx=factor, fy=factor, interpolation=cv2.INTER_AREA)
    ok, data = cv2.imencode(".png", cv2.cvtColor(picture, cv2.COLOR_RGB2BGR))
    if not ok:
        raise ValueError("The picture couldn't be saved as a PNG")
    return data.tobytes()


def cut_sign(image: np.ndarray, crop: tuple[float, float, float, float]) -> np.ndarray | None:
    """The piece of a reference image (RGB) a sign is cut from (left, top, width and height as fractions), or None
    when it's too small to be a picture."""
    height, width = image.shape[:2]
    left, top = int(crop[0] * width), int(crop[1] * height)
    right, bottom = round((crop[0] + crop[2]) * width), round((crop[1] + crop[3]) * height)
    if right - left < 4 or bottom - top < 4:
        return None
    return image[top:bottom, left:right]
