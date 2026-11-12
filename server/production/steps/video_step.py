"""Animates each shot, starting from its keyframe, with a clip long enough for its spoken line and what comes before
it. When a line starts within its clip is left out of the video's request, so moving it never pays for a new video
unless the clip has to get longer."""

from dataclasses import dataclass

from server.clients.payloads import VideoInput
from server.constants.ai_platforms import Model, ModelType
from server.production.models import Cut, Edge, Shot, SoundEffect
from server.production.steps.base_step import LeftOut, Plan, Step, StepError, StepOutput
from server.production.steps.formats import aspect_ratio_for
from server.production.steps.shot_prompt import (
    describe_video,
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
            prompt=describe_video(ctx.project, shot, references),
            params={
                "duration_seconds": clip_seconds(model, line_end(ctx, target), shot.seconds),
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
    return clip_seconds(ctx.model(_VIDEO_STEP), line_end(ctx, target), ctx.shot(target).seconds)


def clips_seconds(ctx, scene: int) -> int:
    """The scene's shots' clips back to back: how long its music and ambience are made, so editing how the shots are put
    together never changes what a model makes."""
    return sum(shot_seconds(ctx, scene, shot.id) for shot in ctx.script().shots)


@dataclass(frozen=True)
class ShotTime:
    shot: Shot
    # When the shot's clip starts in the scene, and how long it lasts.
    start: float
    seconds: int
    # How it begins after the shot before it; None for the first shot.
    cut: Cut | None

    @property
    def end(self) -> float:
        return self.start + self.seconds


@dataclass(frozen=True)
class SceneTimeline:
    """Where each shot's clip plays in the scene, with its transitions, and the black before and after it."""

    shots: list[ShotTime]
    opening: Edge
    ending: Edge

    @property
    def picture_start(self) -> float:
        return self.opening.black_seconds

    @property
    def picture_end(self) -> float:
        return self.shots[-1].end if self.shots else self.picture_start

    @property
    def seconds(self) -> float:
        """How long the whole scene runs, black included."""
        return self.picture_end + self.ending.black_seconds

    def cut_after(self, index: int) -> Cut | None:
        """How the shot at index ends into the next one; None for the last shot."""
        return self.shots[index + 1].cut if index + 1 < len(self.shots) else None


def scene_timeline(ctx, scene: int) -> SceneTimeline:
    """Each shot of the scene with its clip's place in it: after the black held before the scene, each starts where the
    previous shot's clip ends, or that much earlier when it dissolves in. Raises StepError when a transition can't fit:
    one takes at most half of each shot it touches, and a dissolve can't run over the line of the shot it leaves."""
    editing = ctx.current_scene.editing
    timeline: list[ShotTime] = []
    start = editing.opening.black_seconds
    for shot in ctx.script().shots:
        seconds = shot_seconds(ctx, scene, shot.assigned_id)
        cut = None
        if timeline:
            before = timeline[-1]
            cut = editing.cuts.get(shot.assigned_id, Cut(kind="cut"))
            _check_cut(ctx, scene, before, shot, seconds, cut)
            if cut.kind == "dissolve":
                start -= cut.seconds
        timeline.append(ShotTime(shot, start, seconds, cut))
        start += seconds
    if timeline:
        _check_fade(editing.opening, "fade in", timeline[0])
        _check_fade(editing.ending, "fade out", timeline[-1])
    return SceneTimeline(timeline, editing.opening, editing.ending)


def _check_cut(ctx, scene: int, before: ShotTime, shot: Shot, seconds: int, cut: Cut) -> None:
    # A fade through black spends half its length on each shot; a dissolve its whole length on both.
    if cut.kind == "cut":
        return
    used = cut.seconds if cut.kind == "dissolve" else cut.seconds / 2
    name = "dissolve" if cut.kind == "dissolve" else "fade through black"
    for other, other_seconds in ((before.shot, before.seconds), (shot, seconds)):
        if used > other_seconds / 2:
            raise StepError(
                f"The {name} into {shot.id} is {cut.seconds:g}s, but a transition can take at most half of a shot, "
                f"and {other.id}'s clip is {other_seconds}s"
            )
    line = line_end(ctx, Target.for_shot(scene, before.shot.assigned_id))
    if cut.kind == "dissolve" and line is not None and line > before.seconds - cut.seconds:
        raise StepError(
            f"The dissolve into {shot.id} would start before {before.shot.id}'s line ends; shorten the dissolve to "
            f"{max(before.seconds - line, 0):.1f}s or less, or the line"
        )


def _check_fade(edge: Edge, name: str, time: ShotTime) -> None:
    if edge.fade_seconds > time.seconds / 2:
        raise StepError(
            f"The scene's {name} is {edge.fade_seconds:g}s, but a fade can take at most half of a shot, and "
            f"{time.shot.id}'s clip is {time.seconds}s"
        )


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


def line_end(ctx, target: Target) -> float | None:
    """How far into the shot its spoken line ends, or None when the shot has no spoken line."""
    seconds = voice_seconds(ctx, target)
    return None if seconds is None else ctx.shot(target).line_start_seconds + seconds


def clip_seconds(model: Model, line_end: float | None, planned_seconds: float | None = None) -> int:
    """The shortest clip length the model offers that fits the spoken line, up to where it ends, and the planned
    length. A planned length beyond the model's longest clip gets the longest; a line can't be cut short, so one too
    long for it fails."""
    if not model.clip_seconds:
        raise StepError(f"{model.id} has no clip lengths set (clip_seconds), so a clip length can't be chosen")
    planned = min(planned_seconds or 0, model.clip_seconds[-1])
    needed = max(line_end or 0, planned)
    for seconds in model.clip_seconds:
        if seconds >= needed:
            return seconds
    raise StepError(
        f"The line needs a {needed:.1f}s clip but {model.id}'s longest clip is {model.clip_seconds[-1]}s; "
        "split the shot"
    )
