"""Speaks each shot's line in the speaker's voice (or the narrator's)."""

from server.clients.payloads import SpeechInput
from server.clients.usage import Size
from server.constants.ai_platforms import ModelType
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
        line = ctx.shot(target).line
        return Size(chars=len(line)) if line else None

    def plan(self, ctx, target):
        shot = ctx.shot(target)
        if not shot.line:
            return Plan(skip_reason="The shot has no spoken line")
        voice = ctx.voice_for(shot.speaker, ctx.model(self).platform)
        return Plan(prompt=shot.line, params={"voice": voice})

    def produce(self, ctx, target, plan):
        audio = ctx.client(self, plan).generate(SpeechInput(text=plan.prompt, voice=plan.params["voice"]))
        return StepOutput(audio.data, duration_seconds=audio.duration_seconds)
