"""Matches the speaker's mouth to the voice in dialogue shots; narration doesn't need it."""

from server.clients.payloads import LipSyncInput
from server.constants.ai_platforms import ModelType
from server.production.steps.base_step import Plan, Step, StepOutput
from server.production.target import Target


class LipSyncStep(Step):
    NAME = "lipsync"
    LABEL = "Lip sync"
    MODEL_TYPE = ModelType.LIPSYNC
    SCOPE = "shot"
    EXTENSION = ".mp4"
    AFTER = "video"
    BEFORE = None

    def targets(self, ctx):
        return [Target.for_shot(ctx.current_scene.number, shot.assigned_id) for shot in ctx.shots()]

    def dependencies(self, ctx, target):
        return [("video", target), ("voice", target)]

    def plan(self, ctx, target):
        shot = ctx.shot(target)
        if shot.line_kind != "dialogue" or not shot.line:
            return Plan(skip_reason="Only dialogue shots need lip sync")
        return Plan(
            files={
                "video": ctx.selected_media("video", target),
                "audio": ctx.selected_media("voice", target),
            }
        )

    def produce(self, ctx, target, plan):
        request = LipSyncInput(
            video=ctx.read_media(plan.files["video"].take), audio=ctx.read_media(plan.files["audio"].take)
        )
        return StepOutput(ctx.client(self, plan).generate(request))
