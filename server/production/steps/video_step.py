"""Animates each shot, starting from its keyframe, with a clip long enough for its spoken line and what comes before
it. When a line starts within its clip is left out of the video's request, so moving it never pays for a new video
unless the clip has to get longer. It's sent the shot's reference images too, unless it starts from a keyframe and
its model can't take both (supports_references_with_first_frame): the keyframe already shows them.

The kinds of sound the workflow makes with the picture (its line, sound effects, ambience, music) are described to the
model as the clip's soundtrack, which is kept; otherwise the clip is silent. A line it speaks is said in the speaker's
voice on the model's platform, when the model takes voices (max_voices) and the speaker has one there, and lasts as
long as its words take to say (it has no voice take to time it).
"""

from collections.abc import Sequence

from server.clients.payloads import SpokenLine, TimedSound, VideoInput, VideoSound
from server.clients.usage import Size
from server.constants.ai_platforms import Model, ModelType
from server.production.models import Shot
from server.production.steps.base_step import LeftOut, LineMaker, Plan, Step, StepError, StepOutput
from server.production.steps.formats import aspect_ratio_for
from server.production.steps.shot_prompt import (
    describe_video,
    left_out_references,
    reference_file_name,
    reference_targets,
    sent_references,
)
from server.production.target import Target
from server.production.timing import clip_seconds, estimated_line_seconds, line_dependencies, line_end

# The step whose still picture of a shot the video starts from, when the workflow makes one.
KEYFRAME = "keyframe"


class VideoStep(Step, LineMaker):
    NAME = "video"
    LABEL = "Video"
    MODEL_TYPE = ModelType.VIDEO
    SCOPE = "shot"
    EXTENSION = ".mp4"
    PICTURE = True
    MAKES = frozenset({"line", "effect", "ambience", "music"})
    REQUIRES = ("script", "reference_image")
    SENDS_REFERENCES = True

    def targets(self, ctx):
        return [Target.for_shot(ctx.current_scene.number, shot.assigned_id) for shot in ctx.shots()]

    def line_seconds(self, ctx, target):
        line = ctx.shot(target).line
        return estimated_line_seconds(line) if line else None

    def dependencies(self, ctx, target):
        # The clip is made long enough for the shot's line.
        dependencies = [("script", Target.for_scene(target.scene_number)), *line_dependencies(ctx, target)]
        if ctx.workflow.uses(KEYFRAME):
            dependencies.append((KEYFRAME, target))
        try:
            shot = ctx.shot(target)
        except StepError:
            return dependencies
        # Its own references, since the keyframe's model may take fewer.
        return dependencies + [("reference_image", reference) for reference in _references(ctx, self, shot)]

    def size(self, ctx, target):
        # Its plan needs the keyframe's and reference images' takes; the clip's length is known without them (from the
        # voice once it's made, from the script's plan before).
        shot = ctx.shot(target)
        model = ctx.model(self)
        references = _references(ctx, self, shot)
        return Size(
            chars=len(describe_video(ctx.project, shot, references)),
            seconds=clip_seconds(model, line_end(ctx, target), shot.seconds),
            images=len(references) + (model.supports_first_frame and ctx.workflow.uses(KEYFRAME)),
        )

    def plan(self, ctx, target):
        shot = ctx.shot(target)
        model = ctx.model(self)
        files = {}
        left_out = []
        # The keyframe, where the workflow makes one, is the approval point, but only sent to models that accept it.
        if ctx.workflow.uses(KEYFRAME):
            if model.supports_first_frame:
                files["first_frame"] = ctx.selected_media(KEYFRAME, target)
            else:
                left_out.append(LeftOut(KEYFRAME, target, "The model can't start from a first frame"))
        references = _references(ctx, self, shot)
        for reference in references:
            files[reference_file_name(reference)] = ctx.selected_media("reference_image", reference)
        params = {
            "duration_seconds": clip_seconds(model, line_end(ctx, target), shot.seconds),
            "aspect_ratio": aspect_ratio_for(model, ctx.project.aspect_ratio),
        }
        # Only where the workflow makes sound with the picture, so silent clips keep the plans they had.
        kinds = ctx.workflow.picture_sounds()
        if kinds:
            params["sound"] = _sound(ctx, shot, kinds, model)
        return Plan(
            prompt=describe_video(ctx.project, shot, references),
            params=params,
            files=files,
            left_out=left_out + _left_out_references(ctx, self, shot),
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
            sound=_video_sound(plan.params["sound"]) if "sound" in plan.params else None,
        )
        return StepOutput(ctx.client(self, plan).generate(request))


