"""Joins a scene's clips and sounds into one MP4 that plays in a browser.

The picture is each shot's clip in turn, scaled to one size and frame rate (letterboxed when its shape differs), and
cut or held on its last frame to last as long as its shot. The sound is mixed here from separate files rather than
taken from the clips: voice lines and effects at their start times, and beds (ambience, music) under the whole scene,
looped when they're short, ducked under spoken lines when they're music, and faded out at the end; then the whole mix is
brought to the project's loudness standard (see loudness.py). The captions are a
text track that players can turn on (browsers ignore it, so the scene page plays them from their WebVTT file).
"""

import struct
from collections.abc import Generator, Iterator
from contextlib import closing
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
from av.audio.stream import AudioStream
from av.container import InputContainer
from av.error import BlockingIOError as NoFrameYet
from av.error import EOFError as NoMoreFrames
from av.error import FFmpegError
from av.filter import Graph
from av.video.stream import VideoStream

from server.clients.video_files import CRF, mp4_file
from server.production.captions import Cue, plain_segments
from server.production.loudness import Loudness, normalized

SAMPLE_RATE = 48_000
# AAC encodes 1024 samples a frame.
AUDIO_FRAME = 1024
AUDIO_BIT_RATE = 192_000
# Clips faster than this are slowed to it; there's no gain past it for footage made by models.
MAX_FPS = 30
# Every sound fades in and out this quickly, so starting or cutting one doesn't click.
EDGE_FADE_SECONDS = 0.02
# How much of a looped bed's end and start overlap, so the seam doesn't jump.
LOOP_CROSSFADE_SECONDS = 0.5
# Beds fade out over the scene's last second.
END_FADE_SECONDS = 1.0
# How far ducked beds drop under spoken lines, and how long they take to get there and back.
DUCK_DB = -10.0
DUCK_RAMP_SECONDS = 0.25


class AssemblyError(ValueError):
    """An input file can't be read as the media it should be."""


@dataclass(frozen=True)
class Clip:
    """A shot's picture, played for seconds."""

    path: Path
    seconds: float


@dataclass(frozen=True)
class Sound:
    """A sound played once from start (seconds into the scene)."""

    path: Path
    start: float
    gain_db: float


@dataclass(frozen=True)
class Bed:
    """A sound under the whole scene from its start."""

    path: Path
    gain_db: float
    loop: bool
    # Whether it drops under spoken lines.
    ducked: bool


def assemble(
    clips: list[Clip],
    sounds: list[Sound],
    beds: list[Bed],
    spoken: list[tuple[float, float]],
    captions: list[Cue] | None = None,
    loudness: Loudness | None = None,
) -> bytes:
    """An MP4 of the clips back to back with the sounds and beds mixed under them, and the captions as a text track;
    spoken lists the (start, end) of each spoken line, which ducked beds drop under. The mix is brought to loudness;
    without it, it's left at the levels it was mixed at."""
    if not clips:
        raise AssemblyError("A scene needs at least one clip")
    width, height, fps = _picture_format(clips)
    seconds = sum(clip.seconds for clip in clips)
    mix = _mix(round(seconds * SAMPLE_RATE), sounds, beds, spoken)
    if loudness:
        mix = normalized(mix, SAMPLE_RATE, loudness)
    with mp4_file() as path:
        with av.open(str(path), "w", format="mp4", options={"movflags": "faststart"}) as target:
            video = target.add_stream("libx264", rate=fps)
            video.width, video.height = width, height
            # yuv420p is what every browser plays.
            video.pix_fmt = "yuv420p"
            video.options = {"crf": str(CRF)}
            audio = target.add_stream("aac", rate=SAMPLE_RATE, layout="stereo")
            audio.bit_rate = AUDIO_BIT_RATE
            texts = _TextTrack(target, captions) if captions else None
            # Written in time order, so the file's video and audio are interleaved and it plays as it loads.
            written = 0
            for index, frame in enumerate(_pictures(clips, width, height, fps)):
                frame.pts, frame.time_base = index, 1 / fps
                if texts:
                    texts.write_until(float(index / fps))
                target.mux(video.encode(frame))
                written = _write_audio(target, audio, mix, written, round((index + 1) / fps * SAMPLE_RATE))
            _write_audio(target, audio, mix, written, mix.shape[1], last=True)
            if texts:
                texts.write_until(seconds)
            target.mux(video.encode())
            target.mux(audio.encode())
        return path.read_bytes()


# Picture


