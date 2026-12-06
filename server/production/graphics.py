"""A project's graphics (logos, end cards): reading an uploaded image, and the RGBA pixels assembly draws.

Read with PyAV rather than Pillow, which is only in the local extras.
"""

import io
from pathlib import Path

import av
import numpy as np
from av.error import FFmpegError

from server.clients.image_files import image_type

MAX_GRAPHIC_BYTES = 10 * 1024 * 1024
# Wider or taller than this is refused: far past any frame a scene is put together at.
MAX_GRAPHIC_PIXELS = 8192


def read_graphic(data: bytes) -> tuple[bytes, int, int]:
    """An uploaded image (PNG, JPEG or WebP) as a PNG, with its width and height. Raises ValueError for anything
    else, or for one that's too big."""
    if len(data) > MAX_GRAPHIC_BYTES:
        raise ValueError(f"A graphic can be at most {MAX_GRAPHIC_BYTES // 1024 // 1024} MB")
    try:
        kind = image_type(data)
    except ValueError:
        raise ValueError("A graphic has to be a PNG, JPEG or WebP image") from None
    try:
        frame = _frame(io.BytesIO(data))
    except (FFmpegError, StopIteration, ValueError):
        raise ValueError("The graphic can't be read as an image") from None
    if max(frame.width, frame.height) > MAX_GRAPHIC_PIXELS:
        raise ValueError(f"A graphic can be at most {MAX_GRAPHIC_PIXELS} pixels wide and tall")
    if kind != "image/png":
        data = _png(frame.reformat(format="rgba").to_ndarray())
    return data, frame.width, frame.height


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


def _frame(source: Path | io.BytesIO) -> av.VideoFrame:
    with av.open(source if isinstance(source, io.BytesIO) else str(source), "r") as container:
        return next(container.decode(video=0))


def _png(rgba: np.ndarray) -> bytes:
    codec = av.CodecContext.create("png", "w")
    codec.height, codec.width = rgba.shape[:2]
    codec.pix_fmt = "rgba"
    packets = codec.encode(av.VideoFrame.from_ndarray(np.ascontiguousarray(rgba), format="rgba"))
    packets += codec.encode(None)
    return b"".join(bytes(packet) for packet in packets)
