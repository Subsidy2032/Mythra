"""Matches the speaker's mouth to the voice in dialogue shots; narration doesn't need it.

Models can't tell who speaks when a shot shows more than one face, so the user marks the speaker's face on the shot's
keyframe first (the speaker setting), and the model is pointed at it in the video's first frame, which the keyframe is.
"""

from pydantic import Field

from server.clients.payloads import LipSyncInput
from server.constants.ai_platforms import ModelType
from server.production.models import Record, Shot
from server.production.steps.base_step import Plan, Step, StepError, StepOutput
from server.production.steps.keyframe_step import KeyframeStep
from server.production.target import Target


class SpeakerMark(Record):
    """Where the speaker's face is in a shot, marked on its keyframe so lip sync moves that face's mouth: fractions of
    the image's width and height from its top left, and the keyframe take it was marked on."""

    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    keyframe: int


class LipSyncSettings(Record):
    # Needed before it runs (needs()).
    speaker: SpeakerMark | None = None


class LipSyncStep(Step):
    NAME = "lipsync"
    LABEL = "Lip sync"
    MODEL_TYPE = ModelType.LIPSYNC
    SCOPE = "shot"
    EXTENSION = ".mp4"
    AFTER = "video"
    BEFORE = None
    SETTINGS = LipSyncSettings

    def targets(self, ctx):
        return [Target.for_shot(ctx.current_scene.number, shot.assigned_id) for shot in ctx.shots()]

    def dependencies(self, ctx, target):
        return [("video", target), ("voice", target)]

    def check_settings(self, ctx, target, settings):
        assert isinstance(settings, LipSyncSettings)
        if settings.speaker is None:
            return
        keyframe = ctx.selected_take(KeyframeStep.NAME, target)
        if keyframe is None:
            raise StepError(f"{target.describe()} has no keyframe to mark the speaker on yet")
        if keyframe.number != settings.speaker.keyframe:
            raise ValueError(f"Keyframe take {keyframe.number} is in use; mark the speaker on that one")

    def needs(self, ctx, target):
        if not _spoken(ctx.shot(target)):
            return None
        mark = _speaker(ctx, target)
        if mark is None:
            return "Mark the speaker's face on the keyframe"
        keyframe = ctx.selected_take(KeyframeStep.NAME, target)
        if keyframe is not None and keyframe.number != mark.keyframe:
            return (
                f"The speaker's face was marked on keyframe take {mark.keyframe}, and take {keyframe.number} is in "
                "use; mark it again"
            )
        return None

    def plan(self, ctx, target):
        if not _spoken(ctx.shot(target)):
            return Plan(skip_reason="Only dialogue shots need lip sync")
        # A take made before the speaker was marked keeps its inputs, and marking it makes the take stale.
        mark = _speaker(ctx, target)
        return Plan(
            params={} if mark is None else {"speaker": [mark.x, mark.y]},
            files={
                "video": ctx.selected_media("video", target),
                "audio": ctx.selected_media("voice", target),
            },
        )

    def produce(self, ctx, target, plan):
        speaker = plan.params.get("speaker")
        request = LipSyncInput(
            video=ctx.read_media(plan.files["video"].take),
            audio=ctx.read_media(plan.files["audio"].take),
            speaker=None if speaker is None else (speaker[0], speaker[1]),
        )
        return StepOutput(ctx.client(self, plan).generate(request))


def _speaker(ctx, target: Target) -> SpeakerMark | None:
    return LipSyncSettings.model_validate(ctx.slot(LipSyncStep.NAME, target).settings).speaker


def _spoken(shot: Shot) -> bool:
    """Whether someone in the shot says its line, so their mouth has to match it."""
    return shot.line_kind == "dialogue" and bool(shot.line)
