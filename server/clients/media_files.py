"""Opening media files with FFmpeg to read them: all of it goes through here, since a file may be anything its uploader
made it."""

import io
from pathlib import Path

import av
from av.container import InputContainer

# The formats a file is read as. FFmpeg goes by a file's content, whatever its name says, and also knows playlists and
# descriptions of network streams, which name other files and addresses for it to open; it takes text behind an MP3's
# tag for one. More than what can be uploaded (server/production/uploads.py), for takes saved before that was checked.
_FORMATS = ",".join([
    "mp3", "wav", "w64", "ogg", "flac", "aac", "aiff", "caf",
    "mov", "matroska", "avi", "mpegts", "mpeg", "flv", "asf",
    # mjpeg: a JPEG with another picture behind it, as some phones store photos.
    "image2", "png_pipe", "apng", "gif", "mjpeg", "jpeg_pipe", "webp_pipe",
])

# A picture wider or taller than this is refused when it's uploaded: far past any frame a scene is put together at.
MAX_SIDE = 8192
# Pictures with more pixels aren't decoded at all: a file of less than a megabyte can hold one that takes gigabytes.
_MAX_PIXELS = {"max_pixels": str(MAX_SIDE * MAX_SIDE)}


def open_media(source: bytes | Path, *, format: str | None = None) -> InputContainer:
    """A media file (its bytes, or its path) to read, as one of the formats above, or only as format when it's given.
    Raises FFmpegError for anything else. Decoding a picture with too many pixels does too, and its stream may say it's
    0 wide."""
    container = av.open(
        str(source) if isinstance(source, Path) else io.BytesIO(source), "r", format=format,
        options={"format_whitelist": _FORMATS, **_MAX_PIXELS},
    )
    # What's given above holds while the file is opened, which already decodes a frame of some; this, from then on.
    for stream in container.streams.video:
        if stream.codec_context is not None:
            stream.codec_context.options = {**stream.codec_context.options, **_MAX_PIXELS}
    return container
