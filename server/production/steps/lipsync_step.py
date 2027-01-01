"""Matches the speaker's mouth to the voice in dialogue shots; narration doesn't need it.

Models can't tell who speaks when a shot shows more than one face, so the step finds the speaker in every frame of the
video (server/production/speaker_faces.py) and points the model at their face in each: by their reference images,
against those of the other characters in the shot. A point on the first frame wouldn't do: the speaker's face may be
too small there for the model to follow, and the clip may cut to a closer shot of them. Frames where the speaker isn't
found, or their face is smaller than the model can follow (its min_face_pixels), are left as they are.

The user can mark the speaker's face instead (the speaker setting), on the shot's keyframe, which is the video's first
frame; a shot without a keyframe (where the workflow makes them optional) is marked on its video's first frame, once
the video is made. The face under the mark is then the speaker's, and the rest of the clip is searched for it. A mark
on a face the step can't find (a drawn face the detector misses) is sent to the model as the point it is.
A shot whose speaker's mouth isn't seen (a voice off screen, a speaker turned away) has nothing to sync, so the user
can turn lip sync off for it (the needed setting), and its video is used as it is.

A line that starts later in the shot reaches the model with silence before it, so the mouth moves when the line is
heard; the video's frames, and so where the speaker is in them, don't change.
"""

from collections.abc import Iterable
from dataclasses import dataclass, replace

from pydantic import Field, SerializerFunctionWrapHandler, model_serializer, model_validator

from server.clients.payloads import LipSyncInput
from server.clients.usage import Size
from server.constants.ai_platforms import ModelType
from server.production import speaker_faces
from server.production.audio import with_silence_before
from server.production.models import Project, Record, Shot, required
from server.production.speaker_faces import Box
from server.production.steps.base_step import InputFile, Plan, Step, StepError, StepOutput
from server.production.steps.keyframe_step import KeyframeStep
from server.production.steps.shot_prompt import (
    has_keyframe,
    picture_dependency,
    picture_input,
    reference_file_name,
    reference_targets,
)
from server.production.target import Action, Target
from server.production.timing import line_start, shot_seconds, take_edit
from server.production.uploads import read_sound


class SpeakerMark(Record):
    """Where the speaker's face is in a shot, marked on its keyframe so lip sync moves that face's mouth: fractions of
    the image's width and height from its top left, and the take it was marked on: the keyframe's, or for a shot
    without one, the video's (on its first frame)."""

    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    keyframe: int | None = None
    video: int | None = None

    @model_validator(mode="after")
    def _one_take(self) -> "SpeakerMark":
        if (self.keyframe is None) == (self.video is None):
            raise ValueError("A speaker is marked on a keyframe take or a video take, one of them")
        return self

    @model_serializer(mode="wrap")
    def _without_the_other(self, handler: SerializerFunctionWrapHandler) -> dict:
        # Saved with only the take it's on, as marks were before they could be on a video.
        return {key: value for key, value in handler(self).items() if key in ("x", "y") or value is not None}

    @property
    def take(self) -> int:
        """The take it was marked on, of the keyframe or of the video."""
        return required(self.keyframe if self.keyframe is not None else self.video, "A mark is on a take")


class LipSyncSettings(Record):
    # The speaker's face, when the user marks it; else the step finds them by their reference images.
    speaker: SpeakerMark | None = None
    # Off for a shot whose speaker's mouth isn't seen; the speaker stays marked for when it's turned back on.
    needed: bool = True


