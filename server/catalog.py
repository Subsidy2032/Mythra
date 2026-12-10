"""The platforms and models that can be chosen, as loaded from the database."""

from server.constants.ai_platforms import Model, ModelType, Platform


class PlatformNotFoundError(LookupError):
    """No platform has the requested name."""


class ModelNotFoundError(LookupError):
    """A platform has no model with the requested ID."""


class Catalog:
    def __init__(self, models: list[Model], platforms: list[Platform] | None = None) -> None:
        self._models = {(model.platform, model.id): model for model in models}
        # Platforms without their own record (e.g. in small test catalogs) have no default voice.
        self._platforms = {model.platform: Platform(model.platform) for model in models}
        self._platforms.update({platform.name: platform for platform in platforms or []})

    def platforms(self) -> list[str]:
        return sorted(self._platforms)

    def platform(self, name: str) -> Platform:
        try:
            return self._platforms[name]
        except KeyError:
            raise PlatformNotFoundError(f"No platform named {name!r}") from None

    def model(self, platform: str, model_id: str) -> Model:
        try:
            return self._models[(platform, model_id)]
        except KeyError:
            self.platform(platform)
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
        """The model new projects use for steps of a type."""
        for model in self.models(model_type=model_type):
            if model.is_default:
                return model
        raise ModelNotFoundError(f"No default {model_type.value} model; mark one with is_default")

    def defaults(self) -> dict[ModelType, Model]:
        """The default model of each type that has one, including a default no client lists any more (the catalog
        sync keeps it rather than leave its type without one)."""
        return {model.type: model for model in self.models() if model.is_default}
