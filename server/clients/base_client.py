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
can say that the platform takes an API key (api_key, with its provider's name for
the settings page, see server/clients/api_keys.py) and give the voice for speakers
without one (default_voice). Each registered client lists the models it runs in
MODELS, with their capabilities; the catalog in the database is synced from them
(server/catalog_sync.py):

    class GoogleClient(BaseClient[InputT, OutputT], platform="google", api_key=ApiKey("Google")): ...
    class VeoClient(GoogleClient[str, bytes], model_type=ModelType.VIDEO):
        MODELS = (Model("google", "veo-4", ModelType.VIDEO, clip_seconds=(4, 6, 8), notes="Verified ..."),)

What a call uses, in the units its provider charges by, is its usage (server/clients/usage.py): by default worked out
from the request in its model type's units (seconds of video, characters spoken). A client whose provider charges by
something else lists its METERS, and a client whose provider reports what a call used sets self.usage in generate(),
before returning or raising.

A client whose libraries are an optional extra of the server (the Local platform's) imports them only when it runs a
model, and lists their top-level module names in LIBRARIES. Where one of them can't be imported, its models are still
listed, saying why they can't run (WITHOUT_LIBRARIES), and making the client is refused (NotInstalledError). A client
whose models run on a service beside Mythra (the local text model's Ollama) says in service_missing() when it isn't
there, which only keeps its models from being chosen.
"""

import importlib.util
from abc import ABC, abstractmethod
from collections.abc import Callable, Collection
from functools import cache
from typing import Any, ClassVar, Generic, Literal, TypeVar

from server.clients.api_keys import ApiKey, KeyCheck, KeySource, NoKeys, UnreadableApiKeyError
from server.clients.errors import ProviderError
from server.clients.usage import DEFAULT_METERS, Size, Usage, default_usage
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
    """The platform's API key isn't set, or can't be read (missing is "unreadable"), or its clients don't say it takes
    one (missing is None)."""

    def __init__(self, provider: str, detail: str, missing: Literal["missing", "unreadable"] | None = None) -> None:
        super().__init__("setup", detail, provider=provider, api_key=missing)


class ClientNotFoundError(LookupError):
    """No client is registered for the requested platform and model type."""


class PlatformNotRunError(ClientNotFoundError):
    """The platform has a client for the model, but this process doesn't run it: a public demo runs only the mock's
    models (see BaseClient.use_platforms), and a server without a client's libraries can't run that client's models
    (NotInstalledError). The message is written for the person."""


class NotInstalledError(PlatformNotRunError):
    """The client's libraries (its LIBRARIES, an optional extra of the server) can't be imported in this process, so
    its models can't run here."""


class ModelMismatchError(ValueError):
    """A client was given a model from another platform or of another type."""


class BaseClient(ABC, Generic[InputT, OutputT]):
    # Keyed by platform name (as in the model catalog) and model type.
    _registry: ClassVar[dict[tuple[str, ModelType], type["BaseClient"]]] = {}
    # The details clients declare for their platform, by platform name.
    _platforms: ClassVar[dict[str, Platform]] = {}
    # The platforms that take an API key, by name.
    _api_keys: ClassVar[dict[str, ApiKey]] = {}
    # Where clients get their platform's key: the process gives it when it starts (use_key_source).
    _key_source: ClassVar[KeySource] = NoKeys()
    # The platforms whose models this process runs, None for every one; and why the others don't run, in words for the
    # person (use_platforms).
    _runs: ClassVar[frozenset[str] | None] = None
    _not_run_reason: ClassVar[str] = ""

    platform: ClassVar[str]
    model_type: ClassVar[ModelType]
    # The models a registered client runs, with their capabilities. Whether one is retired or the default is up to
    # the database, so neither is set here.
    MODELS: ClassVar[tuple[Model, ...]] = ()
    # The units the provider charges by, which the model's prices are given in; None for the model type's.
    METERS: ClassVar[tuple[str, ...] | None] = None
    # The top-level modules a client imports only when it runs a model, being an optional extra of the server; and why
    # its models can't run where one of them is missing, in words for the person (not_installed).
    LIBRARIES: ClassVar[tuple[str, ...]] = ()
    WITHOUT_LIBRARIES: ClassVar[str] = "Not installed on this server: the libraries its models need are missing"

    def __init_subclass__(
        cls,
        platform: str | None = None,
        model_type: ModelType | None = None,
        api_key: ApiKey | None = None,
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
        if api_key is not None or default_voice is not None:
            if platform is None:
                raise PlatformDetailsError(f"{cls.__name__} sets platform details without declaring its platform")
            _declare_platform_details(cls.__name__, platform, api_key, default_voice)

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
        # Every call of a model goes through a client, so this is where a platform this process doesn't run stops, and a
        # client whose libraries aren't installed.
        reason = self.not_run(model.platform)
        if reason is not None:
            raise PlatformNotRunError(reason)
        reason = self.not_installed(model.platform, model.type)
        if reason is not None:
            raise NotInstalledError(reason)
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
        """The platform's API key, as set on the settings page (from the process's key source)."""
        declared = BaseClient._api_keys.get(self.platform)
        if declared is None:
            raise MissingApiKeyError(self.platform, f"No {self.platform} client says it takes an API key (api_key)")
        try:
            key = BaseClient._key_source.key_for(self.platform)
        except UnreadableApiKeyError as error:
            raise MissingApiKeyError(declared.provider, str(error), "unreadable") from error
        if key is None:
            raise MissingApiKeyError(declared.provider, f"{self.platform} has no API key set", "missing")
        return key

    @classmethod
    def use_key_source(cls, source: KeySource) -> None:
        """Where every client in this process gets its platform's API key from now on."""
        BaseClient._key_source = source

    @classmethod
    def use_platforms(cls, platforms: Collection[str] | None, reason: str = "") -> None:
        """Run only the models of these platforms in this process from now on (None: every platform's). The others'
        clients stay registered, so their models are still listed, but making a client of one is refused
        (PlatformNotRunError), saying reason."""
        BaseClient._runs = None if platforms is None else frozenset(platforms)
        BaseClient._not_run_reason = reason

    @classmethod
    def not_run(cls, platform: str) -> str | None:
        """Why this process doesn't run the platform's models, in words for the person; None when it does."""
        if BaseClient._runs is None or platform in BaseClient._runs:
            return None
        return BaseClient._not_run_reason or f"This deployment doesn't run {platform}'s models"

    @classmethod
    def not_installed(cls, platform: str, model_type: ModelType) -> str | None:
        """Why the client of the platform's models of the type can't run in this process for want of its LIBRARIES, in
        words for the person; None when they're all there, or no client is registered for them."""
        client = BaseClient._registry.get((platform, model_type))
        if client is None or all(_importable(name) for name in client.LIBRARIES):
            return None
        return client.WITHOUT_LIBRARIES

    @classmethod
    def service_missing(cls, model: Model) -> str | None:
        """Why the client's model can't run for want of a service it runs on, in words for the person; None when it's
        there, or the client needs none. Asked only where models are listed and chosen, not when a client is made: the
        answer may be a few seconds old, and a call has its own errors."""
        return None

    @classmethod
    def key_platforms(cls) -> dict[str, ApiKey]:
        """The platforms whose clients take an API key, by name, sorted."""
        return dict(sorted(BaseClient._api_keys.items()))

    @classmethod
    def key_check(cls, platform: str) -> Callable[[str], str | None] | None:
        """How to check a key with the platform's provider (KeyCheck.check_key), or None when none of its clients
        can."""
        for (registered, _), client in sorted(BaseClient._registry.items(), key=lambda item: item[0][1].value):
            if registered == platform and issubclass(client, KeyCheck):
                return client.check_key
        return None

    @classmethod
    def get_client_class(cls, platform: str, model_type: ModelType) -> type["BaseClient"]:
        """Return the registered client class for a platform name and model type."""
        try:
            return BaseClient._registry[(platform, model_type)]
        except KeyError:
            raise ClientNotFoundError(f"No client registered for {platform}/{model_type.value}") from None

    @classmethod
    def is_registered(cls, platform: str, model_type: ModelType) -> bool:
        """Whether the platform has a client for the type at all, which goes on running a model it doesn't list any
        more unless it says otherwise (still_runs)."""
        return (platform, model_type) in BaseClient._registry

    @classmethod
    def lists(cls, model_id: str) -> bool:
        """Whether the client lists the model in MODELS. One it doesn't list any more was dropped, and the next sync of
        the catalog retires it, unless it's its type's default."""
        return any(model.id == model_id for model in cls.MODELS)

    @classmethod
    def still_runs(cls, model_id: str) -> bool:
        """Whether the client can run a model of its platform and type by this ID, listed or not. A provider's API is
        given the ID, so a client goes on running one it doesn't list any more; a client that keeps what each model
        needs itself (a local model's repository) can't once that's gone, and says so here."""
        return True

    @classmethod
    def has_client(cls, model: Model) -> bool:
        """Whether a client is registered for the model's platform and type, and lists the model. Asked only where
        models are listed and chosen, not when a client is made: a project keeps a model its client dropped, and its
        steps still call it."""
        client = BaseClient._registry.get((model.platform, model.type))
        return client is not None and client.lists(model.id)

    @abstractmethod
    def generate(self, input_data: InputT, seed: int | None = None) -> OutputT:
        """Send input to the model and return its output.

        Only clients of models whose catalog entry has supports_seed are given a seed; with the same seed and input,
        the model should make the same output.
        """


@cache
def _importable(name: str) -> bool:
    """Whether a top-level module can be imported here, found without importing it, once per process: installing a
    library means restarting the server anyway."""
    return importlib.util.find_spec(name) is not None


def _declare_platform_details(client: str, platform: str, api_key: ApiKey | None, default_voice: str | None) -> None:
    """Record a platform's details; another client may repeat them, but not change them."""
    declared_key = BaseClient._api_keys.get(platform)
    declared_voice = BaseClient._platforms.get(platform, Platform(platform)).default_voice
    if api_key is not None and declared_key not in (None, api_key):
        raise PlatformDetailsError(f"{client} gives {platform}'s API key as {api_key}, but it's {declared_key}")
    if default_voice is not None and declared_voice not in (None, default_voice):
        raise PlatformDetailsError(
            f"{client} gives {platform} the default voice {default_voice}, but it's {declared_voice}"
        )
    if api_key is not None:
        BaseClient._api_keys[platform] = api_key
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