class LipSyncStep(Step):
    NAME = "lipsync"
    LABEL = "Lip sync"
    MODEL_TYPE = ModelType.LIPSYNC
    SCOPE = "shot"
    EXTENSION = ".mp4"
    REQUIRES = ("keyframe", "video")
    SETTINGS = LipSyncSettings

    def targets(self, ctx):
        return [Target.for_shot(ctx.current_scene.number, shot.assigned_id) for shot in ctx.shots()]

    def check_workflow(self, workflow):
        if workflow.made_alone("line") is None:
            return "it matches mouths to lines made on their own, and this workflow has none"
        if not workflow.script.dialogue:
            return "it matches mouths to dialogue, and this workflow's lines are all voice-over"
        return None

    def dependencies(self, ctx, target):
        made_from = [(ctx.workflow.picture.NAME, target), (_voice(ctx).NAME, target)]
        return made_from + [picture_dependency(reference) for reference in _looked_for(ctx, target)]

    def affected_by(self, ctx, target):
        # The script says when its line starts and who speaks it, which can change without the video or the voice. A
        # speaker marked on the keyframe take in use (the video's is a dependency already) is asked for again when
        # another one is chosen (needs()).
        script = ("script", Target(scene=target.scene))
        return [*self.dependencies(ctx, target), script, (KeyframeStep.NAME, target)]

    def asks_again(self, ctx, target, changed):
        # A found speaker is found again on the new picture; a marked one has to be marked on it.
        if _settings(ctx, target).speaker is None or _skip_reason(ctx, target) is not None:
            return None
        step, picture = _marked_on(ctx, target)
        if Action(step, target) not in changed:
            return None
        return f"The speaker's face has to be marked again on the new {_where(picture)}."

    def check_settings(self, ctx, target, settings):
        assert isinstance(settings, LipSyncSettings)
        # A mark already set stays, though the picture changed since (needs() asks for it again).
        if settings.speaker is None or settings.speaker == _settings(ctx, target).speaker:
            return
        step, picture = _marked_on(ctx, target)
        take = ctx.selected_take(step, target)
        if take is None:
            raise StepError(f"{ctx.describe(target)} has no {picture} to mark the speaker on yet")
        marked = settings.speaker.keyframe if step == KeyframeStep.NAME else settings.speaker.video
        if take.number != marked:
            raise ValueError(f"{picture.capitalize()} take {take.number} is in use; mark the speaker on that one")

    def needs(self, ctx, target):
        settings = _settings(ctx, target)
        shot = ctx.shot(target)
        if not _spoken(shot) or not settings.needed:
            return None
        step, picture = _marked_on(ctx, target)
        mark = settings.speaker
        if mark is None:
            # Found by their reference images, unless there's no saying who they are.
            if _speaker_name(ctx.project, shot) is None:
                return f"Mark the speaker's face on the {_where(picture)}"
            return None
        marked = mark.keyframe if step == KeyframeStep.NAME else mark.video
        take = ctx.selected_take(step, target)
        if marked is None:
            return (
                f"The speaker's face was marked on another picture; mark it on the {_where(picture)}, or clear the "
                "mark to have lip sync find them"
            )
        if take is not None and take.number != marked:
            return (
                f"The speaker's face was marked on {picture} take {marked}, and take {take.number} is in use; mark it "
                "again, or clear the mark to have lip sync find them"
            )
        return None

    def size(self, ctx, target):
        # Its plan needs the video's and voice's takes; the lip-synced clip is as long as the shot's.
        if _skip_reason(ctx, target) is not None:
            return None
        return Size(seconds=shot_seconds(ctx, target.scene_number, ctx.shot(target).assigned_id))

    def plan(self, ctx, target):
        skip = _skip_reason(ctx, target)
        if skip is not None:
            return Plan(skip_reason=skip)
        settings = _settings(ctx, target)
        mark = settings.speaker
        video = ctx.selected_media(ctx.workflow.picture.NAME, target)
        # Where the line is heard against the video it's made from: as that take's edit moves it, or as the script
        # plans it.
        shot = ctx.shot(target)
        start = line_start(shot, take_edit(ctx, shot, video.take.number))
        # A marked speaker is pointed at; one found is looked for by the reference images of the characters in the
        # shot, and who speaks.
        speaker = {"speaker": [mark.x, mark.y]} if mark is not None else {"speaker_id": shot.speaker}
        return Plan(
            params={**speaker, "line_start_seconds": start},
            files={
                "video": video,
                "audio": ctx.selected_media(_voice(ctx).NAME, target),
                **{reference_file_name(each): picture_input(ctx, each) for each in _looked_for(ctx, target)},
            },
        )

    def older_plans(self, ctx, target, plan):
        older = []
        # Lines could start later in the shot from 2026-11-08; until 2026-12-09, one that starts with the shot left
        # line_start_seconds out.
        if plan.params.get("line_start_seconds") == 0:
            plan = _without_params(plan, "line_start_seconds")
            older.append(plan)
        # Until 2026-12-09, an unmarked speaker wasn't looked for: the take was made from the video and the line alone.
        if "speaker_id" in plan.params:
            plan = _without_params(plan, "speaker_id")
            alone = {key: file for key, file in plan.files.items() if key in ("video", "audio")}
            older.append(replace(plan, files=alone))
        return older

    def produce(self, ctx, target, plan):
        audio = ctx.read_media(plan.files["audio"].take)
        try:
            # Before anything is paid for: a voice saved before uploads were decoded can be damaged, or empty.
            read_sound(audio)
        except ValueError as error:
            raise StepError(
                f"{ctx.describe(target)}'s voice can't be lip-synced: it's damaged, or there's no sound in it. Make or "
                "upload another take of the voice, and run lip sync again"
            ) from error
        if line_start := plan.params.get("line_start_seconds"):
            audio = with_silence_before(audio, line_start)
        video = ctx.read_media(plan.files["video"].take)
        mark = plan.params.get("speaker")
        shot = ctx.shot(target)
        name = _speaker_name(ctx.project, shot) or "The speaker"
        _, picture = _marked_on(ctx, target)
        speaker, others = _images_of(ctx, shot, plan.files.values())
        try:
            found = speaker_faces.find_speaker(
                video, speaker, others, mark=None if mark is None else (mark[0], mark[1])
            )
        except speaker_faces.NoReferenceFace as error:
            raise StepError(
                f"No face was found in {name}'s reference image to look for in the video. Mark their face on the "
                f"{_where(picture)}"
            ) from error
        if found is None:
            # A mark on a face the detector misses is still the face the user meant.
            point = required(mark, "Only a mark can fall on no face")
            request = LipSyncInput(video=video, audio=audio, speaker=(point[0], point[1]))
            return StepOutput(ctx.client(self, plan).generate(request))
        boxes = found.boxes
        followed = _followable(boxes, ctx.model(self).min_face_pixels)
        if not any(followed):
            if any(boxes):
                raise StepError(
                    f"{name}'s face is too small in the video for the lip sync model to follow (it needs a face at "
                    f"least {ctx.model(self).min_face_pixels} pixels wide and tall). Make a video that shows them "
                    "closer, or turn lip sync off for this shot"
                )
            raise StepError(
                f"{name}'s face wasn't found in the video. Mark it on the {_where(picture)}, or turn lip sync off "
                "for this shot if their mouth isn't seen"
            )
        request = LipSyncInput(video=video, audio=audio, speaker_boxes=tuple(followed))
        return StepOutput(ctx.client(self, plan).generate(request))