def _picture_format(clips: list[Clip]) -> tuple[int, int, Fraction]:
    """The largest clip's size (rounded down to even numbers, which H.264's yuv420p needs) and the highest frame
    rate, up to MAX_FPS."""
    sizes, rates = [], []
    for clip in clips:
        with _open(clip.path) as source:
            stream = _video_stream(source, clip.path)
            sizes.append((stream.width, stream.height))
            rate = stream.average_rate or stream.guessed_rate
            rates.append(Fraction(rate.numerator, rate.denominator) if rate else Fraction(MAX_FPS))
    width, height = max(sizes, key=lambda size: size[0] * size[1])
    return width // 2 * 2, height // 2 * 2, min(max(rates), Fraction(MAX_FPS))


def _pictures(clips: list[Clip], width: int, height: int, fps: Fraction) -> Iterator[av.VideoFrame]:
    """Every frame of the scene: each clip's for as long as its shot lasts."""
    for clip in clips:
        wanted = round(clip.seconds * fps)
        last = None
        count = 0
        # Closed when the clip is cut short, rather than when it's garbage collected.
        with closing(_clip_frames(clip.path, width, height, fps)) as frames:
            for frame in frames:
                if count == wanted:
                    break
                yield frame
                last, count = frame, count + 1
        if last is None:
            raise AssemblyError(f"{clip.path.name} has no frames")
        # A clip shorter than its shot holds its last frame.
        for _ in range(wanted - count):
            yield last


def _clip_frames(path: Path, width: int, height: int, fps: Fraction) -> Generator[av.VideoFrame]:
    """The clip's frames at the scene's size and frame rate."""
    with _open(path) as source:
        stream = _video_stream(source, path)
        graph = Graph()
        graph.link_nodes(
            graph.add_buffer(template=stream),
            graph.add("scale", f"{width}:{height}:force_original_aspect_ratio=decrease"),
            graph.add("pad", f"{width}:{height}:(ow-iw)/2:(oh-ih)/2"),
            graph.add("setsar", "1"),
            graph.add("fps", str(fps)),
            graph.add("format", "yuv420p"),
            graph.add("buffersink"),
        ).configure()
        for frame in source.decode(stream):
            graph.vpush(frame)
            yield from _pull(graph)
        graph.vpush(None)
        yield from _pull(graph)


def _pull(graph: Graph) -> Iterator[av.VideoFrame]:
    while True:
        try:
            yield graph.vpull()
        except (NoFrameYet, NoMoreFrames):
            return


# Sound


def _mix(length: int, sounds: list[Sound], beds: list[Bed], spoken: list[tuple[float, float]]) -> np.ndarray:
    """The scene's sound: length stereo samples at SAMPLE_RATE, as floats from -1 to 1."""
    mix = np.zeros((2, length), dtype=np.float32)
    for sound in sounds:
        samples = _faded(_samples(sound.path)) * _gain(sound.gain_db)
        start = round(sound.start * SAMPLE_RATE)
        end = min(length, start + samples.shape[1])
        if end > start:
            mix[:, start:end] += samples[:, : end - start]
    duck = _duck_envelope(length, spoken)
    for bed in beds:
        samples = _samples(bed.path)
        if not samples.shape[1]:
            continue
        if bed.loop:
            samples = _looped(samples, length)
        samples = _faded(samples[:, :length]) * _gain(bed.gain_db)
        span = samples.shape[1]
        # Faded out over the scene's end; one that ends sooner was faded at its own end above.
        fade = min(round(END_FADE_SECONDS * SAMPLE_RATE), length)
        if span == length and fade:
            samples[:, -fade:] *= np.linspace(1, 0, fade, dtype=np.float32)
        if bed.ducked:
            samples *= duck[:span]
        mix[:, :span] += samples
    # Sounds cut at the scene's end are faded there.
    return _faded(mix)


def _samples(path: Path) -> np.ndarray:
    """The file's sound as stereo samples at SAMPLE_RATE, shape (2, samples)."""
    resampler = av.AudioResampler(format="fltp", layout="stereo", rate=SAMPLE_RATE)
    chunks = []
    with _open(path) as source:
        stream = _audio_stream(source, path)
        for frame in source.decode(stream):
            chunks.extend(resampled.to_ndarray() for resampled in resampler.resample(frame))
    chunks.extend(resampled.to_ndarray() for resampled in resampler.resample(None))
    if not chunks:
        return np.zeros((2, 0), dtype=np.float32)
    return np.concatenate(chunks, axis=1).astype(np.float32)


