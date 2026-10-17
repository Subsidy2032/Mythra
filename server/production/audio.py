"""Reading audio files that users upload: what format they are and how long they last."""

import io

import mutagen
from mutagen.flac import FLAC
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis
from mutagen.wave import WAVE

# The formats accepted, by mutagen's class for them, with the extension their files are saved with.
EXTENSIONS: dict[type, str] = {
    MP3: ".mp3",
    WAVE: ".wav",
    MP4: ".m4a",
    OggVorbis: ".ogg",
    OggOpus: ".opus",
    FLAC: ".flac",
}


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