@dataclass(frozen=True)
class FoundSpeaker:
    """Where lip sync finds the speaker on the picture they'd be marked on (the keyframe in use, or the video's first
    frame), before it runs, for the user to check: their name; the picture (keyframe or video) and its take; the face's
    box as fractions of the picture's width and height (left, top, width, height), or None with why it isn't found."""

    speaker: str | None
    picture: str
    take: int | None
    box: tuple[float, float, float, float] | None
    message: str | None


def find_speaker(ctx, target: Target) -> FoundSpeaker:
    """Where lip sync finds the shot's speaker on its keyframe in use (or its video's first frame), by their reference
    images against those of the other characters in the shot, as it does in each frame of the video."""
    shot = ctx.shot(target)
    name = _speaker_name(ctx.project, shot)
    step, picture = _marked_on(ctx, target)
    take = ctx.selected_take(step, target)

    def not_found(message: str) -> FoundSpeaker:
        return FoundSpeaker(name, picture, None if take is None else take.number, None, message)

    skip = _skip_reason(ctx, target)
    if skip is not None:
        return not_found(skip)
    if name is None:
        return not_found("The shot's line has no speaker to look for")
    if take is None:
        return not_found(f"The shot has no {picture} yet")
    files = []
    for reference in _looked_for(ctx, target, marked_too=True):
        reference_take = ctx.selected_take("reference_image", reference)
        if reference_take is None:
            if reference.asset_id == shot.speaker:
                return not_found(f"{name}'s reference image isn't made yet")
            continue
        files.append(InputFile("reference_image", reference, reference_take))
    speaker, others = _images_of(ctx, shot, files)
    try:
        found = speaker_faces.find_speaker(ctx.read_media(take), speaker, others, video=picture == "video", frames=1)
    except speaker_faces.NoReferenceFace:
        return not_found(f"No face was found in {name}'s reference image")
    box = found.boxes[0] if found is not None and found.boxes else None
    if found is None or box is None:
        return not_found(f"No face on the {_where(picture)} looks like {name}'s reference image")
    left, top, right, bottom = box
    width, height = found.width, found.height
    return FoundSpeaker(name, picture, take.number,
                        (left / width, top / height, (right - left) / width, (bottom - top) / height), None)


