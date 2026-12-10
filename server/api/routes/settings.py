"""Settings for every project and for the deployment's accounts with providers: the model each type defaults to in new
projects, and providers' API keys."""

from fastapi import APIRouter

from server.api.deps import CurrentUserDep, PipelineDep
from server.api.schemas import ApiKeyIn, ApiKeyOut, DefaultModelOut, KeyTestIn, KeyTestOut, ModelChoiceIn, ModelOut
from server.clients.base_client import BaseClient
from server.constants.ai_platforms import Model, ModelType
from server.production.pipeline import Pipeline

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("/default-models")
def default_models(pipeline: PipelineDep) -> list[DefaultModelOut]:
    """The model new projects take for each type, every type in turn; a default that can't run says why."""
    defaults = pipeline.default_models()
    return [
        DefaultModelOut(type=model_type, model=_shown(pipeline, defaults.get(model_type))) for model_type in ModelType
    ]


@router.put("/default-models/{model_type}")
def set_default_model(model_type: ModelType, body: ModelChoiceIn, pipeline: PipelineDep) -> DefaultModelOut:
    """Make a model the one new projects take for its type. It must be of the type and able to run; existing projects
    keep the models they chose."""
    model = pipeline.set_default_model(model_type, body.platform, body.model_id)
    return DefaultModelOut(type=model_type, model=_shown(pipeline, model))


@router.get("/keys")
def api_keys(pipeline: PipelineDep) -> list[ApiKeyOut]:
    """Every platform whose clients take an API key, by name, with whether one is set: never the key itself."""
    stored = pipeline.keys.keys()
    return [
        ApiKeyOut.of(platform, declared, stored.get(platform))
        for platform, declared in BaseClient.key_platforms().items()
    ]


@router.put("/keys/{platform}")
def set_api_key(platform: str, body: ApiKeyIn, pipeline: PipelineDep, user: CurrentUserDep) -> ApiKeyOut:
    """Set the platform's API key, replacing the one before; its models can run from the next call on."""
    stored = pipeline.keys.set(platform, body.key, user_id=user.id)
    return ApiKeyOut.of(platform, BaseClient.key_platforms()[platform], stored)


@router.delete("/keys/{platform}", status_code=204)
def delete_api_key(platform: str, pipeline: PipelineDep, user: CurrentUserDep) -> None:
    """Remove the platform's API key: its models can't run until another is set."""
    pipeline.keys.delete(platform, user_id=user.id)


@router.post("/keys/{platform}/test")
def test_api_key(platform: str, body: KeyTestIn, pipeline: PipelineDep) -> KeyTestOut:
    """Ask the platform's provider whether it takes the key given, or the saved one, with a call that makes nothing and
    costs nothing. A key it refuses is an answer, not an error: works says which."""
    result = pipeline.keys.test(platform, body.key)
    return KeyTestOut(works=result.works, message=result.message)


def _shown(pipeline: Pipeline, model: Model | None) -> ModelOut | None:
    return None if model is None else ModelOut.of(model, unavailable=pipeline.unavailable(model))
