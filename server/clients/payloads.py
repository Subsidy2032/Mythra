"""Inputs and outputs passed to and from clients.

    TEXT     TextInput    -> str
    IMAGE    ImageInput   -> bytes
    VIDEO    VideoInput   -> bytes          (with a soundtrack when it's given a VideoSound)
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
    # Images the model reads with the prompt (PNG, JPEG or WebP), for a model whose max_reference_images takes them,
    # such as a location's reference images for its set: the prompt says what each is, numbered from 1 in order.
    images: tuple[bytes, ...] = ()


@dataclass(frozen=True)
class ImageInput:
    prompt: str
    reference_images: tuple[bytes, ...] = ()
    aspect_ratio: str | None = None


@dataclass(frozen=True)
class SpokenLine:
    """A line a video model speaks: who says it (as the prompt names them), the words, when (seconds into the clip),
    whether the speaker is seen saying it, and the voice they say it in (one of the model's platform's voices, for
    models with max_voices; None for the model's pick)."""

    speaker: str
    text: str
    start_seconds: float = 0
    on_screen: bool = True
    voice: str | None = None
    # How they say it, in a few words; empty for as the model sees fit.
    delivery: str = ""


@dataclass(frozen=True)
class TimedSound:
    """A sound effect in a clip: what it is, when it starts (seconds into the clip) and about how long it lasts."""

    description: str
    start_seconds: float
    duration_seconds: float


@dataclass(frozen=True)
class VideoSound:
    """What a clip's soundtrack has, for models with supports_sound; it has nothing else (see
    server/clients/video_sound.py), so an empty one is silence."""

    lines: tuple[SpokenLine, ...] = ()
    effects: tuple[TimedSound, ...] = ()
    ambience: str = ""
    music: str = ""


@dataclass(frozen=True)
class VideoInput:
    prompt: str
    duration_seconds: int
    first_frame: bytes | None = None
    reference_images: tuple[bytes, ...] = ()
    aspect_ratio: str | None = None
    # The clip's soundtrack; None for a silent clip, whose model is asked for silence and whose sound is dropped
    # (the workflow makes every sound on its own).
    sound: VideoSound | None = None
    # The image the clip ends on (a shot's end frame); only with a first frame, for a model with supports_last_frame.
    last_frame: bytes | None = None
    # A clip to change as the prompt says (a take changed by describing the change), for a model with
    # max_change_seconds: the model makes it again with the change, keeping its length and shape, and the reference
    # images are what the change shows.
    video: bytes | None = None


@dataclass(frozen=True)
class SpeechInput:
    text: str
    voice: str
    # How it's said, in a few words ("whispering, out of breath"), for a model with supports_delivery: it directs the
    # voice and isn't said.
    delivery: str = ""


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
    # The speaker's face in each frame of the video, as a box in pixels (left, top, right, bottom), or None in a frame
    # where they aren't seen; as many as the video has frames. None when the speaker wasn't found that way.
    speaker_boxes: tuple[tuple[int, int, int, int] | None, ...] | None = None
    # Where the speaker's face is in the video's first frame, as fractions (x, y) of its width and height from the top
    # left: a mark on a face the step couldn't find. None leaves the face to speaker_boxes, or else to the model.
    speaker: tuple[float, float] | None = None
