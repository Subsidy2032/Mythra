"""Joins a scene's clips and sounds into one MP4 that plays in a browser.

The picture is each shot's clip from its start time (from its offset into the clip, when its start is trimmed off),
scaled to one size and frame rate (letterboxed when its shape differs), and cut or held on its last frame to last as
long as its shot. Clips that overlap dissolve from one to the
next, a clip can fade in from black and out to it, and where no clip plays the picture is black. The sound is mixed
here from separate files rather than taken from the clips: voice lines and effects at their start times, and beds
(ambience, music) under the whole picture, looped when they're short, ducked under spoken lines when they're music, and
faded in and out with it, unless a bed has a place of its own (when it comes in and goes out, how far into its file
it starts, and its fades); then the whole mix is brought to the project's loudness standard (see loudness.py). The
captions are a text track that players can turn on (browsers ignore it, so the scene page plays them from their WebVTT
file).
"""

import struct
from collections.abc import Generator, Iterator
from contextlib import closing
from dataclasses import dataclass, replace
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
from server.production.models import required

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
# How far ducked beds drop under spoken lines, and how long they take to get there and back.
DUCK_DB = -10.0
DUCK_RAMP_SECONDS = 0.25


class AssemblyError(ValueError):
    """An input file can't be read as the media it should be."""


@dataclass(frozen=True)
class Clip:
    """A shot's picture, played for seconds from start (seconds into the scene), or without a start, from where the
    clip before it ends. It fades in from black over fade_in seconds and out to black over fade_out. It plays from
    offset seconds into its file."""

    path: Path
    seconds: float
    start: float | None = None
    fade_in: float = 0
    fade_out: float = 0
    offset: float = 0

    @property
    def end(self) -> float:
        return required(self.start, "The clip has no start yet") + self.seconds


@dataclass(frozen=True)
class Span:
    """When beds play (from start to end, seconds into the scene) and how long they take to fade in and out."""

    start: float
    end: float
    fade_in: float = 0
    fade_out: float = 0


@dataclass(frozen=True)
class Sound:
    """A sound played once from start (seconds into the scene): its file from offset seconds in, without its last
    trim_end seconds, fading out over fade_out (every sound fades quickly at its ends anyway, so it doesn't click)."""

    path: Path
    start: float
    gain_db: float
    offset: float = 0
    trim_end: float = 0
    fade_out: float = 0


@dataclass(frozen=True)
class Bed:
    """A sound under the picture: all of it, fading in and out with it, unless it has a place of its own."""

    path: Path
    gain_db: float
    loop: bool
    # Whether it drops under spoken lines.
    ducked: bool
    # When it comes in and goes out (seconds into the scene) and how long it takes to fade in and out; None for
    # the picture's.
    start: float | None = None
    end: float | None = None
    fade_in: float | None = None
    fade_out: float | None = None
    # How far into its file it starts playing.
    offset: float = 0


def assemble(
    clips: list[Clip],
    sounds: list[Sound],
    beds: list[Bed],
    spoken: list[tuple[float, float]],
    captions: list[Cue] | None = None,
    loudness: Loudness | None = None,
    seconds: float | None = None,
) -> bytes:
    """An MP4 of the clips, in order of their starts, with the sounds and beds mixed under them, and the captions as a
    text track; spoken lists the (start, end) of each spoken line, which ducked beds drop under. The mix is brought to
    loudness; without it, it's left at the levels it was mixed at. The scene lasts seconds (black after the last clip),
    or without it until the last clip ends."""
    if not clips:
        raise AssemblyError("A scene needs at least one clip")
    clips = _placed(clips)
    width, height, fps = _picture_format(clips)
    seconds = max(clip.end for clip in clips) if seconds is None else seconds
    # Beds play under the picture, fading in and out with it.
    span = Span(clips[0].start or 0, clips[-1].end, clips[0].fade_in, clips[-1].fade_out)
    mix = _mix(round(seconds * SAMPLE_RATE), sounds, beds, spoken, span)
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
            for index, frame in enumerate(_pictures(clips, width, height, fps, round(seconds * fps))):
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


def _placed(clips: list[Clip]) -> list[Clip]:
    """The clips with their starts, each without one starting where the one before it ends, in order of their starts."""
    placed: list[Clip] = []
    for clip in clips:
        start = clip.start if clip.start is not None else (placed[-1].end if placed else 0.0)
        placed.append(replace(clip, start=start))
    return sorted(placed, key=lambda clip: clip.end - clip.seconds)


def _pictures(clips: list[Clip], width: int, height: int, fps: Fraction, count: int) -> Iterator[av.VideoFrame]:
    """The scene's count frames: each clip's frames from its start for as long as its shot lasts, faded to black at its
    fades, blended where clips overlap, and black where none plays."""
    spans = [(round((clip.start or 0) * fps), round(clip.end * fps)) for clip in clips]
    black = None
    # Each clip's frames, opened when it starts and closed when it ends (or the scene does).
    playing: dict[int, Iterator[av.VideoFrame]] = {}
    try:
        for index in range(count):
            layers = []
            for number, (first, end) in enumerate(spans):
                if first <= index < end:
                    if number not in playing:
                        playing[number] = _held_frames(clips[number], width, height, fps, end - first)
                    layers.append((number, next(playing[number])))
                elif index >= end and number in playing:
                    _close(playing.pop(number))
            weights = [_weight(clips[number], spans, number, index, fps) for number, _ in layers]
            if len(layers) == 1 and weights[0] == 1:
                yield layers[0][1]
                continue
            if black is None:
                black = _black(width, height)
            picture = black * (1 - sum(weights))
            for (_, frame), weight in zip(layers, weights, strict=True):
                picture += frame.to_ndarray().astype(np.float32) * weight
            yield av.VideoFrame.from_ndarray(np.clip(np.rint(picture), 0, 255).astype(np.uint8), format="yuv420p")
    finally:
        for frames in playing.values():
            _close(frames)


