"""Animates each shot, starting from its keyframe (where it has one) and ending on its end frame (where it has one),
with a clip long enough for its spoken line and what comes before it. When a line starts within its clip is left out
of the video's request, so moving it never pays for a new video unless the clip has to get longer. It's sent the
shot's reference images too, unless it starts from a keyframe and its model can't take both
(supports_references_with_first_frame), or it ends on an end frame: the stills already show them.

The kinds of sound the workflow makes with the picture (its line, sound effects, ambience, music) are described to the
model as the clip's soundtrack, which is kept; otherwise the clip is silent. A line it speaks is said in the speaker's
voice on the model's platform, when the model takes voices (max_voices) and the speaker has one there, and lasts as
long as its words take to say (it has no voice take to time it).

A take can be changed by describing the change, for a model that changes videos (max_change_seconds): it's given the
clip with the words and any reference images, and makes it again with the change, as long as it was. The change keeps
the clip's soundtrack where the workflow makes sound with the picture, and stays silent otherwise.
"""

import math
from collections.abc import Sequence
from dataclasses import replace

from server.clients.payloads import ImageInput, SpokenLine, TimedSound, VideoInput, VideoSound
from server.clients.usage import Size
from server.clients.video_files import video_length
from server.constants.ai_platforms import Model, ModelType
from server.production.models import Shot, Take
from server.production.steps.base_step import LeftOut, LineMaker, Plan, Step, StepError, StepOutput, change_prompt
from server.production.steps.formats import aspect_ratio_for
from server.production.steps.shot_prompt import (
    END_FRAME,
    KEYFRAME,
    bible_references,
    describe_video,
    has_end_frame,
    has_keyframe,
    left_out_references,
    matched_keyframe,
    picture_dependency,
    picture_input,
    reference_file_name,
    reference_targets,
)
from server.production.steps.staged import pictured_from_staging
from server.production.target import Target
from server.production.timing import clip_seconds, estimated_line_seconds, line_dependencies, line_end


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
        try:
            shot = ctx.shot(target)
        except StepError:
            return dependencies
        if has_keyframe(ctx, shot):
            dependencies.append((KEYFRAME, target))
        if has_end_frame(ctx, shot):
            dependencies.append((END_FRAME, target))
        # Its own references, since the keyframe's model may take fewer.
        return dependencies + [picture_dependency(reference) for reference in self.references(ctx, shot)]

    def references(self, ctx, shot):
        """The bible's reference images, then the keyframe of the shot it matches if there's room, as its keyframe
        gets them, so the clip keeps that shot's place and look too; none when its model can't take them with its
        stills."""
        if _without_references(ctx, self, shot):
            return []
        bible = bible_references(ctx, self, shot)
        return bible + matched_keyframe(ctx, shot)[: ctx.model(self).max_reference_images - len(bible)]

    def size(self, ctx, target):
        # Its plan needs the stills' and reference images' takes; the clip's length is known without them (from the
        # voice once it's made, from the script's plan before).
        shot = ctx.shot(target)
        model = ctx.model(self)
        references = self.references(ctx, shot)
        first, last = _sends_first(ctx, self, shot), _sends_last(ctx, self, shot)
        return Size(
            chars=len(_prompt(ctx, self, shot, references)),
            seconds=clip_seconds(model, line_end(ctx, target), shot.seconds),
            images=len(references) + first + last,
        )

    def plan(self, ctx, target):
        shot = ctx.shot(target)
        model = ctx.model(self)
        files = {}
        left_out = []
        # The keyframe, where the shot has one, is the approval point, but only sent to models that accept it; so is
        # the end frame, which a model takes only after a first frame.
        if has_keyframe(ctx, shot):
            if _sends_first(ctx, self, shot):
                files["first_frame"] = ctx.selected_media(KEYFRAME, target)
            else:
                left_out.append(LeftOut(KEYFRAME, target, "The model can't start from a first frame"))
        if has_end_frame(ctx, shot):
            if _sends_last(ctx, self, shot):
                files["last_frame"] = ctx.selected_media(END_FRAME, target)
            else:
                left_out.append(LeftOut(END_FRAME, target, "The model can't end on a last frame"))
        references = self.references(ctx, shot)
        for reference in references:
            files[reference_file_name(reference)] = picture_input(ctx, reference)
        params = {
            "duration_seconds": clip_seconds(model, line_end(ctx, target), shot.seconds),
            "aspect_ratio": aspect_ratio_for(model, ctx.project.aspect_ratio),
        }
        # Only where the workflow makes sound with the picture, so silent clips keep the plans they had.
        kinds = ctx.workflow.picture_sounds()
        if kinds:
            params["sound"] = _sound(ctx, shot, kinds, model)
        return Plan(
            prompt=_prompt(ctx, self, shot, references),
            params=params,
            files=files,
            left_out=left_out + _left_out_references(ctx, self, shot),
        )

    def older_plans(self, ctx, target, plan):
        # Until 2027-01-02, a clip that starts from a keyframe was told what the shot's characters and props look like
        # too; and until 2026-12-31, one whose keyframe comes from the staging, the script's opening frame as well.
        shot = ctx.shot(target)
        references, ends = self.references(ctx, shot), has_end_frame(ctx, shot)
        told = {
            describe_video(ctx.project, shot, references, ends=ends, opens=opens)
            for opens in (_opens(ctx, self, shot), True)
        }
        return [replace(plan, prompt=prompt) for prompt in sorted(told - {plan.prompt})]

    def produce(self, ctx, target, plan):
        first_frame, last_frame = plan.files.get("first_frame"), plan.files.get("last_frame")
        references = [file.take for name, file in plan.files.items() if name not in _FRAMES]
        request = VideoInput(
            prompt=plan.prompt,
            duration_seconds=plan.params["duration_seconds"],
            first_frame=ctx.read_media(first_frame.take) if first_frame else None,
            last_frame=ctx.read_media(last_frame.take) if last_frame else None,
            reference_images=tuple(ctx.read_media(take) for take in references),
            aspect_ratio=plan.params["aspect_ratio"],
            sound=_video_sound(plan.params["sound"]) if "sound" in plan.params else None,
        )
        return StepOutput(ctx.client(self, plan).generate(request))

    @property
    def changeable(self):
        return True

    def change_refusal(self, ctx, model, source):
        if model.max_change_seconds < 1:
            return f"{model} can't change a video; choose a video model that changes videos"
        seconds = _clip_length(ctx, source)
        if seconds is None:
            return f"Take {source.number}'s video can't be read"
        if seconds > model.max_change_seconds + _CHANGE_LENGTH_SLACK:
            return (
                f"Take {source.number} runs {seconds:.1f} s, and {model} changes videos of up to "
                f"{model.max_change_seconds} s"
            )
        return None

    def max_change_references(self, model):
        return model.max_reference_images

    def change_request(
        self, ctx, plan: Plan, source: Take, references: list[tuple[str, Take]], change: str
    ) -> ImageInput | VideoInput:
        seconds = _clip_length(ctx, source) or plan.params["duration_seconds"]
        return VideoInput(
            prompt=change_prompt(change, "video", [name for name, _ in references]),
            duration_seconds=_changed_seconds(seconds),
            video=ctx.read_media(source),
            reference_images=tuple(ctx.read_media(take) for _, take in references),
            aspect_ratio=plan.params["aspect_ratio"],
            # The soundtrack is kept where the workflow makes sound with the picture; the change describes none.
            sound=_video_sound(plan.params["sound"]) if "sound" in plan.params else None,
        )


    def change_size(self, ctx, target, take):
        seconds = _clip_length(ctx, take)
        if seconds is None:
            raise StepError(f"Take {take.number}'s video can't be read")
        return Size(chars=len(change_prompt("", "video", [])), seconds=_changed_seconds(seconds))


