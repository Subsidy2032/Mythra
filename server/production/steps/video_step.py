"""Animates each shot, starting from its keyframe, with a clip long enough for its spoken line."""

from dataclasses import dataclass

from server.clients.payloads import VideoInput
from server.constants.ai_platforms import Model, ModelType
from server.production.models import Shot, SoundEffect
from server.production.steps.base_step import LeftOut, Plan, Step, StepError, StepOutput
from server.production.steps.formats import aspect_ratio_for
from server.production.steps.shot_prompt import (
    describe_shot,
    left_out_references,
    reference_file_name,
    sent_references,
)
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
        dependencies = [("voice", target), ("keyframe", target)]
        try:
            shot = ctx.shot(target)
        except StepError:
            return dependencies
        # Its own references, since the keyframe's model may take fewer.
        return dependencies + [("reference_image", reference) for reference in sent_references(ctx, self, shot)]

    def plan(self, ctx, target):
        shot = ctx.shot(target)
        model = ctx.model(self)
        files = {}
        left_out = []
        # The keyframe is always made, as the approval point, but only sent to models that accept it.
        if model.supports_first_frame:
            files["first_frame"] = ctx.selected_media("keyframe", target)
        else:
            left_out.append(LeftOut("keyframe", target, "The model can't start from a first frame"))
        references = sent_references(ctx, self, shot)
        for reference in references:
            files[reference_file_name(reference)] = ctx.selected_media("reference_image", reference)
        return Plan(
            prompt=describe_shot(ctx.project, shot, references),
            params={
                "duration_seconds": clip_seconds(model, voice_seconds(ctx, target), shot.seconds),
                "aspect_ratio": aspect_ratio_for(model, ctx.project.aspect_ratio),
            },
            files=files,
            left_out=left_out + left_out_references(ctx, self, shot),
        )

    def produce(self, ctx, target, plan):
        first_frame = plan.files.get("first_frame")
        references = [file.take for name, file in plan.files.items() if name != "first_frame"]
        request = VideoInput(
            prompt=plan.prompt,
            duration_seconds=plan.params["duration_seconds"],
            first_frame=ctx.read_media(first_frame.take) if first_frame else None,
            reference_images=tuple(ctx.read_media(take) for take in references),
            aspect_ratio=plan.params["aspect_ratio"],
        )
        return StepOutput(ctx.client(self, plan).generate(request))


_VIDEO_STEP = VideoStep()


def shot_seconds(ctx, scene: int, shot_id: str) -> int:
    """Length of a shot's clip: the shortest the chosen video model offers that fits the shot's spoken line and the
    length its script plans."""
    target = Target.for_shot(scene, shot_id)
    return clip_seconds(ctx.model(_VIDEO_STEP), voice_seconds(ctx, target), ctx.shot(target).seconds)


def scene_seconds(ctx, scene: int) -> int:
    """Length of a scene: its shots' clips back to back."""
    return sum(shot_seconds(ctx, scene, shot.id) for shot in ctx.script().shots)


@dataclass(frozen=True)
class ShotTime:
    shot: Shot
    # When the shot's clip starts in the scene, and how long it lasts.
    start: float
    seconds: int


def shot_timeline(ctx, scene: int) -> list[ShotTime]:
    """Each shot of the scene with its clip's place in it: each starts where the previous shot's clip ends."""
    timeline = []
    start = 0.0
    for shot in ctx.script().shots:
        seconds = shot_seconds(ctx, scene, shot.assigned_id)
        timeline.append(ShotTime(shot, start, seconds))
        start += seconds
    return timeline


def check_effect_fits(effect: SoundEffect, shot: Shot, clip: int) -> None:
    """Raise StepError when the effect starts after the shot's clip has ended."""
    if effect.start_seconds >= clip:
        raise StepError(
            f"{effect.id} starts at {effect.start_seconds:g}s but {shot.id}'s clip is {clip}s; "
            "move it or shorten the shot"
        )


def voice_seconds(ctx, target: Target) -> float | None:
    """Length of the shot's selected voice take, or None when the shot has no spoken line."""
    take = ctx.selected_take("voice", target)
    return take.duration_seconds if take else None


def clip_seconds(model: Model, voice_seconds: float | None, planned_seconds: float | None = None) -> int:
    """The shortest clip length the model offers that fits the spoken line and the planned length. A planned length
    beyond the model's longest clip gets the longest; a line can't be cut short, so one too long for it fails."""
    if not model.clip_seconds:
        raise StepError(f"{model.id} has no clip lengths set (clip_seconds), so a clip length can't be chosen")
    planned = min(planned_seconds or 0, model.clip_seconds[-1])
    needed = max(voice_seconds or 0, planned)
    for seconds in model.clip_seconds:
        if seconds >= needed:
            return seconds
    raise StepError(
        f"The line takes {needed:.1f}s but {model.id}'s longest clip is {model.clip_seconds[-1]}s; split the shot"
    )