def _weight(clip: Clip, spans: list[tuple[int, int]], number: int, index: int, fps: Fraction) -> float:
    """How much of frame index is the clip's picture (the rest is the other clip it dissolves with, or black): its
    share of a dissolve with the clip before or after it, times how far it has faded in or out."""
    first, end = spans[number]
    weight = 1.0
    # Over a dissolve, the earlier clip's share goes from 1 to 0 and the later one's from 0 to 1.
    if number > 0 and index < spans[number - 1][1]:
        weight *= (index - first + 0.5) / (spans[number - 1][1] - first)
    if number + 1 < len(spans) and index >= spans[number + 1][0]:
        weight *= (end - index - 0.5) / (end - spans[number + 1][0])
    fade_in, fade_out = round(clip.fade_in * fps), round(clip.fade_out * fps)
    if fade_in and index - first < fade_in:
        weight *= (index - first + 0.5) / fade_in
    if fade_out and end - index <= fade_out:
        weight *= (end - index - 0.5) / fade_out
    return weight


def _held_frames(clip: Clip, width: int, height: int, fps: Fraction, wanted: int) -> Iterator[av.VideoFrame]:
    """wanted frames of the clip from its offset: cut when it's longer, and holding its last frame when it's
    shorter."""
    last = None
    count = 0
    skip = round(clip.offset * fps)
    # Closed when the clip is cut short, rather than when it's garbage collected.
    with closing(_clip_frames(clip.path, width, height, fps)) as frames:
        for frame in frames:
            if skip:
                last, skip = frame, skip - 1
                continue
            if count == wanted:
                break
            yield frame
            last, count = frame, count + 1
    if last is None:
        raise AssemblyError(f"{clip.path.name} has no frames")
    for _ in range(wanted - count):
        yield last


def _black(width: int, height: int) -> np.ndarray:
    """A black yuv420p picture, as VideoFrame.to_ndarray gives one: the luma plane (black is 16), then both chroma
    planes (neutral is 128)."""
    picture = np.full((height * 3 // 2, width), 128, dtype=np.float32)
    picture[:height] = 16
    return picture


def _close(frames: Iterator[av.VideoFrame]) -> None:
    close = getattr(frames, "close", None)
    if close:
        close()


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


def _mix(
    length: int, sounds: list[Sound], beds: list[Bed], spoken: list[tuple[float, float]], span: Span | None = None
) -> np.ndarray:
    """The scene's sound: length stereo samples at SAMPLE_RATE, as floats from -1 to 1. Beds without a place of their
    own play over span, by default the whole scene."""
    mix = np.zeros((2, length), dtype=np.float32)
    for sound in sounds:
        samples = _samples(sound.path)
        samples = samples[:, round(sound.offset * SAMPLE_RATE) : samples.shape[1] - round(sound.trim_end * SAMPLE_RATE)]
        samples = _faded(samples) * _gain(sound.gain_db)
        fade_out = min(round(sound.fade_out * SAMPLE_RATE), samples.shape[1])
        if fade_out:
            samples[:, -fade_out:] *= np.linspace(1, 0, fade_out, dtype=np.float32)
        start = round(sound.start * SAMPLE_RATE)
        end = min(length, start + samples.shape[1])
        if end > start:
            mix[:, start:end] += samples[:, : end - start]
    duck = _duck_envelope(length, spoken)
    span = span or Span(0, length / SAMPLE_RATE)
    for bed in beds:
        start, end = _or(bed.start, span.start), _or(bed.end, span.end)
        first, until = round(start * SAMPLE_RATE), min(length, round(end * SAMPLE_RATE))
        samples = _samples(bed.path)
        if not samples.shape[1] or until <= first:
            continue
        skip = round(bed.offset * SAMPLE_RATE)
        samples = _looped(samples, until - first, skip) if bed.loop else samples[:, skip:]
        samples = _faded(samples[:, : until - first]) * _gain(bed.gain_db)
        played = samples.shape[1]
        # Faded in and out with the picture, or as its own place says; one that ends sooner was faded at its own
        # end above.
        fade_in = min(round(_or(bed.fade_in, span.fade_in) * SAMPLE_RATE), played)
        if fade_in:
            samples[:, :fade_in] *= np.linspace(0, 1, fade_in, dtype=np.float32)
        fade_out = min(round(_or(bed.fade_out, span.fade_out) * SAMPLE_RATE), played)
        if played == until - first and fade_out:
            samples[:, -fade_out:] *= np.linspace(1, 0, fade_out, dtype=np.float32)
        if bed.ducked:
            samples *= duck[first : first + played]
        mix[:, first : first + played] += samples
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


def _looped(samples: np.ndarray, length: int, skip: int = 0) -> np.ndarray:
    """The samples repeated to at least length, each repeat crossfaded into the one before, starting skip samples into
    the loop."""
    overlap = min(round(LOOP_CROSSFADE_SECONDS * SAMPLE_RATE), samples.shape[1] // 2)
    fade_in = np.linspace(0, 1, overlap, dtype=np.float32)
    # The loop comes round again every period: its length, less what each repeat overlaps the one before.
    skip %= max(samples.shape[1] - overlap, 1)
    looped = samples
    while looped.shape[1] < skip + length:
        seam = looped[:, looped.shape[1] - overlap :] * (1 - fade_in) + samples[:, :overlap] * fade_in
        looped = np.concatenate([looped[:, : looped.shape[1] - overlap], seam, samples[:, overlap:]], axis=1)
    return looped[:, skip:]


def _or(value: float | None, default: float) -> float:
    return default if value is None else value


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
