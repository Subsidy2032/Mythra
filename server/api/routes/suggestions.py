"""Suggestions for a project's fields while it's being created or edited (server/production/suggestions.py)."""

import base64
import dataclasses

from fastapi import APIRouter

from server.api.deps import PipelineDep
from server.api.schemas import SuggestedVoiceOut, SuggestionOut
from server.production.suggestions import SuggestionRequest

router = APIRouter(tags=["suggestions"])


@router.post("/suggestions")
def suggest(body: SuggestionRequest, pipeline: PipelineDep) -> SuggestionOut:
    """Suggest a value for one field from the form as it is. It calls the model during the request and saves nothing."""
    suggestion = pipeline.suggest(body)
    image = None if suggestion.image is None else base64.b64encode(suggestion.image).decode()
    audio = None if suggestion.audio is None else base64.b64encode(suggestion.audio).decode()
    voice = None if suggestion.voice is None else SuggestedVoiceOut(**dataclasses.asdict(suggestion.voice))
    return SuggestionOut(field=suggestion.field, text=suggestion.text, image_base64=image, voice=voice,
                         audio_base64=audio, audio_extension=suggestion.audio_extension,
                         duration_seconds=suggestion.audio_seconds, seed=suggestion.seed)
