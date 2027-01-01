"""Model types and the Model record.

Which platforms and models exist lives in the database (the `platforms` and `models` tables), loaded
as a Catalog (server/catalog.py). Catalog changes ship as Alembic data migrations; see
docs/model-catalog.md.
"""

from collections.abc import Mapping
from dataclasses import dataclass, fields
from enum import Enum
from typing import Any


class ModelType(Enum):
    TEXT = "text"
    IMAGE = "image"
    VIDEO = "video"
    SPEECH = "speech"
    MUSIC = "music"
    LIPSYNC = "lipsync"
    SOUND = "sound"


@dataclass(frozen=True)
class Platform:
    name: str
    # Voice used for speakers who have no voice set on this platform; None means one must be set.
    default_voice: str | None = None


@dataclass(frozen=True)
class Model:
    """A model on a platform and what it can do.

    Capability fields default to "not supported"; only set them once verified against the provider's
    documentation, and say where in notes. Every field but who the model is (platform, id, type), what the database
    decides (retired, is_default) and its notes is a capability: the catalog keeps them as one JSON object
    (capabilities()), so a new one is a field here and nothing in the database.
    """

    platform: str
    id: str
    type: ModelType
    max_reference_images: int = 0
    supports_first_frame: bool = False
    # Whether a video model takes reference images in the same request as a first frame; without it, a clip from a
    # first frame is sent no reference images.
    supports_references_with_first_frame: bool = False
    # Whether a video model can end on a given image (a shot's end frame), after starting from a first frame.
    supports_last_frame: bool = False
    clip_seconds: tuple[int, ...] = ()
    # Longest video a video model can change as described (given the clip and the words, it makes it again with the
    # change), in seconds; 0 when it can't change one.
    max_change_seconds: int = 0
    # Aspect ratios an image or video model can produce, such as "16:9".
    aspect_ratios: tuple[str, ...] = ()
    # Longest clip a sound or music model can make, in seconds; 0 means not set.
    max_seconds: int = 0
    # Whether a speech model can make a new voice from a recording of a speaker.
    supports_voice_cloning: bool = False
    # Whether a speech model can be told how a line is said (SpeechInput.delivery) without saying it aloud.
    supports_delivery: bool = False
    # Whether the model takes a seed, which makes a result repeatable with the same request.
    supports_seed: bool = False
    # Whether a music model can take a track to make a variation on, besides its prompt.
    supports_audio_reference: bool = False
    # Whether a video model can make its clip's soundtrack from a description (lines, sound effects, ambience,
    # music), for workflows that make sound with the picture.
    supports_sound: bool = False
    # How many speakers' voices a video model that speaks lines takes, each a voice of its platform (as a speech
    # model's voices are), so a character sounds the same in every clip; 0 when it takes none.
    max_voices: int = 0
    # The smallest face a lip sync model can follow, in pixels of width and of height; 0 when it doesn't say. Frames
    # where the speaker's face is smaller are left as they are.
    min_face_pixels: int = 0
    retired: bool = False
    # The model new projects use for steps of its type; one per type.
    is_default: bool = False
    notes: str = ""

    def __str__(self) -> str:
        return f"{self.platform}/{self.id}"

    def capabilities(self) -> dict[str, Any]:
        """What the model can do, by field, as the catalog stores it: JSON, with tuples as lists."""
        values = {name: getattr(self, name) for name in capability_names()}
        return {name: list(value) if isinstance(value, tuple) else value for name, value in values.items()}

    @classmethod
    def from_catalog(
        cls,
        platform: str,
        model_id: str,
        model_type: ModelType,
        capabilities: Mapping[str, Any],
        *,
        retired: bool = False,
        is_default: bool = False,
        notes: str = "",
    ) -> "Model":
        """A model as the catalog stores it. A capability the catalog has that Model no longer does is ignored, and
        one it doesn't have yet (until the next sync) is "not supported"."""
        known = capability_names()
        values: dict[str, Any] = {
            name: tuple(value) if isinstance(value, list) else value
            for name, value in capabilities.items()
            if name in known
        }
        return cls(platform, model_id, model_type, retired=retired, is_default=is_default, notes=notes, **values)


# The fields of Model that aren't capabilities: who the model is, what the database decides, and its notes.
_NOT_CAPABILITIES = frozenset({"platform", "id", "type", "retired", "is_default", "notes"})


def capability_names() -> tuple[str, ...]:
    """The fields of Model that say what a model can do, in their order."""
    return tuple(field.name for field in fields(Model) if field.name not in _NOT_CAPABILITIES)
