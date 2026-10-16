"""Choosing an output format and length the chosen model supports, before any provider is called."""

from server.constants.ai_platforms import Model
from server.production.steps.base_step import StepError


def aspect_ratio_for(model: Model, *preferred: str) -> str:
    """The first of the preferred aspect ratios that the model can produce."""
    if not model.aspect_ratios:
        raise StepError(f"{model} has no aspect ratios set (aspect_ratios), so its output shape can't be checked")
    for ratio in preferred:
        if ratio in model.aspect_ratios:
            return ratio
    raise StepError(f"{model} can't produce {' or '.join(preferred)}; it supports {', '.join(model.aspect_ratios)}")


def max_seconds(model: Model) -> int:
    """The longest clip a sound or music model can make."""
    if not model.max_seconds:
        raise StepError(f"{model} has no maximum length set (max_seconds), so clip lengths can't be checked")
    return model.max_seconds
