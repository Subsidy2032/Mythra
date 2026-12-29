"""The model catalog: which models steps can use."""

from fastapi import APIRouter

from server.api.deps import CurrentUserDep, PipelineDep
from server.api.schemas import ModelOut, VoiceOut, VoiceSampleOut
from server.constants.ai_platforms import Model, ModelType
from server.production.pipeline import Pipeline

router = APIRouter(tags=["models"])


def _listed(pipeline: Pipeline, models: list[Model]) -> list[ModelOut]:
    """The models with what goes beside them in a list: a speech model's platform's default voice, and why each can't
    run now, if it can't."""
    catalog = pipeline.store.load_catalog()
    keys = pipeline.keys.status()
    return [
        ModelOut.of(
            model,
            catalog.platform(model.platform).default_voice if model.type is ModelType.SPEECH else None,
            pipeline.unavailable(model, keys),
        )
        for model in models
    ]


@router.get("/models")
def available_models(pipeline: PipelineDep, type: ModelType | None = None) -> list[ModelOut]:
    """Models that can be chosen: not retired, and with a client that lists them. Each says why it can't run now, if it
    can't (a demo doesn't run its platform, its client's libraries aren't installed, the service it runs on isn't
    answering or doesn't have it, or its platform's API key isn't set), and the kind of reason. Speech models also say
    their platform's default voice."""
    return _listed(pipeline, pipeline.available_models(type))


@router.get("/models/unavailable")
def models_without_clients(pipeline: PipelineDep) -> list[ModelOut]:
    """Current models that can't be chosen because no client lists them, such as a type's default (is_default) that its
    client dropped, each saying so. A project that uses such a default goes on using it, so each is told like those of
    GET /models."""
    return _listed(pipeline, pipeline.models_without_clients())


@router.get("/models/{platform}/{model_id}/voices")
def voices(platform: str, model_id: str, pipeline: PipelineDep) -> list[VoiceOut]:
    """The voices a speech model offers, for characters and the narrator; voice IDs are stored per platform."""
    default_voice = pipeline.store.load_catalog().platform(platform).default_voice
    return [VoiceOut.of(voice, default_voice) for voice in pipeline.voices(platform, model_id)]


@router.post("/models/{platform}/{model_id}/voices/{voice_id}/sample")
def voice_sample(
    platform: str, model_id: str, voice_id: str, pipeline: PipelineDep, user: CurrentUserDep
) -> VoiceSampleOut:
    """A short line spoken in the voice, to hear it before choosing it. It runs the model; saves nothing but the record
    of what it cost."""
    return VoiceSampleOut.of(pipeline.voice_sample(platform, model_id, voice_id, user_id=user.id))