def _looped(samples: np.ndarray, length: int) -> np.ndarray:
    """The samples repeated to at least length, each repeat crossfaded into the one before."""
    overlap = min(round(LOOP_CROSSFADE_SECONDS * SAMPLE_RATE), samples.shape[1] // 2)
    fade_in = np.linspace(0, 1, overlap, dtype=np.float32)
    looped = samples
    while looped.shape[1] < length:
        seam = looped[:, looped.shape[1] - overlap :] * (1 - fade_in) + samples[:, :overlap] * fade_in
        looped = np.concatenate([looped[:, : looped.shape[1] - overlap], seam, samples[:, overlap:]], axis=1)
    return looped


def _faded(samples: np.ndarray) -> np.ndarray:
    """The samples with a short fade in and out."""
    samples = samples.copy()
    fade = min(round(EDGE_FADE_SECONDS * SAMPLE_RATE), samples.shape[1] // 2)
    if fade:
        ramp = np.linspace(0, 1, fade, dtype=np.float32)
        samples[:, :fade] *= ramp
        samples[:, -fade:] *= ramp[::-1]
    return samples


def _duck_envelope(length: int, spoken: list[tuple[float, float]]) -> np.ndarray:
    """The gain of ducked beds at each sample: DUCK_DB during spoken lines, ramping down before and up after."""
    ramp = round(DUCK_RAMP_SECONDS * SAMPLE_RATE)
    # How far down each sample is, from 0 (not at all) to 1 (by DUCK_DB).
    depth = np.zeros(length, dtype=np.float32)
    for start, end in spoken:
        first, last = max(0, round(start * SAMPLE_RATE) - ramp), min(length, round(end * SAMPLE_RATE) + ramp)
        if last <= first:
            continue
        index = np.arange(first, last, dtype=np.float32)
        down = (index - (start * SAMPLE_RATE - ramp)) / ramp
        up = ((end * SAMPLE_RATE + ramp) - index) / ramp
        depth[first:last] = np.maximum(depth[first:last], np.clip(np.minimum(down, up), 0, 1))
    return (10 ** (DUCK_DB * depth / 20)).astype(np.float32)


def _gain(db: float) -> float:
    return 10 ** (db / 20)


def _write_audio(target, stream, mix: np.ndarray, written: int, until: int, *, last: bool = False) -> int:
    """Encode the mix's samples from written up to until, in whole AAC frames unless it's the last of them; return
    how many samples are written."""
    while until - written >= AUDIO_FRAME or (last and until > written):
        size = min(AUDIO_FRAME, until - written)
        frame = av.AudioFrame.from_ndarray(
            np.ascontiguousarray(mix[:, written : written + size]), format="fltp", layout="stereo"
        )
        frame.sample_rate, frame.pts, frame.time_base = SAMPLE_RATE, written, Fraction(1, SAMPLE_RATE)
        target.mux(stream.encode(frame))
        written += size
    return written


# Captions


class _TextTrack:
    """The captions as an MP4 text track (mov_text), written as the scene reaches each one's start."""

    TIME_BASE = Fraction(1, 1000)

    def __init__(self, target, captions: list[Cue]):
        self.target = target
        # There's no encoder to open: mov_text samples are simple enough to write as they are.
        self.stream = target.add_mux_stream("mov_text")
        self.segments = plain_segments(captions)
        self.next = 0

    def write_until(self, seconds: float) -> None:
        """Write every caption that starts by seconds; the MP4 shows no text in the gaps between them."""
        while self.next < len(self.segments) and self.segments[self.next].start <= seconds:
            segment = self.segments[self.next]
            text = segment.text.encode()
            # A mov_text sample is the text's length in bytes, then the text.
            packet = av.Packet(struct.pack(">H", len(text)) + text)
            packet.stream, packet.time_base = self.stream, self.TIME_BASE
            packet.pts = packet.dts = round(segment.start * 1000)
            packet.duration = round(segment.end * 1000) - packet.pts
            self.target.mux(packet)
            self.next += 1


# Files


def _open(path: Path) -> InputContainer:
    try:
        return av.open(str(path))
    except FFmpegError as error:
        raise AssemblyError(f"{path.name} can't be read: {error}") from error


def _video_stream(source: InputContainer, path: Path) -> VideoStream:
    if not source.streams.video:
        raise AssemblyError(f"{path.name} has no video")
    return source.streams.video[0]


def _audio_stream(source: InputContainer, path: Path) -> AudioStream:
    if not source.streams.audio:
        raise AssemblyError(f"{path.name} has no audio")
    return source.streams.audio[0]
