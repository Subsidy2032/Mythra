"""Inputs and outputs passed to and from clients whose data is more than a single string.

Text clients take and return a str; the other model types use these:

    IMAGE    ImageInput   -> bytes
    VIDEO    VideoInput   -> bytes
    SPEECH   SpeechInput  -> AudioOutput
    MUSIC    MusicInput   -> bytes
    LIPSYNC  LipSyncInput -> bytes
    SOUND    SoundInput   -> bytes
"""

from dataclasses import dataclass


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
class AudioOutput:
    data: bytes
    duration_seconds: float


@dataclass(frozen=True)
class MusicInput:
    prompt: str
    duration_seconds: float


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
