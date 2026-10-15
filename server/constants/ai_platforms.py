"""AI platforms and the models each one offers.

Each platform is a class whose attributes are its models. A model holds the
ID passed to the platform's API and the type of content it produces.
Model IDs change often: verify against the provider's models page (or its
"list models" endpoint) before relying on one.
Last reviewed: 2026-10-08.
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
    """A model and what it can do.

    Capability fields default to "not supported"; only set them once verified
    against the provider's documentation.
    """

    id: str
    type: ModelType
    max_reference_images: int = 0
    supports_first_frame: bool = False
    clip_seconds: tuple[int, ...] = ()

    def __str__(self) -> str:
        return self.id


class PlatformNotFoundError(LookupError):
    """No platform, or more than one, has the requested name."""


class ModelNotFoundError(LookupError):
    """A platform has no model with the requested ID."""


class AIPlatform:
    """Base class for an AI platform. Subclasses list their models as attributes."""

    NAME: str = ""

    @classmethod
    def models(cls, model_type: ModelType | None = None) -> dict[str, Model]:
        """Return the platform's models keyed by attribute name, optionally filtered by type."""
        return {
            attr: value
            for attr, value in vars(cls).items()
            if isinstance(value, Model) and (model_type is None or value.type == model_type)
        }

    @classmethod
    def model_by_id(cls, model_id: str) -> Model:
        """Return the platform's model with the given ID."""
        for model in cls.models().values():
            if model.id == model_id:
                return model
        raise ModelNotFoundError(f"{cls.NAME} has no model {model_id!r}")

    @staticmethod
    def by_name(name: str) -> type["AIPlatform"]:
        """Return the platform whose NAME is the given name."""
        matches = [platform for platform in AIPlatform.__subclasses__() if platform.NAME == name]
        if not matches:
            raise PlatformNotFoundError(f"No platform named {name!r}")
        if len(matches) > 1:
            raise PlatformNotFoundError(f"More than one platform is named {name!r}")
        return matches[0]


class Anthropic(AIPlatform):
    NAME = "anthropic"

    CLAUDE_FABLE_5_1 = Model("claude-fable-5-1", ModelType.TEXT)
    CLAUDE_OPUS_5_5 = Model("claude-opus-5-5", ModelType.TEXT)
    CLAUDE_SONNET_5_5 = Model("claude-sonnet-5-5", ModelType.TEXT)
    CLAUDE_HAIKU_5_5 = Model("claude-haiku-5-5", ModelType.TEXT)


class OpenAI(AIPlatform):
    NAME = "openai"

    GPT_5_6 = Model("gpt-5.6", ModelType.TEXT)
    GPT_5_5 = Model("gpt-5.5", ModelType.TEXT)
    GPT_IMAGE_2 = Model("gpt-image-2", ModelType.IMAGE)


class Google(AIPlatform):
    NAME = "google"

    GEMINI_3_1_PRO = Model("gemini-3.1-pro-preview", ModelType.TEXT)
    GEMINI_3_6_FLASH = Model("gemini-3.6-flash", ModelType.TEXT)
    GEMINI_3_5_FLASH_LITE = Model("gemini-3.5-flash-lite", ModelType.TEXT)
    VEO_3_1 = Model("veo-3.1-generate-preview", ModelType.VIDEO)
    VEO_3_1_FAST = Model("veo-3.1-fast-generate-preview", ModelType.VIDEO)
    VEO_3_1_LITE = Model("veo-3.1-lite-generate-preview", ModelType.VIDEO)


class ElevenLabs(AIPlatform):
    NAME = "elevenlabs"

    ELEVEN_V4 = Model("eleven_v4", ModelType.SPEECH)
    ELEVEN_V4_TURBO = Model("eleven_v4_turbo", ModelType.SPEECH)
    ELEVEN_V3 = Model("eleven_v3", ModelType.SPEECH)
    ELEVEN_MULTILINGUAL_V2 = Model("eleven_multilingual_v2", ModelType.SPEECH)


class Mock(AIPlatform):
    """Fake platform for development and testing, with one model per type and no API calls."""

    NAME = "mock"

    MOCK_TEXT = Model("mock-text", ModelType.TEXT)
    MOCK_IMAGE = Model("mock-image", ModelType.IMAGE)
    MOCK_VIDEO = Model(
        "mock-video",
        ModelType.VIDEO,
        max_reference_images=3,
        supports_first_frame=True,
        clip_seconds=(4, 6, 8),
    )
    MOCK_SPEECH = Model("mock-speech", ModelType.SPEECH)
    MOCK_MUSIC = Model("mock-music", ModelType.MUSIC)
    MOCK_LIPSYNC = Model("mock-lipsync", ModelType.LIPSYNC)
