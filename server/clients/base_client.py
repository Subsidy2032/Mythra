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
"""

from abc import ABC, abstractmethod
from typing import Any, ClassVar, Generic, TypeVar

from server.constants.ai_platforms import Model, ModelType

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


class ClientNotFoundError(LookupError):
    """No client is registered for the requested platform and model type."""


class ModelMismatchError(ValueError):
    """A client was given a model from another platform or of another type."""


class BaseClient(ABC, Generic[InputT, OutputT]):
    # Keyed by platform name (as in the model catalog) and model type.
    _registry: ClassVar[dict[tuple[str, ModelType], type["BaseClient"]]] = {}

    platform: ClassVar[str]
    model_type: ClassVar[ModelType]

    def __init_subclass__(
        cls,
        platform: str | None = None,
        model_type: ModelType | None = None,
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

        cls.model_type = model_type
        BaseClient._registry[key] = cls

    def __init__(self, model: Model) -> None:
        if model.platform != self.platform or model.type is not self.model_type:
            raise ModelMismatchError(f"{model} is not a {self.platform} {self.model_type.value} model")
        self.model = model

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
