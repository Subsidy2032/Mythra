"""Makes a still image of each shot from its description and reference images: a cheap check before video."""

from server.clients.payloads import ImageInput
from server.constants.ai_platforms import ModelType
from server.production.steps.base_step import Plan, Step, StepError, StepOutput
from server.production.steps.formats import aspect_ratio_for
from server.production.steps.shot_prompt import describe_shot, reference_file_name, reference_targets
from server.production.target import Target


class KeyframeStep(Step):
    NAME = "keyframe"
    LABEL = "Keyframe"
    MODEL_TYPE = ModelType.IMAGE
    SCOPE = "shot"
    EXTENSION = ".png"
    AFTER = "voice"
    BEFORE = None

    def targets(self, ctx):
        return [Target.for_shot(ctx.current_scene.number, shot.assigned_id) for shot in ctx.shots()]

    def dependencies(self, ctx, target):
        dependencies = [("script", Target.for_scene(target.scene_number))]
        try:
            shot = ctx.shot(target)
        except StepError:
            return dependencies
        references = reference_targets(ctx.project, shot)
        return dependencies + [("reference_image", reference) for reference in references]

    def plan(self, ctx, target):
        shot = ctx.shot(target)
        files = {
            reference_file_name(reference): ctx.selected_media("reference_image", reference)
            for reference in reference_targets(ctx.project, shot)
        }
        return Plan(
            prompt=describe_shot(ctx.project, shot),
            params={"aspect_ratio": aspect_ratio_for(ctx.model(self), ctx.project.aspect_ratio)},
            files=files,
        )

    def produce(self, ctx, target, plan):
        request = ImageInput(
            prompt=plan.prompt,
            reference_images=tuple(ctx.read_media(take) for take in plan.files.values()),
            aspect_ratio=plan.params["aspect_ratio"],
        )
        return StepOutput(ctx.client(self, plan).generate(request))
