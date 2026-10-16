"""Model types and the Model record.

Which platforms and models exist lives in the database (the `platforms` and `models` tables), loaded
as a Catalog (server/catalog.py). Catalog changes ship as Alembic data migrations; see
docs/model-catalog.md.
"""

from dataclasses import dataclass
from enum import Enum


class ModelType(Enum):
    TEXT = "text"
    IMAGE = "image"
    VIDEO = "video"
    SPEECH = "speech"
    MUSIC = "music"
    LIPSYNC = "lipsync"


@dataclass(frozen=True)
class Model:
    """A model on a platform and what it can do.

    Capability fields default to "not supported"; only set them once verified against the provider's
    documentation, and say where in notes.
    """

    platform: str
    id: str
    type: ModelType
    max_reference_images: int = 0
    supports_first_frame: bool = False
    clip_seconds: tuple[int, ...] = ()
    retired: bool = False
    notes: str = ""

    def __str__(self) -> str:
        return f"{self.platform}/{self.id}"
