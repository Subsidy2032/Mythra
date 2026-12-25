"""Files a user made elsewhere and uploads as takes: what each kind can be, reading what a file really is (whatever
its name says), and the types media files are served as."""

import io
from collections.abc import Callable
from dataclasses import dataclass

import av
from av.error import FFmpegError
from av.stream import Disposition

from server.production.audio import EXTENSIONS as AUDIO_EXTENSIONS
from server.production.audio import MEDIA_TYPES as AUDIO_TYPES
from server.production.audio import read_audio
from server.production.captions import read_webvtt
from server.production.graphics import read_image

# Below the client's own limit on a request (MAX_REQUEST_BODY in client/next.config.ts), so the API is what says so.
MAX_UPLOAD_BYTES = 150 * 1024 * 1024

# What can be uploaded for each kind of file the steps make, by the extension the steps' own files have.
ACCEPTED: dict[str, tuple[str, ...]] = {
    ".png": (".png", ".jpg", ".jpeg", ".webp"),
    ".mp3": tuple(AUDIO_EXTENSIONS.values()),
    ".mp4": (".mp4", ".mov", ".webm", ".mkv"),
    ".vtt": (".vtt",),
}

# What sound and video files are served as, by their extension; the server doesn't know all of them by itself.
MEDIA_TYPES: dict[str, str] = {
    **AUDIO_TYPES,
    ".mp4": "video/mp4",
    # Not video/quicktime, which some browsers refuse for a file they can play.
    ".mov": "video/mp4",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
}


@dataclass(frozen=True)
class Upload:
    """An uploaded file as it's kept: its bytes, the extension it's saved with, and how long it lasts when it's
    sound."""

    data: bytes
    extension: str
    seconds: float | None = None


def read_upload(kind: str, data: bytes) -> Upload:
    """The file as the take of a step whose own files have the extension kind. Raises ValueError, saying what's wrong
    with it, for one the scene couldn't use."""
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError(f"A file can be at most {MAX_UPLOAD_BYTES // 1024 // 1024} MB")
    if kind not in _READERS:
        raise ValueError(f"A {kind} file can't be uploaded")
    return _READERS[kind](data)


def _picture(data: bytes) -> Upload:
    return Upload(read_image(data, "picture")[0], ".png")


def _sound(data: bytes) -> Upload:
    extension, seconds = read_audio(data)
    return Upload(data, extension, seconds)


def _captions(data: bytes) -> Upload:
    read_webvtt(data)
    return Upload(data, ".vtt")


# How a Matroska file starts, which WebM is a kind of (an EBML header), and the ID of the element there that says which.
_EBML = b"\x1a\x45\xdf\xa3"
_DOC_TYPE = b"\x42\x82"


def _video(data: bytes) -> Upload:
    """A video as it is, whatever its codecs: assembly reads any that FFmpeg does. Refused are files it can't read, and
    clips stored turned, since assembly (like the search for faces) takes frames as they're stored."""
    matroska = data.startswith(_EBML)
    try:
        # Read as one of the formats accepted and nothing else: left to guess, FFmpeg also follows playlists, which
        # name other files.
        with av.open(io.BytesIO(data), "r", format="matroska" if matroska else "mov") as source:
            # A song's cover counts as a video stream.
            if not source.streams.video or source.streams.video[0].disposition & Disposition.attached_pic:
                raise ValueError("The file has sound but no picture. Upload a video")
            rotation = next(source.decode(source.streams.video[0])).rotation
            brand = source.metadata.get("major_brand", "qt").strip()
    except (FFmpegError, StopIteration) as error:
        raise ValueError(
            "The file isn't an MP4, MOV, WebM or MKV video that can be read. Export it as an MP4 with H.264 video, and "
            "upload that"
        ) from error
    if rotation:
        raise ValueError(
            "The video is stored on its side or upside down, and the scene would show it that way. Export it again the "
            "right way up, and upload that"
        )
    if matroska:
        # The type comes after its size, which takes up to 8 bytes.
        doc_type = data[:128].partition(_DOC_TYPE)[2]
        return Upload(data, ".webm" if b"webm" in doc_type[:12] else ".mkv")
    return Upload(data, ".mov" if brand == "qt" else ".mp4")


_READERS: dict[str, Callable[[bytes], Upload]] = {
    ".png": _picture,
    ".mp3": _sound,
    ".mp4": _video,
    ".vtt": _captions,
}