def _without_references(ctx, step: Step) -> bool:
    """Whether the clip starts from the shot's keyframe with a model that takes no reference images along with it."""
    model = ctx.model(step)
    return ctx.workflow.uses(KEYFRAME) and model.supports_first_frame and not model.supports_references_with_first_frame


def _references(ctx, step: Step, shot: Shot) -> list[Target]:
    """The reference images the clip is sent: none when it starts from a keyframe its model can't take them with
    (the keyframe already shows the shot's characters and place)."""
    return [] if _without_references(ctx, step) else sent_references(ctx, step, shot)


def _left_out_references(ctx, step: Step, shot: Shot) -> list[LeftOut]:
    if not _without_references(ctx, step):
        return left_out_references(ctx, step, shot)
    reason = "The model can't take reference images with a first frame"
    return [LeftOut("reference_image", target, reason) for target in reference_targets(ctx.project, shot)]


def _sound(ctx, shot: Shot, kinds: Sequence[str], model: Model) -> dict:
    """The clip's soundtrack as the plan holds it: the kinds of sound the workflow makes with the picture, as the
    script has them. Raises StepError for a model that makes no sound."""
    if not model.supports_sound:
        made = " and ".join(_KIND_NAMES[kind] for kind in kinds)
        raise StepError(
            f"{model} makes no sound, and this {ctx.workflow.names.project} makes its {made} with the video; choose a "
            "video model that makes sound, or have them made on their own"
        )
    script = ctx.script()
    sound: dict = {"lines": [], "effects": [], "ambience": "", "music": ""}
    if "line" in kinds and shot.line:
        sound["lines"].append({
            "speaker": _speaker(ctx, shot),
            "text": shot.line,
            "start_seconds": shot.line_start_seconds,
            "on_screen": shot.line_kind == "dialogue",
            "voice": _voice(ctx, shot, model),
        })
    if "effect" in kinds:
        sound["effects"] = [
            {
                "description": _described(ctx, effect.description, effect.track),
                "start_seconds": effect.start_seconds,
                "duration_seconds": effect.duration_seconds,
            }
            for effect in shot.sounds
        ]
    if "ambience" in kinds and script.ambience.needed:
        sound["ambience"] = _described(ctx, script.ambience.description, script.ambience.track)
    if "music" in kinds and script.music.needed:
        sound["music"] = _described(ctx, script.music.description, script.music.track)
    return sound


_KIND_NAMES = {"line": "lines", "effect": "sound effects", "ambience": "ambience", "music": "music"}


def _speaker(ctx, shot: Shot) -> str:
    """Who says the shot's line, as the prompt names them."""
    if shot.speaker is None:
        return "A narrator"
    character = ctx.project.character(shot.speaker)
    return character.name if character else shot.speaker


def _voice(ctx, shot: Shot, model: Model) -> str | None:
    """The speaker's voice on the model's platform, for a model that takes voices; None leaves it to the model."""
    if not model.max_voices:
        return None
    if shot.speaker is None:
        return ctx.project.narrator_voices.get(model.platform)
    character = ctx.project.character(shot.speaker)
    return character.voices.get(model.platform) if character else None


def _described(ctx, description: str, track_id: str | None) -> str:
    """A sound as the video model is told it: the script's description, or for one of the project's tracks (which a
    video model can't play as it is), the track's description or name."""
    if description.strip() or track_id is None:
        return description
    track = ctx.project.track(track_id)
    return (track.description or track.name) if track else description


def _video_sound(sound: dict) -> VideoSound:
    return VideoSound(
        lines=tuple(SpokenLine(**line) for line in sound["lines"]),
        effects=tuple(TimedSound(**effect) for effect in sound["effects"]),
        ambience=sound["ambience"],
        music=sound["music"],
    )