def _looked_for(ctx, target: Target, *, marked_too: bool = False) -> list[Target]:
    """The reference images the speaker is found by when they aren't marked (marked_too: even when they are): those of
    the characters in the shot, the speaker's first. None for a shot whose lip sync doesn't run, or with no saying who
    speaks."""
    try:
        shot = ctx.shot(target)
    except StepError:
        return []
    if _skip_reason(ctx, target) is not None or _speaker_name(ctx.project, shot) is None:
        return []
    if not marked_too and _settings(ctx, target).speaker is not None:
        return []
    speaker = required(shot.speaker, "A named speaker has an ID")
    characters = [each for each in reference_targets(ctx.project, shot) if each.asset_kind == "character"]
    if not any(each.asset_id == speaker for each in characters):
        # A speaker heard from off the picture is still looked for, in case they're seen after all.
        characters.insert(0, Target.for_asset("character", speaker))
    return sorted(characters, key=lambda each: each.asset_id != speaker)


def _images_of(ctx, shot: Shot, files: Iterable[InputFile]) -> tuple[list[bytes], list[list[bytes]]]:
    """The speaker's reference images among files, and each other character's."""
    by_character: dict[str, list[bytes]] = {}
    for file in files:
        if file.step == "reference_image":
            by_character.setdefault(file.target.asset_ref[1], []).append(ctx.read_media(file.take))
    speaker = by_character.pop(shot.speaker or "", [])
    return speaker, list(by_character.values())


def _without_params(plan: Plan, *names: str) -> Plan:
    return replace(plan, params={key: value for key, value in plan.params.items() if key not in names})


def _followable(boxes: list[Box | None], min_pixels: int) -> list[Box | None]:
    """The boxes, without those of faces smaller than the model can follow."""
    return [
        box if box is not None and box[2] - box[0] >= min_pixels and box[3] - box[1] >= min_pixels else None
        for box in boxes
    ]


def _speaker_name(project: Project, shot: Shot) -> str | None:
    """The name of the character who says the shot's line, or None when it isn't one of the project's."""
    character = None if shot.speaker is None else project.character(shot.speaker)
    return None if character is None else character.name


def _voice(ctx) -> Step:
    """The step that makes the lines the mouths are matched to (check_workflow made sure there is one)."""
    return required(ctx.workflow.made_alone("line"), "No step makes the lines on their own")


def lip_synced(ctx, target: Target) -> bool:
    """Whether the shot's picture is its lip-synced clip: its line is dialogue, and lip sync isn't turned off."""
    return _skip_reason(ctx, target) is None


def _skip_reason(ctx, target: Target) -> str | None:
    """Why the shot needs no lip sync, or None."""
    if not _spoken(ctx.shot(target)):
        return "Only dialogue shots need lip sync"
    if not _settings(ctx, target).needed:
        return "Turned off for this shot"
    return None


def _marked_on(ctx, target: Target) -> tuple[str, str]:
    """The step whose take in use the speaker is marked on, and what people call it: the keyframe, or for a shot
    without one, the video, on its first frame."""
    if has_keyframe(ctx, ctx.shot(target)):
        return KeyframeStep.NAME, "keyframe"
    return ctx.workflow.picture.NAME, "video"


def _where(picture: str) -> str:
    return "keyframe" if picture == "keyframe" else "video's first frame"


def _settings(ctx, target: Target) -> LipSyncSettings:
    return LipSyncSettings.model_validate(ctx.slot(LipSyncStep.NAME, target).settings)


def _spoken(shot: Shot) -> bool:
    """Whether someone in the shot says its line, so their mouth has to match it."""
    return shot.line_kind == "dialogue" and bool(shot.line)
