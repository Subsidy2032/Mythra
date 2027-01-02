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

A scene can end on a card: a graphic (a logo, with its transparency, or a whole picture) drawn over the end of the
picture and held after it over a background colour, which the last clip fades out to. The beds play on under it.
"""

import logging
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

from server.clients.media_files import open_media
from server.clients.video_files import CRF, mp4_file
from server.logs import log_event
from server.production.audio import DecodedSound, InvalidAudioError, resampled
from server.production.captions import Cue, plain_segments
from server.production.graphics import graphic_pixels, graphic_size
from server.production.loudness import Loudness, normalized
from server.production.models import required

logger = logging.getLogger(__name__)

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
# Off the middle of the frame, an end card's graphic keeps this far from its edges, as a share of the frame's height.
CARD_MARGIN = 0.05
# Where each position puts the graphic, across and down: 0 at the start, 0.5 in the middle, 1 at the end.
_ANCHORS = {
    "top_left": (0, 0), "top": (0.5, 0), "top_right": (1, 0),
    "left": (0, 0.5), "center": (0.5, 0.5), "right": (1, 0.5),
    "bottom_left": (0, 1), "bottom": (0.5, 1), "bottom_right": (1, 1),
}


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
    trim_end seconds, fading out over fade_out (every sound fades quickly at its ends anyway, so it doesn't click).
    With seconds, it plays at most that long; a clip's sound (silent_without_audio) is a video file, which is silence
    when it has no soundtrack."""

    path: Path
    start: float
    gain_db: float
    offset: float = 0
    trim_end: float = 0
    fade_out: float = 0
    seconds: float | None = None
    silent_without_audio: bool = False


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


@dataclass(frozen=True)
class Card:
    """A graphic drawn over the scene from start to end (seconds into it), fading in over fade_in; over fade_out, it
    and everything under it fade to black. It's fitted into size of the frame, keeping its shape, at position (see
    _ANCHORS). Where it's held after the last clip, the picture under it is background (an (r, g, b) colour), which
    the last clip fades out to, rather than black."""

    path: Path
    start: float
    end: float
    fade_in: float = 0
    fade_out: float = 0
    size: float = 1
    position: str = "center"
    background: tuple[int, int, int] = (0, 0, 0)


def assemble(
    clips: list[Clip],
    sounds: list[Sound],
    beds: list[Bed],
    spoken: list[tuple[float, float]],
    captions: list[Cue] | None = None,
    loudness: Loudness | None = None,
    seconds: float | None = None,
    card: Card | None = None,
) -> bytes:
    """An MP4 of the clips, in order of their starts, with the sounds and beds mixed under them, the card over its
    end, and the captions as a text track; spoken lists the (start, end) of each spoken line, which ducked beds drop
    under. The mix is brought to loudness; without it, it's left at the levels it was mixed at. The scene lasts seconds
    (black after the last clip and the card), or without it until the last clip ends."""
    if not clips:
        raise AssemblyError("A scene needs at least one clip")
    clips = _placed(clips)
    width, height, fps = _picture_format(clips)
    seconds = max(clip.end for clip in clips) if seconds is None else seconds
    # Beds play under the picture, and the card held after it, fading in and out with them.
    span = Span(clips[0].start or 0, clips[-1].end, clips[0].fade_in, clips[-1].fade_out)
    if card and card.end > span.end:
        span = replace(span, end=card.end, fade_out=card.fade_out or span.fade_out)
    layer = _card_layer(card, clips[-1], width, height, fps) if card else None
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
            for index, frame in enumerate(_pictures(clips, width, height, fps, round(seconds * fps), layer)):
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


def _pictures(
    clips: list[Clip], width: int, height: int, fps: Fraction, count: int, card: "_CardLayer | None" = None
) -> Iterator[av.VideoFrame]:
    """The scene's count frames: each clip's frames from its start for as long as its shot lasts, faded to black at its
    fades, blended where clips overlap, and black where none plays; with the card drawn over its frames."""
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
            covered = card is not None and card.first <= index < card.end
            if len(layers) == 1 and weights[0] == 1 and not covered:
                yield layers[0][1]
                continue
            if black is None:
                black = _black(width, height)
            under = card.background if card and card.background_from <= index < card.end else black
            picture = under * (1 - sum(weights))
            for (_, frame), weight in zip(layers, weights, strict=True):
                picture += frame.to_ndarray().astype(np.float32) * weight
            if card and covered:
                picture = card.over(picture, index, black)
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


@dataclass(frozen=True)
class _CardLayer:
    """A card in frames: drawn over frames first to end, fading in over fade_in frames and to black over fade_out.
    image is its yuv420p picture premultiplied by its opacity, and alpha its opacity, both laid out as _black's.
    background is the picture under it from background_from (the start of the last clip's fade out) to its end,
    where it's held after the last clip, and black otherwise."""

    first: int
    end: int
    fade_in: int
    fade_out: int
    image: np.ndarray
    alpha: np.ndarray
    background: np.ndarray
    background_from: int

    def over(self, picture: np.ndarray, index: int, black: np.ndarray) -> np.ndarray:
        """The picture of frame index with the card drawn over it."""
        weight = (index - self.first + 0.5) / self.fade_in if index - self.first < self.fade_in else 1.0
        picture = picture * (1 - self.alpha * weight) + self.image * weight
        if self.end - index <= self.fade_out:
            picture = black + (picture - black) * ((self.end - index - 0.5) / self.fade_out)
        return picture


