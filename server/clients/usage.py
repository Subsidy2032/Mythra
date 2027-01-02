"""What a model call uses, in the units its provider charges by, and what an account's plan allows. Prices are kept
apart, in server/model_prices.toml (server/costs/prices.py): a client only measures.

    Usage: meters by name, such as {"input_tokens": 5200, "output_tokens": 9100}
    Size:  how much a call asks for (its prompt's length, how long what it makes is, the images sent with it), from
           which a client tells what a call will use before it's made (BaseClient.expected_usage)

A client's METERS are the units its provider charges by. By default they're its model type's (DEFAULT_METERS); a client
whose provider charges otherwise lists its own, and sets BaseClient.usage from what the provider reports (tokens,
credits) during generate().
"""

import math
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime

from server.clients.payloads import (
    ImageInput,
    LipSyncInput,
    MusicInput,
    SoundInput,
    SpeechInput,
    TextInput,
    VideoInput,
)
from server.clients.video_files import video_length
from server.constants.ai_platforms import ModelType

# Meters by name: how much of each unit a call used, or will use.
type Usage = dict[str, float]

# A rough count of characters per token, for text whose tokens haven't been counted.
CHARS_PER_TOKEN = 4

DEFAULT_METERS: dict[ModelType, tuple[str, ...]] = {
    ModelType.TEXT: ("input_tokens", "output_tokens"),
    ModelType.IMAGE: ("images",),
    ModelType.VIDEO: ("seconds",),
    ModelType.SPEECH: ("characters",),
    ModelType.MUSIC: ("seconds",),
    ModelType.SOUND: ("seconds",),
    ModelType.LIPSYNC: ("seconds",),
}


@dataclass(frozen=True)
class Size:
    """How much a call asks of a model, which is what most providers charge by."""

    # The prompt, or the line to speak.
    chars: int = 0
    # How long the video, audio or lip-synced video it makes is.
    seconds: float = 0
    # Images sent with the prompt: reference images and a first frame.
    images: int = 0
    # How many calls a run makes of this size: one, but for a staged shot's keyframe, drawn in layers, one a person.
    calls: int = 1


def size_of(input_data: object) -> Size:
    """How much a payload (server/clients/payloads.py) asks for."""
    match input_data:
        case TextInput(prompt=prompt):
            return Size(chars=len(prompt))
        case ImageInput(prompt=prompt, reference_images=references):
            return Size(chars=len(prompt), images=len(references))
        case VideoInput(
            prompt=prompt, duration_seconds=seconds, first_frame=first, last_frame=last, reference_images=references
        ):
            images = len(references) + (first is not None) + (last is not None)
            return Size(chars=len(prompt), seconds=seconds, images=images)
        case SpeechInput(text=text, delivery=delivery):
            return Size(chars=len(text) + len(delivery))
        case MusicInput(prompt=prompt, duration_seconds=seconds) | SoundInput(prompt=prompt, duration_seconds=seconds):
            return Size(chars=len(prompt), seconds=seconds)
        case LipSyncInput(video=video):
            # The lip-synced video is as long as the one it's made from.
            length = video_length(video)
            return Size(seconds=0 if length is None else length[0])
        case str():
            return Size(chars=len(input_data))
    return Size()


def default_usage(model_type: ModelType, size: Size) -> Usage:
    """What a call of a size uses in its model type's units (DEFAULT_METERS). A text model's reply isn't known before
    it's made, so only its input is."""
    match model_type:
        case ModelType.TEXT:
            return {"input_tokens": tokens(size.chars)}
        case ModelType.IMAGE:
            return {"images": 1}
        case ModelType.SPEECH:
            return {"characters": size.chars}
    return {"seconds": size.seconds}


def tokens(chars: int) -> int:
    """About how many tokens text of this many characters is."""
    return math.ceil(chars / CHARS_PER_TOKEN)


@dataclass(frozen=True)
class Subscription:
    """An account's plan, by the name its provider reports, and how many units (credits, characters) it allows in a
    period; and where the provider says, how many of them are used, when the allowance starts again, and when the plan
    ends."""

    name: str
    allowance: float
    used: float | None = None
    renews_at: datetime | None = None
    ends_at: datetime | None = None

    @property
    def left(self) -> float | None:
        """How many units are left, where the provider says how many are used."""
        return None if self.used is None else max(self.allowance - self.used, 0)


class SubscriptionInfo(ABC):
    """Implemented by clients whose provider says which plan the account is on, for platforms billed by a plan's
    allowance (see server/model_prices.toml)."""

    @abstractmethod
    def subscription(self) -> Subscription:
        """The account's plan and its allowance, raising if the provider can't be asked."""
