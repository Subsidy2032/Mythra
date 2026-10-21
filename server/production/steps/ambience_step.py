"""Makes the scene's continuous background sound (rain, traffic, wind) as a bed that loops under its shots.

When the script picks one of the project's ambience tracks (a place's own room tone), that track is copied in
instead (see tracks.py).
"""

from server.clients.payloads import SoundInput
from server.constants.ai_platforms import ModelType
from server.production.steps.base_step import Plan, Step, StepOutput
from server.production.steps.formats import max_seconds
from server.production.steps.tracks import copy_track, track_plan
from server.production.steps.video_step import scene_seconds
from server.production.target import Target

# Ends every ambience prompt, the scene's and a project track's generated in the new project form.
AMBIENCE_PROMPT_ENDING = "Continuous background ambience with no music or speech."


class AmbienceStep(Step):
    NAME = "ambience"
    MODEL_TYPE = ModelType.SOUND
    SCOPE = "scene"
    EXTENSION = ".mp3"
    AFTER = "sound_effect"
    BEFORE = None

    def targets(self, ctx):
        return [Target.for_scene(ctx.current_scene.number)]

    def dependencies(self, ctx, target):
        # The scene's length comes from its voice lines.
        voices = [("voice", Target.for_shot(target.scene_number, shot.assigned_id)) for shot in ctx.shots()]
        return [("script", target), *voices]

    def plan(self, ctx, target):
        script = ctx.script()
        if not script.ambience.needed:
            return Plan(skip_reason="The script says this scene has no background ambience")
        if script.ambience.track is not None:
            return track_plan(ctx, script.ambience.track, "ambience")
        # Scenes longer than the model's longest clip repeat it, so it's made to loop seamlessly.
        duration = min(scene_seconds(ctx, target.scene_number), max_seconds(ctx.model(self)))
        prompt = f"{script.ambience.description}. {AMBIENCE_PROMPT_ENDING}"
        return Plan(prompt=prompt, params={"duration_seconds": duration, "loop": True})

    def produce(self, ctx, target, plan):
        if "track" in plan.params:
            return copy_track(ctx, plan)
        request = SoundInput(
            prompt=plan.prompt, duration_seconds=plan.params["duration_seconds"], loop=plan.params["loop"]
        )
        return StepOutput(ctx.client(self, plan).generate(request))
