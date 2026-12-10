"""Settings for every project and for the deployment's accounts with providers: the model each type defaults to in new
projects."""

from fastapi import APIRouter

from server.api.deps import PipelineDep
from server.api.schemas import DefaultModelOut, ModelChoiceIn, ModelOut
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


def _shown(pipeline: Pipeline, model: Model | None) -> ModelOut | None:
    return None if model is None else ModelOut.of(model, unavailable=pipeline.unavailable(model))
