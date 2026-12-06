"""Scores the whole scene when the script asks for music, with a track as long as the scene's clips.

When the script picks one of the project's own tracks, that track is copied in as the music instead (see
tracks.py). When it asks for a variation on one, such as a recurring theme, new music is made from the track's
description, and from the track itself on models that take a reference.
"""

from server.clients.payloads import MusicInput
from server.constants.ai_platforms import ModelType
from server.production.names import names
from server.production.steps.base_step import Plan, Step, StepError, StepOutput
from server.production.steps.formats import max_seconds
from server.production.steps.tracks import TrackKindInfo, copy_track, project_track, track_plan
from server.production.target import Target
from server.production.timing import clips_seconds, line_dependencies


class MusicStep(Step):
    NAME = "music"
    LABEL = "Music"
    MODEL_TYPE = ModelType.MUSIC
    SCOPE = "scene"
    EXTENSION = ".mp3"
    MAKES = frozenset({"music"})
    REQUIRES = ("script",)
    TRACK = TrackKindInfo(
        kind="music",
        name="music",
        phrase="music",
        heading="Music",
        name_ask="a name for the marked music track",
        description_ask=(
            "a description of the marked music track: genre, instruments, tempo and mood, concrete enough for a "
            "music model to compose it, in a sentence or two"
        ),
        default_seconds=30,
        example_name="Fizz jingle",
        example_description="Upbeat whistled melody with ukulele, for the ending",
    )

    @classmethod
    def track_input(cls, description, seconds):
        return MusicInput(prompt=description, duration_seconds=seconds)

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
        if not script.music.needed:
            return Plan(skip_reason=f"The script says this {names().scene} doesn't need music")
        if script.music.track is not None:
            return track_plan(ctx, script.music.track, "music")
        model = ctx.model(self)
        duration = clips_seconds(ctx, target.scene_number)
        longest = max_seconds(model)
        if duration > longest:
            raise StepError(f"The {names().scene} is {duration}s but {model} makes at most {longest}s of music")
        prompt = f"{script.music.description}. The scene: {script.summary}"
        params = {"duration_seconds": duration}
        if script.music.variation_of is not None:
            theme = project_track(ctx, script.music.variation_of, "music")
            about = f": {theme.description}" if theme.description else ""
            prompt = f'A variation on the theme "{theme.name}"{about}. {prompt}'
            if model.supports_audio_reference:
                # The theme's own audio is sent too, so a new file for it makes the music stale.
                params |= {"theme": theme.id, "theme_hash": theme.content_hash}
        if ctx.project.style:
            prompt += f" Style: {ctx.project.style}"
        return Plan(prompt=prompt, params=params)

    def produce(self, ctx, target, plan):
        if "track" in plan.params:
            return copy_track(ctx, plan)
        reference = None
        if "theme" in plan.params:
            reference = ctx.store.media.read(project_track(ctx, plan.params["theme"], "music").media_key)
        request = MusicInput(
            prompt=plan.prompt, duration_seconds=plan.params["duration_seconds"], reference_audio=reference
        )
        return StepOutput(ctx.client(self, plan).generate(request))
