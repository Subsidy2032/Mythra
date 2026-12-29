"""Reading audio files that users upload (what format they are and how long they last), decoding sound, and starting
audio later."""

import io
import math
import wave
from collections.abc import Iterable, Iterator

import av
import mutagen
from av.audio.frame import AudioFrame
from av.audio.stream import AudioStream
from av.container import InputContainer
from av.error import FFmpegError
from mutagen.flac import FLAC
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis
from mutagen.wave import WAVE

from server.clients.media_files import open_media

# The formats accepted, by mutagen's class for them, with the extension their files are saved with.
EXTENSIONS: dict[type, str] = {
    MP3: ".mp3",
    WAVE: ".wav",
    MP4: ".m4a",
    OggVorbis: ".ogg",
    OggOpus: ".opus",
    FLAC: ".flac",
}

# The media type of each of those formats, by its extension.
MEDIA_TYPES: dict[str, str] = {
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".ogg": "audio/ogg",
    ".opus": "audio/ogg",
    ".flac": "audio/flac",
}

# What with_silence_before writes: 16-bit stereo.
_WAV_RATE = 48_000
_WAV_CHANNELS = 2
_WAV_SAMPLE_BYTES = 2

# A file's sound is damaged when more packets than this can't be decoded, and more than this share of them. Many files
# that play well have one or two that can't: what's behind an MP3's end, a last frame cut short. In a very short effect
# those few are a large share, which is why the share alone doesn't decide.
_LOST_PACKETS = 3
_LOST_SHARE = 0.1

# More pieces than an hour of any format's sound comes in (Opus's shortest, 2.5 ms, make 1.44 million), and more than a
# file's own size that they add up to. A small file can name the same bytes as millions of pieces, and one that can't be
# decoded doesn't add to the length, so without these reading it could take as long as whoever made it likes.
_MOST_PACKETS = 1_500_000
_MOST_TIMES_ITS_SIZE = 4

_UNREADABLE = "The file can't be read as audio"


class InvalidAudioError(ValueError):
    """The file isn't audio in a format that's accepted, or its length can't be read."""


def read_audio(data: bytes) -> tuple[str, float]:
    """The file's extension and its length in seconds, as its header gives it, which a file can have wrong. What a
    user uploads goes through read_sound (uploads.py), which decodes it."""
    audio = _tagged(data)
    seconds = getattr(audio.info, "length", 0) or 0
    if seconds <= 0:
        raise InvalidAudioError("The audio's length can't be read, or it's empty")
    return EXTENSIONS[type(audio)], round(seconds, 3)


def audio_extension(data: bytes) -> str:
    """The file's extension, whatever length its header gives: one written as a stream may give none."""
    return EXTENSIONS[type(_tagged(data))]


def _tagged(data: bytes) -> mutagen.FileType:
    """The file as mutagen reads it: its format, tags and header."""
    try:
        audio = mutagen.File(io.BytesIO(data), options=list(EXTENSIONS))
    except Exception as error:
        # Not only a MutagenError: a damaged file can also get an IndexError out of it.
        raise InvalidAudioError(_UNREADABLE) from error
    if audio is None:
        raise InvalidAudioError("The file isn't MP3, WAV, M4A, Ogg or FLAC audio")
    return audio


class DecodedSound:
    """The frames of a file's sound, to go over once: each is decoded when it's reached, and not kept. What can't be
    decoded is left out, as players do, so what follows it comes sooner.

    seconds is how long the frames so far last, packets how many pieces the file held them in, lost how many of those
    couldn't be decoded, and reason what FFmpeg said of the first, for the log. Raises InvalidAudioError for a file in
    more pieces than any sound comes in (_MOST_PACKETS), or that name the same bytes over and over."""

    def __init__(self, source: InputContainer, stream: AudioStream):
        self._packets = source.demux(stream)
        # What's left of what may be read; no limit on the bytes when the file's size isn't known.
        self._pieces_left = _MOST_PACKETS
        size = source.size or 0
        self._bytes_left = _MOST_TIMES_ITS_SIZE * size if size > 0 else math.inf
        self.seconds = 0.0
        self.packets = 0
        self.lost = 0
        self.reason: str | None = None

    def __iter__(self) -> Iterator[AudioFrame]:
        while True:
            try:
                packet = next(self._packets, None)
            except FFmpegError as error:
                # The rest of the file can't be read.
                self.packets += 1
                self._lose(1, error)
                return
            if packet is None:
                return
            # The last one is empty: it gets what the decoder still holds.
            held = packet.size > 0
            self.packets += held
            # Empty ones too, which a file can also have millions of.
            self._pieces_left -= 1
            self._bytes_left -= packet.size
            if self._pieces_left < 0 or self._bytes_left < 0:
                raise InvalidAudioError("The file's sound is in too many pieces to read")
            try:
                frames = packet.decode()
            except (FFmpegError, ValueError) as error:
                # Every packet's, when there's no decoder for the sound or it can't be opened: PyAV says that with an
                # FFmpegError for the first and a ValueError after it.
                self._lose(held, error)
                continue
            for frame in frames:
                self.seconds += frame.samples / frame.sample_rate
                yield frame

    def _lose(self, packets: int, error: Exception) -> None:
        self.lost += packets
        self.reason = self.reason or str(error)

    @property
    def unreadable(self) -> bool:
        """Whether nothing could be decoded, though the file has something: an empty one is only silent."""
        return self.lost > 0 and not self.seconds

    @property
    def damaged(self) -> bool:
        """Whether much of the sound couldn't be decoded."""
        return self.lost > max(_LOST_PACKETS, _LOST_SHARE * self.packets)


def resampled(frames: Iterable[AudioFrame], sample_format: str, rate: int) -> Iterator[AudioFrame]:
    """The frames in stereo, in the sample format and at the rate. They can change partway, as in an MP3 joined from
    two. Raises InvalidAudioError for sound that can't be made stereo."""
    resampler = shape = None
    try:
        for frame in frames:
            its_shape = (frame.format.name, frame.layout.name, frame.sample_rate)
            if resampler is None or its_shape != shape:
                if resampler is not None:
                    yield from resampler.resample(None)
                resampler, shape = av.AudioResampler(format=sample_format, layout="stereo", rate=rate), its_shape
            yield from resampler.resample(frame)
        if resampler is not None:
            yield from resampler.resample(None)
    except FFmpegError as error:
        raise InvalidAudioError(_UNREADABLE) from error


def with_silence_before(data: bytes, seconds: float) -> bytes:
    """The audio as a WAV file that starts with seconds of silence. WAV whatever it came as, since the encoders of
    compressed formats add a delay of their own, which would move the audio from where it's meant to start."""
    samples = bytearray(round(seconds * _WAV_RATE) * _WAV_CHANNELS * _WAV_SAMPLE_BYTES)
    try:
        with open_media(data) as source:
            if not source.streams.audio:
                raise InvalidAudioError(_UNREADABLE)
            sound = DecodedSound(source, source.streams.audio[0])
            for frame in resampled(sound, "s16", _WAV_RATE):
                samples += frame.to_ndarray().tobytes()
    except FFmpegError as error:
        raise InvalidAudioError(_UNREADABLE) from error
    if not sound.seconds:
        raise InvalidAudioError(_UNREADABLE)
    output = io.BytesIO()
    with wave.open(output, "wb") as target:
        target.setnchannels(_WAV_CHANNELS)
        target.setsampwidth(_WAV_SAMPLE_BYTES)
        target.setframerate(_WAV_RATE)
        target.writeframes(samples)
    return output.getvalue()
