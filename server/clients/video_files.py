"""Video files made by models: copying one without its soundtrack, without encoding its frames again, and encoding
frames a local model made. Both write the index before the movie data, so a browser can play the file before it's
loaded."""

import io
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from fractions import Fraction
from pathlib import Path
from typing import Any

import av
from av.error import FFmpegError

# x264's quality setting for encoded frames: 18 is visually lossless for most footage.
CRF = 18


def without_audio(mp4: bytes) -> bytes:
    """The MP4 with only its video track."""
    with mp4_file() as path:
        with (
            av.open(io.BytesIO(mp4), "r") as source,
            av.open(str(path), "w", format="mp4", options={"movflags": "faststart"}) as target,
        ):
            video = source.streams.video[0]
            stream = target.add_stream_from_template(video)
            for packet in source.demux(video):
                # Demuxing ends with an empty packet that only marks the end of the stream.
                if packet.dts is None:
                    continue
                packet.stream = stream
                target.mux(packet)
        return path.read_bytes()


def frame_size(mp4: bytes) -> tuple[int, int]:
    """The width and height of the video's frames, in pixels."""
    with av.open(io.BytesIO(mp4), "r") as source:
        video = source.streams.video[0]
        return video.width, video.height


def video_length(mp4: bytes | Path) -> tuple[float, int] | None:
    """How long the video (its bytes, or its file) is, in seconds and in frames, or None if it can't be read."""
    try:
        with av.open(str(mp4) if isinstance(mp4, Path) else io.BytesIO(mp4), "r") as source:
            video = source.streams.video[0]
            if video.duration is not None and video.time_base is not None:
                seconds = float(video.duration * video.time_base)
            elif source.duration is not None:
                seconds = source.duration / av.time_base
            else:
                return None
            frames = video.frames or round(seconds * float(video.average_rate or 0))
            return seconds, frames
    except (FFmpegError, IndexError, ValueError, OSError):
        return None


def mp4_from_frames(frames: Any, fps: int) -> bytes:
    """An H.264 MP4, without sound, of frames: an array of shape (frames, height, width, 3) of 8-bit RGB."""
    with mp4_file() as path:
        with av.open(str(path), "w", format="mp4", options={"movflags": "faststart"}) as target:
            stream = target.add_stream("libx264", rate=Fraction(fps))
            stream.height, stream.width = frames.shape[1], frames.shape[2]
            # yuv420p is what every browser plays.
            stream.pix_fmt = "yuv420p"
            stream.options = {"crf": str(CRF)}
            for frame in frames:
                target.mux(stream.encode(av.VideoFrame.from_ndarray(frame, format="rgb24")))
            target.mux(stream.encode())
        return path.read_bytes()


@contextmanager
def mp4_file() -> Iterator[Path]:
    """A path to write an MP4 at. Moving its index to the front reopens it by its name, so it's a file, not memory."""
    with tempfile.TemporaryDirectory() as folder:
        yield Path(folder) / "video.mp4"
