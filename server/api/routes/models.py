"""The model catalog: which models steps can use."""

from fastapi import APIRouter

from server.api.deps import PipelineDep
from server.api.schemas import ModelOut
from server.constants.ai_platforms import ModelType

router = APIRouter(tags=["models"])


@router.get("/models")
def available_models(pipeline: PipelineDep, type: ModelType | None = None) -> list[ModelOut]:
    """Models that can be chosen: not retired, and with a client to run them."""
    return [ModelOut.of(model) for model in pipeline.available_models(type)]


@router.get("/models/unavailable")
def models_without_clients(pipeline: PipelineDep) -> list[ModelOut]:
    """Current models that can't run yet because no client is registered for them."""
    return [ModelOut.of(model) for model in pipeline.models_without_clients()]
