"""Animates each shot, starting from its keyframe, with a clip long enough for its spoken line."""

from server.clients.payloads import VideoInput
from server.constants.ai_platforms import Model, ModelType
from server.production.steps.base_step import Plan, Step, StepError, StepOutput
from server.production.steps.formats import aspect_ratio_for
from server.production.steps.shot_prompt import describe_shot, reference_file_name, reference_targets
from server.production.target import Target


class VideoStep(Step):
    NAME = "video"
    LABEL = "Video"
    MODEL_TYPE = ModelType.VIDEO
    SCOPE = "shot"
    EXTENSION = ".mp4"
    AFTER = "keyframe"
    BEFORE = None

    def targets(self, ctx):
        return [Target.for_shot(ctx.current_scene.number, shot.assigned_id) for shot in ctx.shots()]

    def dependencies(self, ctx, target):
        return [("voice", target), ("keyframe", target)]

    def plan(self, ctx, target):
        shot = ctx.shot(target)
        model = ctx.model(self)
        files = {}
        # The keyframe is always made, as the approval point, but only sent to models that accept it.
        if model.supports_first_frame:
            files["first_frame"] = ctx.selected_media("keyframe", target)
        for reference in reference_targets(ctx.project, shot)[: model.max_reference_images]:
            files[reference_file_name(reference)] = ctx.selected_media("reference_image", reference)
        return Plan(
            prompt=describe_shot(ctx.project, shot),
            params={
                "duration_seconds": clip_seconds(model, voice_seconds(ctx, target)),
                "aspect_ratio": aspect_ratio_for(model, ctx.project.aspect_ratio),
            },
            files=files,
        )

    def produce(self, ctx, target, plan):
        first_frame = plan.files.get("first_frame")
        references = [take for name, take in plan.files.items() if name != "first_frame"]
        request = VideoInput(
            prompt=plan.prompt,
            duration_seconds=plan.params["duration_seconds"],
            first_frame=ctx.read_media(first_frame) if first_frame else None,
            reference_images=tuple(ctx.read_media(take) for take in references),
            aspect_ratio=plan.params["aspect_ratio"],
        )
        return StepOutput(ctx.client(self, plan).generate(request))


_VIDEO_STEP = VideoStep()


def shot_seconds(ctx, scene: int, shot_id: str) -> int:
    """Length of a shot's clip: the shortest the chosen video model offers that fits the shot's spoken line."""
    return clip_seconds(ctx.model(_VIDEO_STEP), voice_seconds(ctx, Target.for_shot(scene, shot_id)))


def scene_seconds(ctx, scene: int) -> int:
    """Length of a scene: its shots' clips back to back."""
    return sum(shot_seconds(ctx, scene, shot.id) for shot in ctx.script().shots)


def voice_seconds(ctx, target: Target) -> float | None:
    """Length of the shot's selected voice take, or None when the shot has no spoken line."""
    take = ctx.selected_take("voice", target)
    return take.duration_seconds if take else None


def clip_seconds(model: Model, voice_seconds: float | None) -> int:
    """The shortest clip length the model offers that fits the spoken line."""
    if not model.clip_seconds:
        raise StepError(f"{model.id} has no clip lengths set (clip_seconds), so a clip length can't be chosen")
    needed = voice_seconds or 0
    for seconds in model.clip_seconds:
        if seconds >= needed:
            return seconds
    raise StepError(
        f"The line takes {needed:.1f}s but {model.id}'s longest clip is {model.clip_seconds[-1]}s; split the shot"
    )
