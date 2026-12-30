"""Audio handling shared by the local music and sound models: saving their output, and making it loop.

soundfile is the optional "local" extra, so it's imported inside the function; numpy, which every server has, is
imported beside it. What only one of the two models needs is kept with its runner (ace_step_music.read_samples), so
neither client has to list a library for the other's sake.
"""

import io
from typing import Any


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
