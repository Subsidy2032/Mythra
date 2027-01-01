"""Speaks each shot's line in the speaker's voice (or the narrator's)."""

from server.clients.payloads import SpeechInput
from server.clients.usage import Size
from server.constants.ai_platforms import ModelType
from server.production.models import Shot
from server.production.steps.base_step import LineMaker, Plan, Step, StepOutput
from server.production.target import Target


class VoiceStep(Step, LineMaker):
    NAME = "voice"
    LABEL = "Voice"
    MODEL_TYPE = ModelType.SPEECH
    SCOPE = "shot"
    EXTENSION = ".mp3"
    MAKES = frozenset({"line"})
    REQUIRES = ("script",)

    def targets(self, ctx):
        return [Target.for_shot(ctx.current_scene.number, shot.assigned_id) for shot in ctx.shots()]

    def dependencies(self, ctx, target):
        return [("script", Target.for_scene(target.scene_number))]

    def line_seconds(self, ctx, target):
        # A shot without a line skips its voice, so it has no take.
        take = ctx.selected_take(self.NAME, target)
        return take.duration_seconds if take else None

    def line_dependencies(self, ctx, target):
        return [(self.NAME, target)]

    def size(self, ctx, target):
        # Its plan needs the speaker's voice set, which doesn't change what the line costs.
        shot = ctx.shot(target)
        return Size(chars=len(shot.line) + len(_delivery(ctx, self, shot))) if shot.line else None

    def plan(self, ctx, target):
        shot = ctx.shot(target)
        if not shot.line:
            return Plan(skip_reason="The shot has no spoken line")
        voice = ctx.voice_for(shot.speaker, ctx.model(self).platform)
        params = {"voice": voice}
        # Only when the model is told it, so writing one changes nothing for a model that can't be, and lines without
        # one keep the plans they had.
        if delivery := _delivery(ctx, self, shot):
            params["delivery"] = delivery
        return Plan(prompt=shot.line, params=params)

    def produce(self, ctx, target, plan):
        request = SpeechInput(plan.prompt, plan.params["voice"], plan.params.get("delivery", ""))
        audio = ctx.client(self, plan).generate(request)
        return StepOutput(audio.data, duration_seconds=audio.duration_seconds)


def _delivery(ctx, step: Step, shot: Shot) -> str:
    """How the shot's line is said, as its model is told: nothing for a model that can't be."""
    return shot.delivery if ctx.model(step).supports_delivery else ""
