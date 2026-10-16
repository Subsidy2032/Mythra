"""The platforms and models that can be chosen, as loaded from the database."""

from server.constants.ai_platforms import Model, ModelType

# The platform that new projects use until a step is given another model.
DEFAULT_PLATFORM = "mock"


class PlatformNotFoundError(LookupError):
    """No platform has the requested name."""


class ModelNotFoundError(LookupError):
    """A platform has no model with the requested ID."""


class Catalog:
    def __init__(self, models: list[Model]) -> None:
        self._models = {(model.platform, model.id): model for model in models}

    def platforms(self) -> list[str]:
        return sorted({platform for platform, _ in self._models})

    def model(self, platform: str, model_id: str) -> Model:
        try:
            return self._models[(platform, model_id)]
        except KeyError:
            if platform not in self.platforms():
                raise PlatformNotFoundError(f"No platform named {platform!r}") from None
            raise ModelNotFoundError(f"{platform} has no model {model_id!r}") from None

    def models(
        self, platform: str | None = None, model_type: ModelType | None = None, *, include_retired: bool = False
    ) -> list[Model]:
        """Models sorted by platform and ID, optionally filtered; retired models only if asked for."""
        return [
            model
            for _, model in sorted(self._models.items())
            if (platform is None or model.platform == platform)
            and (model_type is None or model.type is model_type)
            and (include_retired or not model.retired)
        ]

    def default_model(self, model_type: ModelType) -> Model:
        """The default platform's model of a type, used until a project chooses another."""
        models = self.models(DEFAULT_PLATFORM, model_type)
        if not models:
            raise ModelNotFoundError(f"The {DEFAULT_PLATFORM} platform has no {model_type.value} model")
        return models[0]
