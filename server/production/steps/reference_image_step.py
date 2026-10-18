"""Makes a reference image for a character, location or prop in the bible, so they look the same in every shot.

Must-match props (a real product) are never generated: their reference image has to be uploaded.
"""

from server.clients.payloads import ImageInput
from server.constants.ai_platforms import Model, ModelType
from server.production.models import AssetKind, Prop
from server.production.steps.base_step import Plan, Step, StepError, StepOutput
from server.production.steps.formats import aspect_ratio_for
from server.production.steps.shot_prompt import reference_targets


class ReferenceImageStep(Step):
    NAME = "reference_image"
    MODEL_TYPE = ModelType.IMAGE
    SCOPE = "asset"
    EXTENSION = ".png"

    def targets(self, ctx):
        """The assets shown in the scene's shots, each listed once."""
        targets = []
        for shot in ctx.shots():
            for target in reference_targets(ctx.project, shot):
                if target not in targets:
                    targets.append(target)
        return targets

    def plan(self, ctx, target):
        project = ctx.project
        entry = project.asset(target.asset_kind, target.asset_id)
        if entry is None:
            raise StepError(f"No {target.asset_kind} {target.asset_id!r} in the bible")
        request = reference_request(
            ctx.model(self), target.asset_kind, entry.name, entry.description, project.style, project.aspect_ratio
        )
        # An uploaded image of a real object stays right when its description or the style changes.
        hash_basis = {"must_match": True} if must_match(entry) else None
        return Plan(prompt=request.prompt, params={"aspect_ratio": request.aspect_ratio}, hash_basis=hash_basis)

    def produce(self, ctx, target, plan):
        entry = ctx.project.asset(target.asset_kind, target.asset_id)
        if must_match(entry):
            raise StepError(must_match_message(entry.name))
        request = ImageInput(prompt=plan.prompt, aspect_ratio=plan.params["aspect_ratio"])
        return StepOutput(ctx.client(self, plan).generate(request))


def reference_request(
    model: Model, kind: AssetKind, name: str, description: str, style: str, project_aspect_ratio: str
) -> ImageInput:
    """The request for a reference image; also used for suggested images (server/production/suggestions.py)."""
    if kind == "character":
        prompt = f"Character reference of {name}: {description}. Full body, neutral pose, plain background."
        # Square suits a character or object reference; otherwise fall back to the project's shape.
        aspect_ratio = aspect_ratio_for(model, "1:1", project_aspect_ratio)
    elif kind == "prop":
        prompt = f"Reference image of {name}: {description}. The object alone on a plain background."
        aspect_ratio = aspect_ratio_for(model, "1:1", project_aspect_ratio)
    else:
        prompt = f"Reference image of {name}: {description}. No people."
        aspect_ratio = aspect_ratio_for(model, project_aspect_ratio)
    if style:
        prompt += f" Style: {style}"
    return ImageInput(prompt=prompt, aspect_ratio=aspect_ratio)


def must_match(entry) -> bool:
    return isinstance(entry, Prop) and entry.must_match


def must_match_message(name: str) -> str:
    return f"Upload a reference image of {name}: it must match the real object exactly, so it isn't generated"
