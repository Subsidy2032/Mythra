"""Inputs and outputs passed to and from clients.

    TEXT     TextInput    -> str
    IMAGE    ImageInput   -> bytes
    VIDEO    VideoInput   -> bytes
    SPEECH   SpeechInput  -> AudioOutput   (speech clients also list their voices: Voice)
    MUSIC    MusicInput   -> bytes
    LIPSYNC  LipSyncInput -> bytes
    SOUND    SoundInput   -> bytes
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class TextInput:
    prompt: str
    # Whether a model that can reason first should: slower, but better at following long rules, such as a script's.
    # A short suggestion doesn't need it.
    reasoning: bool = False


@dataclass(frozen=True)
class ImageInput:
    prompt: str
    reference_images: tuple[bytes, ...] = ()
    aspect_ratio: str | None = None


@dataclass(frozen=True)
class VideoInput:
    prompt: str
    duration_seconds: int
    first_frame: bytes | None = None
    reference_images: tuple[bytes, ...] = ()
    aspect_ratio: str | None = None


@dataclass(frozen=True)
class SpeechInput:
    text: str
    voice: str


@dataclass(frozen=True)
class Voice:
    """A voice a speech model can speak in; id is what SpeechInput.voice takes."""

    id: str
    name: str
    description: str = ""
    # A short recording of the voice, when the provider has one.
    sample_url: str | None = None


@dataclass(frozen=True)
class AudioOutput:
    data: bytes
    duration_seconds: float


@dataclass(frozen=True)
class MusicInput:
    prompt: str
    duration_seconds: float
    # A track (an audio file) to make a variation on, for models whose catalog entry has supports_audio_reference.
    reference_audio: bytes | None = None


@dataclass(frozen=True)
class SoundInput:
    prompt: str
    duration_seconds: float
    # Ask for a clip that repeats seamlessly, for ambience under scenes longer than the clip.
    loop: bool = False


@dataclass(frozen=True)
class LipSyncInput:
    video: bytes
    audio: bytes
    # Where the speaker's face is in the video's first frame, as fractions (x, y) of its width and height from the top
    # left; None leaves the face to the model.
    speaker: tuple[float, float] | None = None
