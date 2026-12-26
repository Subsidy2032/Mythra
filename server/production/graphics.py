"""Reading an uploaded image, and a project's graphics (logos, end cards): the RGBA pixels assembly draws of them.

Read with PyAV rather than Pillow, which is only in the local extras.
"""

from pathlib import Path

import av
import numpy as np
from av.error import FFmpegError

from server.clients.image_files import image_type
from server.clients.media_files import MAX_SIDE, open_media

MAX_GRAPHIC_BYTES = 10 * 1024 * 1024


def read_graphic(data: bytes) -> tuple[bytes, int, int]:
    """An uploaded image (PNG, JPEG or WebP) as a PNG, with its width and height. Raises ValueError for anything
    else, or for one that's too big."""
    if len(data) > MAX_GRAPHIC_BYTES:
        raise ValueError(f"A graphic can be at most {MAX_GRAPHIC_BYTES // 1024 // 1024} MB")
    return read_image(data, "graphic")


def read_image(data: bytes, name: str) -> tuple[bytes, int, int]:
    """An uploaded image as a PNG, with its width and height: a PNG as it is, and a JPEG or WebP converted, turned
    upright if it's stored on its side (as phone photos are). Raises ValueError, calling it name, for anything else, or
    for one with too many pixels."""
    try:
        kind = image_type(data)
    except ValueError:
        raise ValueError(f"A {name} has to be a PNG, JPEG or WebP image") from None
    try:
        frame = _frame(data)
    except (FFmpegError, StopIteration, ValueError):
        raise ValueError(f"The {name} can't be read as an image of up to {MAX_SIDE} x {MAX_SIDE} pixels") from None
    if max(frame.width, frame.height) > MAX_SIDE:
        raise ValueError(f"A {name} can be at most {MAX_SIDE} pixels wide and tall")
    if kind == "image/png":
        return data, frame.width, frame.height
    # The rotation is in degrees counterclockwise, in quarter turns.
    pixels = np.rot90(frame.reformat(format="rgba").to_ndarray(), round(frame.rotation / 90))
    height, width = pixels.shape[:2]
    return _png(pixels), width, height


def graphic_size(path: Path) -> tuple[int, int]:
    """The graphic at path's width and height. Raises ValueError for a file that isn't an image."""
    frame = _read(path)
    return frame.width, frame.height


def graphic_pixels(path: Path, width: int, height: int) -> np.ndarray:
    """The graphic at path, scaled to width by height, as RGBA (shape (height, width, 4), uint8). Raises ValueError
    for a file that isn't an image."""
    return _read(path).reformat(width, height, format="rgba", interpolation="AREA").to_ndarray()


def _read(path: Path) -> av.VideoFrame:
    try:
        return _frame(path)
    except (FFmpegError, StopIteration) as error:
        raise ValueError(f"{path.name} can't be read as an image") from error


def _frame(source: Path | bytes) -> av.VideoFrame:
    with open_media(source) as container:
        return next(container.decode(video=0))


def _png(rgba: np.ndarray) -> bytes:
    codec = av.CodecContext.create("png", "w")
    codec.height, codec.width = rgba.shape[:2]
    codec.pix_fmt = "rgba"
    packets = codec.encode(av.VideoFrame.from_ndarray(np.ascontiguousarray(rgba), format="rgba"))
    packets += codec.encode(None)
    return b"".join(bytes(packet) for packet in packets)
