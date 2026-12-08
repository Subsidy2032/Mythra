"""Makes a still image of each shot from its description and reference images: a cheap check before video. Its
keyframe is the frame its video starts from; a shot whose video also ends on a given frame gets an end frame too
(end_frame_step.py), drawn the same way.

A shot can match an earlier shot of its scene: its keyframe is drawn with the earlier one's as a reference image, after
the bible's, so the place, the clothes and the light stay the same from shot to shot (its video gets it too). Matches
only point earlier, so a scene's keyframes are made in an order with no loops.
"""

from abc import abstractmethod

from server.clients.payloads import ImageInput
from server.clients.usage import Size
from server.constants.ai_platforms import ModelType
from server.production.models import Project, Shot
from server.production.steps.base_step import Plan, Step, StepError, StepOutput
from server.production.steps.formats import aspect_ratio_for
from server.production.steps.shot_prompt import (
    KEYFRAME,
    before_one_picture,
    bible_references,
    describe_keyframe,
    has_keyframe,
    left_out_references,
    matched_keyframe,
    picture_dependency,
    picture_input,
    reference_file_name,
    reference_targets,
)
from server.production.target import Target


class ShotPictureStep(Step):
    """A still of one of a shot's frames, drawn from its description and reference images: the keyframes sent first
    (first_pictures), the bible's images, then those sent after them if there's room (later_pictures)."""

    MODEL_TYPE = ModelType.IMAGE
    SCOPE = "shot"
    EXTENSION = ".png"
    SENDS_REFERENCES = True

    @abstractmethod
    def pictures(self, ctx, shot: Shot) -> bool:
        """Whether the shot has this still."""

    @abstractmethod
    def describe(self, project: Project, shot: Shot, references: list[Target]) -> str:
        """The prompt for the still."""

    def first_pictures(self, ctx, shot: Shot) -> list[Target]:
        return []

    def later_pictures(self, ctx, shot: Shot) -> list[Target]:
        return []

    def targets(self, ctx):
        return [
            Target.for_shot(ctx.current_scene.number, shot.assigned_id)
            for shot in ctx.shots()
            if self.pictures(ctx, shot)
        ]

    def references(self, ctx, shot):
        if not self.pictures(ctx, shot):
            return []
        limit = ctx.model(self).max_reference_images
        first = self.first_pictures(ctx, shot)[:limit]
        bible = bible_references(ctx, self, shot, limit - len(first))
        later = self.later_pictures(ctx, shot)[: limit - len(first) - len(bible)]
        return first + bible + later

    def dependencies(self, ctx, target):
        dependencies = [("script", Target.for_scene(target.scene_number))]
        try:
            shot = ctx.shot(target)
        except StepError:
            return dependencies
        return dependencies + [picture_dependency(reference) for reference in self.references(ctx, shot)]

    def size(self, ctx, target):
        # Its plan needs the reference images' takes, which only add to their count.
        shot = ctx.shot(target)
        references = self.references(ctx, shot)
        return Size(chars=len(self.describe(ctx.project, shot, references)), images=len(references))

    def plan(self, ctx, target):
        shot = ctx.shot(target)
        references = self.references(ctx, shot)
        files = {reference_file_name(reference): picture_input(ctx, reference) for reference in references}
        prompt = self.describe(ctx.project, shot, references)
        wanted = self.first_pictures(ctx, shot) + reference_targets(ctx.project, shot) + self.later_pictures(ctx, shot)
        return Plan(
            prompt=prompt,
            params={"aspect_ratio": aspect_ratio_for(ctx.model(self), ctx.project.aspect_ratio)},
            files=files,
            left_out=left_out_references(ctx, self, shot, wanted),
            hash_basis=before_one_picture(prompt),
        )

    def produce(self, ctx, target, plan):
        request = ImageInput(
            prompt=plan.prompt,
            reference_images=tuple(ctx.read_media(file.take) for file in plan.files.values()),
            aspect_ratio=plan.params["aspect_ratio"],
        )
        return StepOutput(ctx.client(self, plan).generate(request))


class KeyframeStep(ShotPictureStep):
    NAME = KEYFRAME
    LABEL = "Keyframe"
    FRAME = "first"
    REQUIRES = ("script", "reference_image")

    def pictures(self, ctx, shot):
        return has_keyframe(ctx, shot)

    def describe(self, project, shot, references):
        return describe_keyframe(project, shot, references)

    def later_pictures(self, ctx, shot):
        return matched_keyframe(ctx, shot)