def _card_layer(card: Card, last: Clip, width: int, height: int, fps: Fraction) -> _CardLayer:
    """The card for a picture of width by height at fps, after the last clip."""
    rgba = np.zeros((height, width, 4), dtype=np.uint8)
    try:
        graphic_width, graphic_height = graphic_size(card.path)
        scale = min(width * card.size / graphic_width, height * card.size / graphic_height)
        # Even sizes and places, so the chroma planes (half as wide and tall) line up with the luma plane.
        w = min(max(round(graphic_width * scale / 2) * 2, 2), width)
        h = min(max(round(graphic_height * scale / 2) * 2, 2), height)
        pixels = graphic_pixels(card.path, w, h)
    except ValueError as error:
        raise AssemblyError(str(error)) from error
    across, down = _ANCHORS[card.position]
    margin = round(CARD_MARGIN * height)
    x = _place_along(across, w, width, margin)
    y = _place_along(down, h, height, margin)
    rgba[y : y + h, x : x + w] = pixels
    alpha = rgba[..., 3].astype(np.float32) / 255
    yuv = _yuv444(rgba[..., :3]) * alpha
    image = _planar(yuv[0], _halved(yuv[1]), _halved(yuv[2]))
    small = _halved(alpha)
    background = _solid(width, height, card.background)
    picture_end = round(last.end * fps)
    last_fade = round(last.fade_out * fps)
    end = round(card.end * fps)
    return _CardLayer(
        first=round(card.start * fps),
        end=end,
        fade_in=round(card.fade_in * fps),
        fade_out=round(card.fade_out * fps),
        image=image,
        alpha=_planar(alpha, small, small),
        background=background,
        # Black, as without a card, unless the card is held after the last clip.
        background_from=picture_end - last_fade if end > picture_end else end,
    )


def _place_along(anchor: float, size: int, room: int, margin: int) -> int:
    """Where something size long starts along room: at its start, middle or end by anchor (0, 0.5 or 1), kept margin
    from the edge it's against, and within room; even, for the chroma planes."""
    start = anchor * (room - size) + margin * (1 - 2 * anchor)
    return int(min(max(start, 0), room - size)) // 2 * 2


def _yuv444(rgb: np.ndarray) -> np.ndarray:
    """An RGB picture's Y, U and V planes, full size, as floats; converted as clips are (see _clip_frames)."""
    frame = av.VideoFrame.from_ndarray(np.ascontiguousarray(rgb), format="rgb24")
    return frame.reformat(format="yuv444p").to_ndarray().astype(np.float32).reshape(3, *rgb.shape[:2])


def _halved(plane: np.ndarray) -> np.ndarray:
    """A plane at half its width and height, each value the mean of the four it covers."""
    h, w = plane.shape
    return plane.reshape(h // 2, 2, w // 2, 2).mean(axis=(1, 3))


def _planar(y: np.ndarray, u: np.ndarray, v: np.ndarray) -> np.ndarray:
    """yuv420p planes laid out as _black's."""
    return np.concatenate([y.ravel(), u.ravel(), v.ravel()]).reshape(y.shape[0] * 3 // 2, y.shape[1])


def _solid(width: int, height: int, rgb: tuple[int, int, int]) -> np.ndarray:
    """A picture of one colour, laid out as _black's."""
    y, u, v = _yuv444(np.array([[rgb] * 2] * 2, dtype=np.uint8))[:, 0, 0]
    return _planar(np.full((height, width), y), np.full((height // 2, width // 2), u),
                   np.full((height // 2, width // 2), v)).astype(np.float32)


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
        samples = _samples(sound.path, silent_without_audio=sound.silent_without_audio)
        samples = samples[:, round(sound.offset * SAMPLE_RATE) : samples.shape[1] - round(sound.trim_end * SAMPLE_RATE)]
        if sound.seconds is not None:
            samples = samples[:, : round(sound.seconds * SAMPLE_RATE)]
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


def _samples(path: Path, *, silent_without_audio: bool = False) -> np.ndarray:
    """The file's sound as stereo samples at SAMPLE_RATE, shape (2, samples), without what can't be decoded (see
    DecodedSound); with silent_without_audio, none for a file without sound, or with none that can be read."""
    with _open(path) as source:
        if silent_without_audio and not source.streams.audio:
            return np.zeros((2, 0), dtype=np.float32)
        sound = DecodedSound(source, _audio_stream(source, path))
        try:
            chunks = [frame.to_ndarray() for frame in resampled(sound, "fltp", SAMPLE_RATE)]
            readable = not sound.unreadable
        except InvalidAudioError as error:
            said = str(error.__cause__ or error)
            log_event(logger, logging.WARNING, "file can't be read", file=path.name, error=said)
            chunks, readable = [], False
    if sound.lost:
        log_event(logger, logging.WARNING, "sound left out", file=path.name, lost=sound.lost, packets=sound.packets,
                  error=sound.reason)
    if not readable and not silent_without_audio:
        raise AssemblyError(f"{path.name} has no sound that can be read")
    if not chunks:
        return np.zeros((2, 0), dtype=np.float32)
    return np.concatenate(chunks, axis=1).astype(np.float32, copy=False)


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
        return open_media(path)
    except FFmpegError as error:
        # The person is told the message as it is, and nothing else logs what FFmpeg said.
        log_event(logger, logging.WARNING, "file can't be read", file=path.name, error=str(error))
        raise AssemblyError(f"{path.name} can't be read") from error


def _video_stream(source: InputContainer, path: Path) -> VideoStream:
    if not source.streams.video:
        raise AssemblyError(f"{path.name} has no video")
    return source.streams.video[0]


def _audio_stream(source: InputContainer, path: Path) -> AudioStream:
    if not source.streams.audio:
        raise AssemblyError(f"{path.name} has no audio")
    return source.streams.audio[0]
