"""Suggestions for a project's fields while it's being created or edited (server/production/suggestions.py)."""

import base64

from fastapi import APIRouter

from server.api.deps import PipelineDep
from server.api.schemas import SuggestionOut
from server.production.suggestions import SuggestionRequest

router = APIRouter(tags=["suggestions"])


@router.post("/suggestions")
def suggest(body: SuggestionRequest, pipeline: PipelineDep) -> SuggestionOut:
    """Suggest a value for one field from the form as it is. It calls the model during the request and saves nothing."""
    suggestion = pipeline.suggest(body)
    image = None if suggestion.image is None else base64.b64encode(suggestion.image).decode()
    return SuggestionOut(field=suggestion.field, text=suggestion.text, image_base64=image)
