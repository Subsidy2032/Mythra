"""Bringing a scene's mix to a loudness standard, as broadcasters and platforms ask of what they play.

Loudness is measured as ITU-R BS.1770 describes (integrated over the whole programme, in LUFS) with FFmpeg's ebur128
filter, and the mix is turned up or down to the target. Peaks that then pass the standard's true-peak ceiling are held
under it by a limiter, which takes a little loudness with them, so the two are repeated until both are met.
"""

from dataclasses import dataclass
from fractions import Fraction

import av
import numpy as np
from av.error import BlockingIOError as NoFrameYet
from av.error import EOFError as NoMoreFrames
from av.filter import Graph

from server.production.models import LoudnessTarget


@dataclass(frozen=True)
class Loudness:
    # Integrated loudness, in LUFS (the same scale as LKFS).
    lufs: float
    # The highest true peak allowed, in dBTP.
    true_peak_db: float


@dataclass(frozen=True)
class Standard:
    label: str
    loudness: Loudness


# Web platforms (YouTube, Instagram, TikTok, Spotify) play at about -14 LUFS; broadcasters require their standard.
STANDARDS: dict[LoudnessTarget, Standard] = {
    "web": Standard("Web and social", Loudness(-14, -1)),
    "ebu_r128": Standard("TV in Europe (EBU R128)", Loudness(-23, -1)),
    "atsc_a85": Standard("TV in the US (ATSC A/85)", Loudness(-24, -2)),
}
# How far under the ceiling the limiter holds peaks: encoding to AAC raises them a little.
HEADROOM_DB = 0.5
# How close to the target the loudness has to come; standards allow about 1 LU either way.
TOLERANCE_LU = 0.1
# How many times the mix is turned up and limited at most, for the loudness the limiter takes.
MAX_PASSES = 4
# BS.1770 ignores blocks quieter than this, so a mix measured at it has no sound to measure.
SILENT_LUFS = -70.0
# Samples fed to the filters at a time.
CHUNK = 4800


@dataclass(frozen=True)
class Measurement:
    lufs: float
    true_peak_db: float


def normalized(samples: np.ndarray, sample_rate: int, target: Loudness) -> np.ndarray:
    """The stereo samples (shape (2, n), floats) at the target's loudness with their true peaks under its ceiling;
    silence is left as it is."""
    # Peaks are held under the ceiling with room to spare, so the encoded file stays under it too.
    ceiling_db = target.true_peak_db - HEADROOM_DB
    for _ in range(MAX_PASSES):
        measured = measure(samples, sample_rate)
        if measured.lufs <= SILENT_LUFS:
            return samples
        gain_db = target.lufs - measured.lufs
        peak_db = measured.true_peak_db + gain_db
        if abs(gain_db) <= TOLERANCE_LU and measured.true_peak_db <= ceiling_db:
            break
        samples = samples * np.float32(10 ** (gain_db / 20))
        if peak_db <= ceiling_db:
            break
        samples = _limited(samples, sample_rate, ceiling_db)
    return samples


def measure(samples: np.ndarray, sample_rate: int) -> Measurement:
    """The samples' integrated loudness and their highest true peak (over every channel)."""
    metadata = {}
    for frame in _filtered(samples, sample_rate, "ebur128", "metadata=1:peak=true"):
        metadata = frame.metadata
    if not metadata:
        return Measurement(SILENT_LUFS, -float("inf"))
    peak = float(metadata["lavfi.r128.true_peak"])
    return Measurement(float(metadata["lavfi.r128.I"]), float(20 * np.log10(peak)) if peak > 0 else -float("inf"))


def _limited(samples: np.ndarray, sample_rate: int, ceiling_db: float) -> np.ndarray:
    """The samples with their peaks held under the ceiling. The limiter's own levelling is off, so nothing else
    changes, and its look-ahead delay is taken out, so the sound stays in time with the picture."""
    options = f"limit={10 ** (ceiling_db / 20)}:level=0:latency=1:attack=5:release=50"
    chunks = [frame.to_ndarray() for frame in _filtered(samples, sample_rate, "alimiter", options)]
    limited = np.concatenate(chunks, axis=1) if chunks else np.zeros((2, 0), dtype=np.float32)
    # The look-ahead is taken out from the start, so the end may come out a little short.
    out = np.zeros_like(samples)
    out[:, : min(limited.shape[1], samples.shape[1])] = limited[:, : samples.shape[1]]
    return out


def _filtered(samples: np.ndarray, sample_rate: int, name: str, options: str):
    """The samples' frames after an FFmpeg audio filter."""
    graph = Graph()
    graph.link_nodes(
        graph.add_abuffer(format="fltp", sample_rate=sample_rate, layout="stereo", time_base=Fraction(1, sample_rate)),
        graph.add(name, options),
        graph.add("aformat", "sample_fmts=fltp"),
        graph.add("abuffersink"),
    ).configure()
    for start in range(0, samples.shape[1], CHUNK):
        frame = av.AudioFrame.from_ndarray(
            np.ascontiguousarray(samples[:, start : start + CHUNK], dtype=np.float32), format="fltp", layout="stereo"
        )
        frame.sample_rate, frame.pts, frame.time_base = sample_rate, start, Fraction(1, sample_rate)
        graph.push(frame)
        yield from _pull(graph)
    graph.push(None)
    yield from _pull(graph)


def _pull(graph: Graph):
    while True:
        try:
            yield graph.pull()
        except (NoFrameYet, NoMoreFrames):
            return
