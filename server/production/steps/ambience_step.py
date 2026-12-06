"""Makes the scene's continuous background sound (rain, traffic, wind) as a bed that loops under its shots.

When the script picks one of the project's ambience tracks (a place's own room tone), that track is copied in
instead (see tracks.py).
"""

from server.clients.payloads import SoundInput
from server.constants.ai_platforms import ModelType
from server.production.names import names
from server.production.steps.base_step import Plan, Step, StepOutput
from server.production.steps.formats import max_seconds
from server.production.steps.tracks import TrackKindInfo, copy_track, track_plan
from server.production.target import Target
from server.production.timing import clips_seconds, line_dependencies

# Ends every ambience prompt, the scene's and a project track's (track_input).
AMBIENCE_PROMPT_ENDING = "Continuous background ambience with no music or speech."


class AmbienceStep(Step):
    NAME = "ambience"
    LABEL = "Ambience"
    MODEL_TYPE = ModelType.SOUND
    SCOPE = "scene"
    EXTENSION = ".mp3"
    MAKES = frozenset({"ambience"})
    REQUIRES = ("script",)
    TRACK = TrackKindInfo(
        kind="ambience",
        name="ambience",
        phrase="ambience",
        heading="Ambience",
        name_ask="a name for the marked ambience",
        description_ask=(
            "a description of the marked ambience: the continuous background sound of a place (its sources, how "
            "near or far, how busy), concrete enough for a sound model to make it, in a sentence"
        ),
        default_seconds=20,
        example_name="Lighthouse surf",
        example_description="Waves breaking on rocks, gulls, a distant foghorn",
    )

    @classmethod
    def track_input(cls, description, seconds):
        # Made to loop, like the scene's own ambience, since it plays for as long as the scene.
        return SoundInput(prompt=f"{description}. {AMBIENCE_PROMPT_ENDING}", duration_seconds=seconds, loop=True)

    def targets(self, ctx):
        return [Target.for_scene(ctx.current_scene.number)]

    def dependencies(self, ctx, target):
        # The scene's length comes from its lines.
        lines = [
            dependency
            for shot in ctx.shots()
            for dependency in line_dependencies(ctx, Target.for_shot(target.scene_number, shot.assigned_id))
        ]
        return [("script", target), *lines]

    def plan(self, ctx, target):
        script = ctx.script()
        if not script.ambience.needed:
            return Plan(skip_reason=f"The script says this {names().scene} has no background ambience")
        if script.ambience.track is not None:
            return track_plan(ctx, script.ambience.track, "ambience")
        # Scenes longer than the model's longest clip repeat it, so it's made to loop seamlessly.
        duration = min(clips_seconds(ctx, target.scene_number), max_seconds(ctx.model(self)))
        prompt = f"{script.ambience.description}. {AMBIENCE_PROMPT_ENDING}"
        return Plan(prompt=prompt, params={"duration_seconds": duration, "loop": True})

    def produce(self, ctx, target, plan):
        if "track" in plan.params:
            return copy_track(ctx, plan)
        request = SoundInput(
            prompt=plan.prompt, duration_seconds=plan.params["duration_seconds"], loop=plan.params["loop"]
        )
        return StepOutput(ctx.client(self, plan).generate(request))
