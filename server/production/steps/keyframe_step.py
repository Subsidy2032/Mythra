"""Makes a still image of each shot from its description and reference images: a cheap check before video."""

from server.clients.payloads import ImageInput
from server.clients.usage import Size
from server.constants.ai_platforms import ModelType
from server.production.steps.base_step import Plan, Step, StepError, StepOutput
from server.production.steps.formats import aspect_ratio_for
from server.production.steps.shot_prompt import (
    before_one_picture,
    describe_keyframe,
    left_out_references,
    reference_file_name,
    sent_references,
)
from server.production.target import Target


class KeyframeStep(Step):
    NAME = "keyframe"
    LABEL = "Keyframe"
    MODEL_TYPE = ModelType.IMAGE
    SCOPE = "shot"
    EXTENSION = ".png"
    REQUIRES = ("script", "reference_image")
    SENDS_REFERENCES = True

    def targets(self, ctx):
        return [Target.for_shot(ctx.current_scene.number, shot.assigned_id) for shot in ctx.shots()]

    def dependencies(self, ctx, target):
        dependencies = [("script", Target.for_scene(target.scene_number))]
        try:
            shot = ctx.shot(target)
        except StepError:
            return dependencies
        return dependencies + [("reference_image", reference) for reference in sent_references(ctx, self, shot)]

    def size(self, ctx, target):
        # Its plan needs the reference images' takes, which only add to their count.
        shot = ctx.shot(target)
        references = sent_references(ctx, self, shot)
        return Size(chars=len(describe_keyframe(ctx.project, shot, references)), images=len(references))

    def plan(self, ctx, target):
        shot = ctx.shot(target)
        references = sent_references(ctx, self, shot)
        files = {
            reference_file_name(reference): ctx.selected_media("reference_image", reference)
            for reference in references
        }
        prompt = describe_keyframe(ctx.project, shot, references)
        return Plan(
            prompt=prompt,
            params={"aspect_ratio": aspect_ratio_for(ctx.model(self), ctx.project.aspect_ratio)},
            files=files,
            left_out=left_out_references(ctx, self, shot),
            hash_basis=before_one_picture(prompt),
        )

    def produce(self, ctx, target, plan):
        request = ImageInput(
            prompt=plan.prompt,
            reference_images=tuple(ctx.read_media(file.take) for file in plan.files.values()),
            aspect_ratio=plan.params["aspect_ratio"],
        )
        return StepOutput(ctx.client(self, plan).generate(request))
