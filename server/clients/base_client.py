"""Abstract base class for clients that send input to a model and return its output.

Subclasses declare their input and output types, plus the platform and model
type they handle, and register themselves automatically:

    class VeoClient(BaseClient[str, bytes], platform="google", model_type=ModelType.VIDEO):
        def generate(self, input_data: str) -> bytes: ...

A subclass that declares only a platform is a shared base for that platform's
logic and isn't registered. Its subclasses inherit the platform and declare
only a model type:

    class GoogleClient(BaseClient[InputT, OutputT], platform="google"): ...
    class VeoClient(GoogleClient[str, bytes], model_type=ModelType.VIDEO): ...

A client package needs nothing outside its own files. Next to platform=, a class
can name the environment variable holding the platform's API key (api_key_env)
and the voice for speakers without one (default_voice). Each registered client
lists the models it runs in MODELS, with their capabilities; the catalog in the
database is synced from them (server/catalog_sync.py):

    class GoogleClient(BaseClient[InputT, OutputT], platform="google", api_key_env="GEMINI_API_KEY"): ...
    class VeoClient(GoogleClient[str, bytes], model_type=ModelType.VIDEO):
        MODELS = (Model("google", "veo-4", ModelType.VIDEO, clip_seconds=(4, 6, 8), notes="Verified ..."),)

What a call uses, in the units its provider charges by, is its usage (server/clients/usage.py): by default worked out
from the request in its model type's units (seconds of video, characters spoken). A client whose provider charges by
something else lists its METERS, and a client whose provider reports what a call used sets self.usage in generate(),
before returning or raising.
"""

from abc import ABC, abstractmethod
from typing import Any, ClassVar, Generic, TypeVar

from server.clients.errors import ProviderError
from server.clients.usage import DEFAULT_METERS, Size, Usage, default_usage
from server.config import env_secret
from server.constants.ai_platforms import Model, ModelType, Platform

InputT = TypeVar("InputT")
OutputT = TypeVar("OutputT")


class ClientRegistrationError(TypeError):
    """A client class declares an invalid platform and model type."""


class PlatformMismatchError(ClientRegistrationError):
    """A client declares a different platform from the one it inherits."""


class MissingPlatformError(ClientRegistrationError):
    """A client declares a model type without declaring or inheriting a platform."""


class DuplicateClientError(ClientRegistrationError):
    """A client registers a platform and model type that another client already registered."""


class PlatformDetailsError(ClientRegistrationError):
    """A client sets a platform's details without declaring the platform, or differently from another client."""


class DeclaredModelError(ClientRegistrationError):
    """A client lists a model of another platform or type, sets what the database decides, or repeats a model."""


class MissingApiKeyError(ProviderError):
    """The platform's API key isn't set, or its clients don't say which variable holds it."""

    def __init__(self, platform: str, detail: str) -> None:
        super().__init__("setup", detail, provider=platform)


class ClientNotFoundError(LookupError):
    """No client is registered for the requested platform and model type."""


class ModelMismatchError(ValueError):
    """A client was given a model from another platform or of another type."""


