"""Makes each sound effect in a shot (a door slam, footsteps); assembly places it at its start time.

When the effect is one of the project's effect tracks (a signature sound, such as a creature's whisper), that track
is copied in instead (see tracks.py).
"""

from server.clients.payloads import SoundInput
from server.constants.ai_platforms import ModelType
from server.production.names import names
from server.production.steps.base_step import Plan, Step, StepError, StepOutput
from server.production.steps.formats import max_seconds
from server.production.steps.lipsync_step import LipSyncStep
from server.production.steps.tracks import TrackKindInfo, copy_track, track_plan
from server.production.target import Target
from server.production.timing import check_effect_in_picture, effect_name, kept_effects, line_dependencies


class SoundEffectStep(Step):
    NAME = "sound_effect"
    LABEL = "Sound effects"
    MODEL_TYPE = ModelType.SOUND
    SCOPE = "effect"
    EXTENSION = ".mp3"
    MAKES = frozenset({"effect"})
    REQUIRES = ("script",)
    TRACK = TrackKindInfo(
        kind="effect",
        name="sound effect",
        phrase="a sound effect",
        heading="Sound effects",
        name_ask="a name for the marked sound effect",
        description_ask=(
            "a description of the marked sound effect: what makes the sound and how it sounds (texture, pitch, how "
            "it starts and fades), concrete enough for a sound model to make it, in a sentence"
        ),
        default_seconds=3,
        example_name="The whisper",
        example_description="A dry, rasping whisper that seems to come from right behind you",
    )

    @classmethod
    def track_input(cls, description, seconds):
        return SoundInput(prompt=description, duration_seconds=seconds)

    def targets(self, ctx):
        scene = ctx.current_scene.number
        return [
            Target.for_effect(scene, shot.assigned_id, effect.assigned_id)
            for shot in ctx.shots()
            for effect in shot.sounds
        ]

    def dependencies(self, ctx, target):
        # The effect has to start within the shot's clip: its video in use, read without waiting for it (an effect can
        # be made before the video, and another video take doesn't change what it asks for), or as it's planned from the
        # shot's line until there's one that's up to date.
        scene = target.scene_number
        return [("script", Target.for_scene(scene)), *line_dependencies(ctx, Target.for_shot(scene, target.shot_id))]

    def plan(self, ctx, target):
        shot = ctx.shot(target)
        effect = next((effect for effect in shot.sounds if effect.id == target.effect), None)
        if effect is None:
            raise StepError(f"That sound effect isn't in {ctx.shot_name(shot.assigned_id)} any more")
        check_effect_in_picture(ctx, target.scene_number, effect, shot)
        if effect.track is not None:
            return track_plan(ctx, effect.track, "effect")
        model = ctx.model(self)
        if effect.duration_seconds > max_seconds(model):
            raise StepError(f"{effect_name(shot, effect)} of {ctx.shot_name(shot.assigned_id)} lasts "
                            f"{effect.duration_seconds:g}s but {model} makes at most "
                            f"{model.max_seconds}s")
        location = ctx.project.location(shot.location) if shot.location else None
        prompt = effect.description + (f". Setting: {location.name}" if location else "")
        # The start time isn't part of the request: moving an effect doesn't need a new take.
        return Plan(prompt=prompt, params={"duration_seconds": effect.duration_seconds})

    def unneeded(self, ctx, target):
        shot = next((shot for shot in ctx.shots() if shot.id == target.shot), None)
        if shot is None or all(effect.id != target.effect for effect in shot.sounds):
            return None
        kept = any(effect.id == target.effect for effect in kept_effects(ctx, shot))
        return None if kept else f"Removed from the {names().scene} in the editor"

    def unneeded_by(self, ctx, target):
        # What the editor removes belongs to the shot's video take, as clip_take has it: the one its lip-synced clip was
        # made from, when it plays one. Another take plays every effect again.
        shot = Target.for_shot(target.scene_number, target.shot_id)
        makers = [ctx.workflow.picture.NAME, *([LipSyncStep.NAME] if ctx.workflow.uses(LipSyncStep.NAME) else [])]
        return [(maker, shot) for maker in makers]

    def produce(self, ctx, target, plan):
        if "track" in plan.params:
            return copy_track(ctx, plan)
        request = SoundInput(prompt=plan.prompt, duration_seconds=plan.params["duration_seconds"])
        return StepOutput(ctx.client(self, plan).generate(request))