# A clip within this of a model's longest change counts as that long, since models make whole seconds give or take a
# frame (as timing reads a clip's length).
_CHANGE_LENGTH_SLACK = 0.15


def _changed_seconds(seconds: float) -> int:
    """How long a clip of this length is made again, in whole seconds."""
    return max(1, math.ceil(seconds - _CHANGE_LENGTH_SLACK))


def _clip_length(ctx, take: Take) -> float | None:
    """How long a take's clip plays, in seconds, or None when its file can't be read."""
    length = video_length(ctx.media_path(take))
    return None if length is None else length[0]


# The plan's files that are the clip's stills, not reference images.
_FRAMES = ("first_frame", "last_frame")


def _prompt(ctx, step: Step, shot: Shot, references: list[Target]) -> str:
    """The clip's prompt. One that starts from a keyframe isn't told what the shot's characters and props look like:
    the keyframe shows them, and a description of one that it doesn't show can make the model add it."""
    return describe_video(
        ctx.project, shot, references, ends=has_end_frame(ctx, shot), opens=_opens(ctx, step, shot),
        described=not _sends_first(ctx, step, shot),
    )


def _opens(ctx, step: Step, shot: Shot) -> bool:
    """Whether the clip is told the script's opening frame. Not one that starts from a keyframe that comes from the
    staging: the keyframe shows where everyone is, the script's words can say otherwise, and a video model follows words
    over its first frame."""
    return not (_sends_first(ctx, step, shot) and pictured_from_staging(ctx, shot))


def _sends_first(ctx, step: Step, shot: Shot) -> bool:
    """Whether the clip is sent the shot's keyframe to start from."""
    return has_keyframe(ctx, shot) and ctx.model(step).supports_first_frame


def _sends_last(ctx, step: Step, shot: Shot) -> bool:
    """Whether the clip is sent the shot's end frame to end on: only after its keyframe, to a model that takes both."""
    return has_end_frame(ctx, shot) and _sends_first(ctx, step, shot) and ctx.model(step).supports_last_frame


def _without_references(ctx, step: Step, shot: Shot) -> str | None:
    """Why the clip is sent no reference images, or None: it ends on an end frame (no model is known to take both),
    or starts from a keyframe with a model that takes none along with it. The stills already show the shot's
    characters and place."""
    if _sends_last(ctx, step, shot):
        return "The model can't take reference images with a last frame"
    if _sends_first(ctx, step, shot) and not ctx.model(step).supports_references_with_first_frame:
        return "The model can't take reference images with a first frame"
    return None


def _left_out_references(ctx, step: Step, shot: Shot) -> list[LeftOut]:
    wanted = reference_targets(ctx.project, shot) + matched_keyframe(ctx, shot)
    reason = _without_references(ctx, step, shot)
    if reason is None:
        return left_out_references(ctx, step, shot, wanted)
    return [LeftOut(picture_dependency(target)[0], target, reason) for target in wanted]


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
            # Only when there's one, so clips of lines without one keep the plans they had.
            **({"delivery": shot.delivery} if shot.delivery else {}),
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


