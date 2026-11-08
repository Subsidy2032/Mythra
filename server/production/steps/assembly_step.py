"""Joins the scene's shots into one video with its sound mixed under it, without calling a model (see assembly.py).

Each shot shows its lip-synced clip, or its video when it has none, for as long as its clip lasts, put together with the
scene's transitions and black (see scene_timeline): the timeline the subtitles use, so the scene's captions fit it. The
sound comes from the voice, effect, ambience and music takes rather than from the clips, so a lip-synced clip's voice
isn't heard twice. The captions go in as a text track, so a downloaded scene carries them.
"""

from server.production.assembly import AssemblyError, Bed, Clip, Sound, assemble
from server.production.captions import CaptionError, read_webvtt
from server.production.loudness import STANDARDS, Loudness
from server.production.models import Cut
from server.production.steps.ambience_step import AmbienceStep
from server.production.steps.base_step import InputFile, Plan, Step, StepError, StepOutput
from server.production.steps.lipsync_step import LipSyncStep
from server.production.steps.music_step import MusicStep
from server.production.steps.subtitles_step import SubtitlesStep
from server.production.steps.video_step import scene_timeline
from server.production.steps.voice_step import VoiceStep
from server.production.target import Target

# Levels in the mix, in dB: lines and effects in front, music and ambience under them.
VOICE_DB = 0.0
EFFECT_DB = -3.0
MUSIC_DB = -12.0
AMBIENCE_DB = -20.0


class AssemblyStep(Step):
    NAME = "assembly"
    LABEL = "Scene"
    MODEL_TYPE = None
    SCOPE = "scene"
    EXTENSION = ".mp4"
    AFTER = "subtitles"
    BEFORE = None
    # It's made from the takes it shows, so a scene edited elsewhere would go stale as soon as it's uploaded.
    UPLOADABLE = False
    DELIVERABLE = True

    def targets(self, ctx):
        return [Target.for_scene(ctx.current_scene.number)]

    def dependencies(self, ctx, target):
        scene = target.scene_number
        dependencies = [("script", target), ("ambience", target), ("music", target), ("subtitles", target)]
        for shot in ctx.shots():
            shot_target = Target.for_shot(scene, shot.assigned_id)
            dependencies += [("voice", shot_target), ("video", shot_target), ("lipsync", shot_target)]
            dependencies += [
                ("sound_effect", Target.for_effect(scene, shot.assigned_id, effect.assigned_id))
                for effect in shot.sounds
            ]
        return dependencies

    def plan(self, ctx, target):
        scene = target.scene_number
        files: dict[str, InputFile] = {}
        clips, sounds, beds, spoken = [], [], [], []
        timeline = scene_timeline(ctx, scene)
        for index, time in enumerate(timeline.shots):
            shot = time.shot
            shot_target = Target.for_shot(scene, shot.assigned_id)
            picture = "lipsync" if _needed(ctx, _LIPSYNC, shot_target) else "video"
            files[key := f"picture/{shot.assigned_id}"] = ctx.selected_media(picture, shot_target)
            # A dissolve is the clips' overlap; fades are to and from black, at the scene's edges or through a cut.
            fade_in = timeline.opening.fade_seconds if index == 0 else _black_half(time.cut)
            last = index == len(timeline.shots) - 1
            fade_out = timeline.ending.fade_seconds if last else _black_half(timeline.cut_after(index))
            clips.append([key, round(time.start, 3), time.seconds, fade_in, fade_out])
            if _needed(ctx, _VOICE, shot_target):
                files[key := f"voice/{shot.assigned_id}"] = voice = ctx.selected_media("voice", shot_target)
                line_start = time.start + shot.line_start_seconds
                sounds.append([key, line_start, VOICE_DB])
                duration = voice.take.duration_seconds
                spoken.append([line_start, line_start + duration if duration else time.end])
            # Each effect's step checked that it starts within its shot.
            for effect in shot.sounds:
                effect_target = Target.for_effect(scene, shot.assigned_id, effect.assigned_id)
                files[key := f"effect/{shot.assigned_id}/{effect.assigned_id}"] = ctx.selected_media(
                    "sound_effect", effect_target
                )
                sounds.append([key, time.start + effect.start_seconds, EFFECT_DB])
        # Ambience is made to loop, and plays under the whole picture; music is made as long as the clips, and drops
        # under spoken lines.
        if _needed(ctx, _AMBIENCE, target):
            files["ambience"] = ctx.selected_media("ambience", target)
            beds.append(["ambience", AMBIENCE_DB, True, False])
        if _needed(ctx, _MUSIC, target):
            files["music"] = ctx.selected_media("music", target)
            beds.append(["music", MUSIC_DB, False, True])
        # The captions file rather than the subtitles' cues, since it can be an uploaded edit.
        if _needed(ctx, _SUBTITLES, target):
            files["captions"] = ctx.selected_media("subtitles", target)
        # The project's loudness standard, by its levels, so changing it (or its levels changing) makes the scene stale.
        loudness = STANDARDS[ctx.project.loudness].loudness
        # The timing and the mix are part of the output, so moving an effect or changing a level makes it stale.
        params = {"clips": clips, "sounds": sounds, "beds": beds, "spoken": spoken,
                  "loudness": [loudness.lufs, loudness.true_peak_db], "seconds": round(timeline.seconds, 3)}
        return Plan(params=params, files=files)

    def produce(self, ctx, target, plan):
        params = plan.params

        def path(key):
            return ctx.media_path(plan.files[key].take)

        try:
            captions = read_webvtt(path("captions").read_bytes()) if "captions" in plan.files else None
            data = assemble(
                [
                    Clip(path(key), seconds, start, fade_in, fade_out)
                    for key, start, seconds, fade_in, fade_out in params["clips"]
                ],
                [Sound(path(key), start, gain) for key, start, gain in params["sounds"]],
                [Bed(path(key), gain, loop, ducked) for key, gain, loop, ducked in params["beds"]],
                [(start, end) for start, end in params["spoken"]],
                captions,
                Loudness(*params["loudness"]),
                params["seconds"],
            )
        except (AssemblyError, CaptionError) as error:
            raise StepError(str(error)) from error
        return StepOutput(data, duration_seconds=params["seconds"])


_LIPSYNC, _VOICE, _SUBTITLES = LipSyncStep(), VoiceStep(), SubtitlesStep()
_AMBIENCE, _MUSIC = AmbienceStep(), MusicStep()


def _black_half(cut: Cut | None) -> float:
    """How long a shot fades to or from black at a fade through black: half the transition."""
    return cut.seconds / 2 if cut and cut.kind == "fade_black" else 0


def _needed(ctx, step: Step, target: Target) -> bool:
    """Whether the step makes an output for the target, by its own rule (a shot without a line has no voice)."""
    return step.plan(ctx, target).skip_reason is None
