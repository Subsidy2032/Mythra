"""Cropping a shot's still: its keyframe out of the keyframe of the earlier shot it matches (Shot.crop), the same moment
from nearer, so everything in it stays exactly as that picture has it, which a keyframe drawn again only comes close
to; or a take of a keyframe or an end frame out of itself (Pipeline.crop_take), to frame it tighter.

The crop is a box at the project's aspect ratio, given by its left and top edges and its width as fractions of the
source picture's width and height; its height follows from the aspect ratio. The user draws it (Crop), or a matched
shot's is placed around the faces of the shot's characters (frame). The piece is enlarged back to the source's size
by plain resampling, so nothing in it is drawn again; a softer picture can be sharpened by changing the take with the
image model.
"""

from collections.abc import Sequence

import cv2
import numpy as np
from pydantic import Field, model_validator

from server.production.models import Record
from server.production.speaker_faces import Box
from server.production.steps.base_step import StepError

# The narrowest box the user can draw, as a fraction of the source's width: narrower is enlarged more than 5 times.
MIN_CROP_WIDTH = 0.2
# The narrowest box placed around faces: enlarged at most twice, which still looks sharp. The user's own crops of a
# 1536 by 864 keyframe were 0.6 to 0.7 of its width at 16:9.
MIN_FOUND_WIDTH = 0.5
# The room left around the faces on each side, in faces' heights, for hair, shoulders and a little of the place.
FACE_MARGIN = 1.0

# A crop box: left, top and width, as fractions of the source's width and height.
CropBox = tuple[float, float, float]


class Crop(Record):
    """A crop the user draws on a picture: its left and top edges and its width, as fractions of the picture's width
    and height from its top left. Its height follows from the project's aspect ratio. A matched shot's drawn crop
    (the keyframe's crop setting) stays when the keyframe it's cut out of gets another take, which is cropped the same
    way."""

    x: float = Field(ge=0, lt=1)
    y: float = Field(ge=0, lt=1)
    width: float = Field(ge=MIN_CROP_WIDTH, le=1)

    @model_validator(mode="after")
    def _inside(self) -> "Crop":
        if self.x + self.width > 1 + 1e-9:
            raise ValueError("The crop runs past the right edge of the picture")
        return self

    @property
    def box(self) -> CropBox:
        return self.x, self.y, self.width


def aspect_value(aspect_ratio: str) -> float:
    """An aspect ratio such as "16:9" as a number: its width over its height."""
    across, down = (int(part) for part in aspect_ratio.split(":"))
    return across / down


def frame(faces: Sequence[Box], width: int, height: int, aspect: float) -> CropBox:
    """The box placed around faces (in pixels) on a picture width by height, at aspect: the smallest that holds them
    with FACE_MARGIN around, no narrower than MIN_FOUND_WIDTH (nor wider than the picture), centred on them across,
    with their middle a third of the way down, and inside the picture."""
    if not faces:
        raise ValueError("A box is placed around at least one face")
    left, top = min(face[0] for face in faces), min(face[1] for face in faces)
    right, bottom = max(face[2] for face in faces), max(face[3] for face in faces)
    margin = FACE_MARGIN * max(face[3] - face[1] for face in faces)
    needed = max(right - left + 2 * margin, (bottom - top + 2 * margin) * aspect, MIN_FOUND_WIDTH * width)
    crop_width = min(needed, width, height * aspect)
    crop_height = crop_width / aspect
    x = _within((left + right) / 2 - crop_width / 2, width - crop_width)
    y = _within((top + bottom) / 2 - crop_height / 3, height - crop_height)
    return x / width, y / height, crop_width / width


def crop_keyframe(source: bytes, box: CropBox, aspect: float) -> bytes:
    """The piece of a keyframe (PNG, JPEG or WebP) that box marks, at aspect, enlarged to the largest size at aspect
    the source holds, as a PNG. A box that runs past an edge is moved inside the picture, and one too big for it
    shrunk."""
    image = cv2.imdecode(np.frombuffer(source, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise StepError("The picture it's cropped from isn't an image that can be read")
    height, width = image.shape[:2]
    left, top, right, bottom = pixel_box(box, width, height, aspect)
    if width / height >= aspect:
        out_width, out_height = round(height * aspect), height
    else:
        out_width, out_height = width, round(width / aspect)
    piece = image[top:bottom, left:right]
    enlarging = out_width >= right - left
    resized = cv2.resize(piece, (out_width, out_height),
                         interpolation=cv2.INTER_LANCZOS4 if enlarging else cv2.INTER_AREA)
    ok, encoded = cv2.imencode(".png", resized)
    if not ok:
        raise StepError("The cropped picture couldn't be saved as a PNG")
    return encoded.tobytes()


def pixel_box(box: CropBox, width: int, height: int, aspect: float) -> Box:
    """A crop box in whole pixels on a picture width by height (left, top, right, bottom), at aspect and inside the
    picture."""
    x, y, fraction = box
    crop_width = min(fraction * width, width, height * aspect)
    crop_height = crop_width / aspect
    left = round(_within(x * width, width - crop_width))
    top = round(_within(y * height, height - crop_height))
    return left, top, min(width, left + max(1, round(crop_width))), min(height, top + max(1, round(crop_height)))


def _within(start: float, last: float) -> float:
    """A start clamped to 0..last, so what starts there stays inside."""
    return min(max(start, 0.0), max(last, 0.0))
