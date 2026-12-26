"""Reading audio files that users upload (what format they are and how long they last), and starting audio later."""

import io
import wave

import av
import mutagen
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


class InvalidAudioError(ValueError):
    """The file isn't audio in a format that's accepted, or its length can't be read."""


def read_audio(data: bytes) -> tuple[str, float]:
    """The file's extension and its length in seconds."""
    try:
        audio = mutagen.File(io.BytesIO(data), options=list(EXTENSIONS))
    except mutagen.MutagenError as error:
        raise InvalidAudioError(f"The file can't be read as audio: {error}") from error
    if audio is None:
        raise InvalidAudioError("The file isn't MP3, WAV, M4A, Ogg or FLAC audio")
    seconds = getattr(audio.info, "length", 0) or 0
    if seconds <= 0:
        raise InvalidAudioError("The audio's length can't be read, or it's empty")
    return EXTENSIONS[type(audio)], round(seconds, 3)


def with_silence_before(data: bytes, seconds: float) -> bytes:
    """The audio as a WAV file that starts with seconds of silence. WAV whatever it came as, since the encoders of
    compressed formats add a delay of their own, which would move the audio from where it's meant to start."""
    resampler = av.AudioResampler(format="s16", layout="stereo", rate=_WAV_RATE)
    samples = bytearray(round(seconds * _WAV_RATE) * _WAV_CHANNELS * _WAV_SAMPLE_BYTES)
    try:
        with open_media(data) as source:
            for frame in source.decode(audio=0):
                samples += b"".join(chunk.to_ndarray().tobytes() for chunk in resampler.resample(frame))
    except FFmpegError as error:
        raise InvalidAudioError(f"The file can't be read as audio: {error}") from error
    samples += b"".join(chunk.to_ndarray().tobytes() for chunk in resampler.resample(None))
    output = io.BytesIO()
    with wave.open(output, "wb") as target:
        target.setnchannels(_WAV_CHANNELS)
        target.setsampwidth(_WAV_SAMPLE_BYTES)
        target.setframerate(_WAV_RATE)
        target.writeframes(samples)
    return output.getvalue()
