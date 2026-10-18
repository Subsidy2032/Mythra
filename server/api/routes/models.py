"""The model catalog: which models steps can use."""

from fastapi import APIRouter

from server.api.deps import PipelineDep
from server.api.schemas import ModelOut, VoiceOut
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


@router.get("/models/{platform}/{model_id}/voices")
def voices(platform: str, model_id: str, pipeline: PipelineDep) -> list[VoiceOut]:
    """The voices a speech model offers, for characters and the narrator; voice IDs are stored per platform."""
    default_voice = pipeline.store.load_catalog().platform(platform).default_voice
    return [VoiceOut.of(voice, default_voice) for voice in pipeline.voices(platform, model_id)]
