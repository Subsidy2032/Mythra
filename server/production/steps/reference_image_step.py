"""Makes a reference image for a character or location in the bible, so they look the same in every shot."""

from server.clients.payloads import ImageInput
from server.constants.ai_platforms import ModelType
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
            for target in reference_targets(shot):
                if target not in targets:
                    targets.append(target)
        return targets

    def plan(self, ctx, target):
        project = ctx.project
        model = ctx.model(self)
        if target.asset_kind == "character":
            character = project.character(target.asset_id)
            if character is None:
                raise StepError(f"No character {target.asset_id!r} in the bible")
            prompt = (
                f"Character reference of {character.name}: {character.description}. "
                "Full body, neutral pose, plain background."
            )
            # Square suits a character reference; otherwise fall back to the project's shape.
            aspect_ratio = aspect_ratio_for(model, "1:1", project.aspect_ratio)
        else:
            location = project.location(target.asset_id)
            if location is None:
                raise StepError(f"No location {target.asset_id!r} in the bible")
            prompt = f"Reference image of {location.name}: {location.description}. No people."
            aspect_ratio = aspect_ratio_for(model, project.aspect_ratio)
        if project.style:
            prompt += f" Style: {project.style}"
        return Plan(prompt=prompt, params={"aspect_ratio": aspect_ratio})

    def produce(self, ctx, target, plan):
        request = ImageInput(prompt=plan.prompt, aspect_ratio=plan.params["aspect_ratio"])
        return StepOutput(ctx.client(self).generate(request))