class BaseClient(ABC, Generic[InputT, OutputT]):
    # Keyed by platform name (as in the model catalog) and model type.
    _registry: ClassVar[dict[tuple[str, ModelType], type["BaseClient"]]] = {}
    # The details clients declare for their platform, by platform name.
    _platforms: ClassVar[dict[str, Platform]] = {}
    _api_key_envs: ClassVar[dict[str, str]] = {}

    platform: ClassVar[str]
    model_type: ClassVar[ModelType]
    # The models a registered client runs, with their capabilities. Whether one is retired or the default is up to
    # the database, so neither is set here.
    MODELS: ClassVar[tuple[Model, ...]] = ()
    # The units the provider charges by, which the model's prices are given in; None for the model type's.
    METERS: ClassVar[tuple[str, ...] | None] = None

    def __init_subclass__(
        cls,
        platform: str | None = None,
        model_type: ModelType | None = None,
        api_key_env: str | None = None,
        default_voice: str | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init_subclass__(**kwargs)
        inherited_platform = getattr(cls, "platform", None)
        if platform is not None:
            if inherited_platform is not None and inherited_platform != platform:
                raise PlatformMismatchError(
                    f"{cls.__name__} declares platform {platform} but inherits {inherited_platform}"
                )
            cls.platform = platform
        if api_key_env is not None or default_voice is not None:
            if platform is None:
                raise PlatformDetailsError(f"{cls.__name__} sets platform details without declaring its platform")
            _declare_platform_details(cls.__name__, platform, api_key_env, default_voice)

        # Without a model type the subclass is a shared base and isn't registered.
        if model_type is None:
            return
        if getattr(cls, "platform", None) is None:
            raise MissingPlatformError(f"{cls.__name__} must declare a platform or inherit one")

        key = (cls.platform, model_type)
        if key in BaseClient._registry:
            existing = BaseClient._registry[key].__name__
            raise DuplicateClientError(
                f"{cls.__name__} conflicts with {existing}: both register {cls.platform}/{model_type.value}"
            )
        _check_models(cls, model_type)

        cls.model_type = model_type
        BaseClient._registry[key] = cls

    @classmethod
    def declared_models(cls) -> list[Model]:
        """Every model the registered clients list, sorted by platform and ID."""
        models = [model for client in BaseClient._registry.values() for model in client.MODELS]
        return sorted(models, key=lambda model: (model.platform, model.id))

    @classmethod
    def declared_platforms(cls) -> list[Platform]:
        """The platforms of the declared models, with the details their clients give."""
        names = sorted({model.platform for model in cls.declared_models()})
        return [BaseClient._platforms.get(name, Platform(name)) for name in names]

    def __init__(self, model: Model) -> None:
        if model.platform != self.platform or model.type is not self.model_type:
            raise ModelMismatchError(f"{model} is not a {self.platform} {self.model_type.value} model")
        self.model = model
        # What the last call used, when the provider reported it (set by generate()).
        self.usage: Usage | None = None

    @classmethod
    def meters(cls) -> tuple[str, ...]:
        """The units the provider charges by."""
        return cls.METERS if cls.METERS is not None else DEFAULT_METERS[cls.model_type]

    def expected_usage(self, size: Size) -> Usage:
        """What a call asking for size uses, before it's made, in the provider's units. Units it can't know (a text
        model's reply) are left out."""
        return default_usage(self.model.type, size)

    def api_key(self) -> str:
        """The platform's API key, from the environment variable its clients name (api_key_env)."""
        name = BaseClient._api_key_envs.get(self.platform)
        if name is None:
            raise MissingApiKeyError(
                self.platform, f"No {self.platform} client names the variable holding its API key (api_key_env)"
            )
        key = env_secret(name)
        if key is None:
            raise MissingApiKeyError(self.platform, f"Set {name} in .env to use {self.platform} models")
        return key

    @classmethod
    def get_client_class(cls, platform: str, model_type: ModelType) -> type["BaseClient"]:
        """Return the registered client class for a platform name and model type."""
        try:
            return BaseClient._registry[(platform, model_type)]
        except KeyError:
            raise ClientNotFoundError(f"No client registered for {platform}/{model_type.value}") from None

    @classmethod
    def has_client(cls, platform: str, model_type: ModelType) -> bool:
        return (platform, model_type) in BaseClient._registry

    @abstractmethod
    def generate(self, input_data: InputT, seed: int | None = None) -> OutputT:
        """Send input to the model and return its output.

        Only clients of models whose catalog entry has supports_seed are given a seed; with the same seed and input,
        the model should make the same output.
        """


def _declare_platform_details(client: str, platform: str, api_key_env: str | None, default_voice: str | None) -> None:
    """Record a platform's details; another client may repeat them, but not change them."""
    declared_key = BaseClient._api_key_envs.get(platform)
    declared_voice = BaseClient._platforms.get(platform, Platform(platform)).default_voice
    if api_key_env is not None and declared_key not in (None, api_key_env):
        raise PlatformDetailsError(f"{client} names {api_key_env} for {platform}'s API key, but it's {declared_key}")
    if default_voice is not None and declared_voice not in (None, default_voice):
        raise PlatformDetailsError(
            f"{client} gives {platform} the default voice {default_voice}, but it's {declared_voice}"
        )
    if api_key_env is not None:
        BaseClient._api_key_envs[platform] = api_key_env
    if default_voice is not None:
        BaseClient._platforms[platform] = Platform(platform, default_voice)


def _check_models(client: type[BaseClient], model_type: ModelType) -> None:
    """A client lists only its own platform's models of its type, leaves retired and default to the database, and
    repeats no model its platform's other clients list (models are keyed by platform and ID)."""
    taken = {
        model.id
        for (platform, _), other in BaseClient._registry.items()
        if platform == client.platform
        for model in other.MODELS
    }
    for model in client.MODELS:
        if model.platform != client.platform or model.type is not model_type:
            raise DeclaredModelError(
                f"{client.__name__} runs {client.platform} {model_type.value} models but lists {model} "
                f"({model.type.value})"
            )
        if model.retired or model.is_default:
            raise DeclaredModelError(
                f"{client.__name__} sets retired or is_default on {model}; the database decides those"
            )
        if model.id in taken:
            raise DeclaredModelError(f"{client.__name__} lists {model}, but {client.platform} already has that ID")
        taken.add(model.id)
