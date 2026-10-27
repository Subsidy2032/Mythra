"""Changes to video files made by models, which copy the frames as they are instead of encoding them again."""

import io
import tempfile
from pathlib import Path

import av


def without_audio(mp4: bytes) -> bytes:
    """The MP4 with only its video track. Its index comes before the movie data, so a browser can play it before
    it's loaded."""
    # Moving the index to the front reopens the output by its name, so it's written to a file, not to memory.
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "video.mp4"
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
