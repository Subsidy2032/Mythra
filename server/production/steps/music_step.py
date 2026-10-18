"""Scores the whole scene when the script asks for music, with a track as long as the scene's clips.

When the script picks one of the project's own tracks, that track is copied in as the music instead; fitting
it to the scene's length (trimming or looping) is left to assembly.
"""

from pathlib import PurePosixPath

from server.clients.payloads import MusicInput
from server.constants.ai_platforms import ModelType
from server.production.steps.base_step import Plan, Step, StepError, StepOutput
from server.production.steps.formats import max_seconds
from server.production.steps.video_step import scene_seconds
from server.production.target import Target


class MusicStep(Step):
    NAME = "music"
    MODEL_TYPE = ModelType.MUSIC
    SCOPE = "scene"
    EXTENSION = ".mp3"

    def targets(self, ctx):
        return [Target.for_scene(ctx.scene.number)]

    def dependencies(self, ctx, target):
        # The scene's length comes from its voice lines.
        voices = [("voice", Target.for_shot(target.scene, shot.id)) for shot in ctx.shots()]
        return [("script", target)] + voices

    def plan(self, ctx, target):
        script = ctx.script()
        if not script.music.needed:
            return Plan(skip_reason="The script says this scene doesn't need music")
        if script.music.track is not None:
            track = ctx.project.track(script.music.track)
            if track is None:
                raise StepError(f"The script's music track {script.music.track!r} isn't in the project")
            # A replaced or edited file has a new hash, which makes the music stale.
            return Plan(params={"track": track.id, "track_hash": track.content_hash})
        duration = scene_seconds(ctx, target.scene)
        longest = max_seconds(ctx.model(self))
        if duration > longest:
            raise StepError(f"The scene is {duration}s but {ctx.model(self)} makes at most {longest}s of music")
        prompt = f"{script.music.description}. The scene: {script.summary}"
        if ctx.project.style:
            prompt += f" Style: {ctx.project.style}"
        return Plan(prompt=prompt, params={"duration_seconds": duration})

    def produce(self, ctx, target, plan):
        if "track" in plan.params:
            track = ctx.project.track(plan.params["track"])
            return StepOutput(
                ctx.store.media.read(track.media_key),
                duration_seconds=track.duration_seconds,
                source="track",
                extension=PurePosixPath(track.media_key).suffix,
            )
        request = MusicInput(prompt=plan.prompt, duration_seconds=plan.params["duration_seconds"])
        return StepOutput(ctx.client(self, plan).generate(request))
