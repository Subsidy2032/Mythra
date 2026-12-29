"""Audio handling shared by the local music and sound models: reading a track as samples, and saving their output.

soundfile and soxr are the optional "local" extra, so they're imported inside the functions; numpy, which every
server has, is imported beside them.
"""

import io
from typing import Any


def read_samples(data: bytes, sample_rate: int) -> Any:
    """An audio file (WAV, FLAC, Ogg, Opus or MP3) as a float32 array of shape (channels, samples) at sample_rate,
    in stereo. M4A can't be read without ffmpeg, so it's refused."""
    import numpy as np
    import soundfile
    import soxr

    try:
        samples, rate = soundfile.read(io.BytesIO(data), dtype="float32", always_2d=True)
    except soundfile.LibsndfileError as error:
        raise ValueError(f"The audio can't be read (WAV, FLAC, Ogg, Opus and MP3 can): {error}") from error
    if rate != sample_rate:
        samples = soxr.resample(samples, rate, sample_rate)
    if samples.shape[1] == 1:
        samples = np.repeat(samples, 2, axis=1)
    return np.ascontiguousarray(samples[:, :2].T)


def to_mp3(samples: Any, sample_rate: int) -> bytes:
    """Samples of shape (channels, samples) as an MP3 file, clipped to the range a file can hold."""
    import numpy as np
    import soundfile

    output = io.BytesIO()
    soundfile.write(output, np.clip(samples.T, -1.0, 1.0), sample_rate, format="MP3")
    return output.getvalue()


def make_loop(samples: Any, sample_rate: int, crossfade_seconds: float) -> Any:
    """Samples that loop without a click: the last crossfade_seconds are faded into the start and cut off, so the
    result is that much shorter than what it's made from."""
    import numpy as np

    overlap = min(int(crossfade_seconds * sample_rate), samples.shape[1] // 2)
    if overlap == 0:
        return samples
    # Equal-power fades, so the level doesn't dip in the middle of the crossfade.
    fade = np.linspace(0.0, 1.0, overlap, dtype=np.float32)
    head, body, tail = samples[:, :overlap], samples[:, overlap:-overlap], samples[:, -overlap:]
    blended = head * np.sqrt(fade) + tail * np.sqrt(1.0 - fade)
    return np.concatenate([blended, body], axis=1)
