"""Matches the speaker's mouth to the voice in dialogue shots; narration doesn't need it.

Models can't tell who speaks when a shot shows more than one face, so the user marks the speaker's face on the shot's
keyframe first (the speaker setting), and the model is pointed at it in the video's first frame, which the keyframe is.
A shot without a keyframe (where the workflow makes them optional) is marked on its video's first frame instead, once
the video is made.
A shot whose speaker's mouth isn't seen (a voice off screen, a speaker turned away) has nothing to sync, so the user
can turn lip sync off for it (the needed setting), and its video is used as it is.

A line that starts later in the shot reaches the model with silence before it, so the mouth moves when the line is
heard, and the speaker's mark still falls on the video's first frame.
"""

from pydantic import Field, SerializerFunctionWrapHandler, model_serializer, model_validator

from server.clients.payloads import LipSyncInput
from server.clients.usage import Size
from server.constants.ai_platforms import ModelType
from server.production.audio import with_silence_before
from server.production.models import Record, Shot, required
from server.production.steps.base_step import Plan, Step, StepError, StepOutput
from server.production.steps.keyframe_step import KeyframeStep
from server.production.steps.shot_prompt import has_keyframe
from server.production.target import Target
from server.production.timing import line_start, shot_seconds, take_edit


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
    # Needed before it runs (needs()).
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
        return [(ctx.workflow.picture.NAME, target), (_voice(ctx).NAME, target)]

    def affected_by(self, ctx, target):
        # The speaker is marked on the keyframe take in use (the video's is a dependency already), so another one asks
        # for the mark again (needs()).
        return [*self.dependencies(ctx, target), (KeyframeStep.NAME, target)]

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
        if not _spoken(ctx.shot(target)) or not settings.needed:
            return None
        step, picture = _marked_on(ctx, target)
        mark = settings.speaker
        if mark is None:
            return f"Mark the speaker's face on the {_where(picture)}"
        marked = mark.keyframe if step == KeyframeStep.NAME else mark.video
        take = ctx.selected_take(step, target)
        if marked is None:
            return f"The speaker's face was marked on another picture; mark it on the {_where(picture)}"
        if take is not None and take.number != marked:
            return (
                f"The speaker's face was marked on {picture} take {marked}, and take {take.number} is in use; mark it "
                "again"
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
        # A take made before the speaker was marked keeps its inputs, and marking it makes the take stale.
        mark = settings.speaker
        video = ctx.selected_media(ctx.workflow.picture.NAME, target)
        # Where the line is heard against the video it's made from: as that take's edit moves it, or as the script
        # plans it. Left out for a line that starts with the shot, so takes made before lines could start later stay
        # in use.
        shot = ctx.shot(target)
        start = line_start(shot, take_edit(ctx, shot, video.take.number))
        return Plan(
            params={
                **({} if mark is None else {"speaker": [mark.x, mark.y]}),
                **({"line_start_seconds": start} if start else {}),
            },
            files={
                "video": video,
                "audio": ctx.selected_media(_voice(ctx).NAME, target),
            },
        )

    def produce(self, ctx, target, plan):
        speaker = plan.params.get("speaker")
        audio = ctx.read_media(plan.files["audio"].take)
        if line_start := plan.params.get("line_start_seconds"):
            audio = with_silence_before(audio, line_start)
        request = LipSyncInput(
            video=ctx.read_media(plan.files["video"].take),
            audio=audio,
            speaker=None if speaker is None else (speaker[0], speaker[1]),
        )
        return StepOutput(ctx.client(self, plan).generate(request))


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
