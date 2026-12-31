"""The whole film: the project's scenes put together, in story order, as one video with its captions, without calling
a model.

It's made from each scene's assembled video as it's in use, so it can be made once every one of those is done (what a
scene is made from can need work all the same: SceneSummary.video_behind), and its plan lists them all, in order: a
scene put together again, moved, added or deleted makes it stale with no rule of its own. Two outputs make it, as a
scene's subtitles and assembly make a scene: its captions, each scene's moved by where the scene starts, and its video.
Both belong to the project, not to a scene (their scope is "project"), so they have their targets in a context without
a scene, and none in a scene's.

Scenes follow each other with nothing of the film's own between them: each already fades in from black and out to it
and holds black before and after itself (its edges), so one fades into the next. The picture takes the largest and
fastest of the scenes and fits the others as assembly fits clips (scaled and letterboxed), which encodes it again; the
sound is each scene's mix, brought to the project's loudness once more over the whole film, since loudness measured
over the whole comes out a little different from each scene's.

Only workflows whose scenes make one story list these steps (film.toml), not those whose scenes are separate spots or
clips.
"""

from dataclasses import dataclass
from pathlib import Path

from server.production.assembly import AssemblyError, Clip, Sound, assemble
from server.production.captions import CaptionError, Cue, Part, joined, read_webvtt, render_webvtt
from server.production.loudness import STANDARDS, Loudness
from server.production.names import names
from server.production.outputs import output_key
from server.production.steps.assembly_step import AssemblyStep
from server.production.steps.base_step import InputFile, Plan, Step, StepError, StepOutput
from server.production.steps.subtitles_step import SubtitlesStep
from server.production.target import Target

_ASSEMBLY, _SUBTITLES = AssemblyStep.NAME, SubtitlesStep.NAME


class FilmSubtitlesStep(Step):
    NAME = "film_subtitles"
    LABEL = "Film subtitles"
    MODEL_TYPE = None
    SCOPE = "project"
    EXTENSION = ".vtt"
    REQUIRES = (_SUBTITLES, _ASSEMBLY)
    # It's made from the scenes' captions, so the scenes' own are edited instead.
    UPLOADABLE = False
    DELIVERABLE = True

    def targets(self, ctx):
        return _project_targets(ctx)

    def dependencies(self, ctx, target):
        return _assemblies(ctx)

    def plan(self, ctx, target):
        scenes = _scenes(ctx)
        if not scenes:
            return Plan(skip_reason=_no_scenes())
        files = {f"captions/{scene.number}": scene.captions for scene in scenes if scene.captions is not None}
        if not files:
            return Plan(skip_reason=f"No {names().scene} has captions")
        # Every scene's place in the film, those without captions too, since they move the ones after them.
        return Plan(params={"scenes": [[scene.number, scene.start, scene.seconds] for scene in scenes]}, files=files)

    def produce(self, ctx, target, plan):
        parts = []
        try:
            for number, start, seconds in plan.params["scenes"]:
                file = plan.files.get(f"captions/{number}")
                if file is not None:
                    cues = read_webvtt(ctx.media_path(file.take).read_bytes())
                    parts.append(Part(start, seconds, f"{names().scene}-{number}", cues))
        except CaptionError as error:
            raise StepError(str(error)) from error
        return StepOutput(render_webvtt(joined(parts)).encode())


class FilmStep(Step):
    NAME = "film"
    LABEL = "Film"
    MODEL_TYPE = None
    SCOPE = "project"
    EXTENSION = ".mp4"
    REQUIRES = (_ASSEMBLY, FilmSubtitlesStep.NAME)
    # It's made from the takes it shows, so a film edited elsewhere would go stale as soon as it's uploaded.
    UPLOADABLE = False
    DELIVERABLE = True

    def targets(self, ctx):
        return _project_targets(ctx)

    def dependencies(self, ctx, target):
        # The scenes too, though the captions wait for them: the film is made from their videos.
        return [(FilmSubtitlesStep.NAME, target), *_assemblies(ctx)]

    def plan(self, ctx, target):
        scenes = _scenes(ctx)
        if not scenes:
            return Plan(skip_reason=_no_scenes())
        files: dict[str, InputFile] = {f"scene/{scene.number}": scene.video for scene in scenes}
        captions = ctx.workflow.step(FilmSubtitlesStep.NAME)
        if captions.plan(ctx, target).skip_reason is None:
            files["captions"] = ctx.selected_media(captions.NAME, target)
        loudness = STANDARDS[ctx.project.loudness].loudness
        params = {
            "scenes": [[f"scene/{scene.number}", scene.start, scene.seconds] for scene in scenes],
            # The project's loudness standard, by its levels, so changing it (or its levels changing) makes it stale.
            "loudness": [loudness.lufs, loudness.true_peak_db],
            "seconds": _seconds(scenes[-1].start + scenes[-1].seconds),
        }
        return Plan(params=params, files=files)

    def produce(self, ctx, target, plan):
        params = plan.params

        def path(key):
            return ctx.media_path(plan.files[key].take)

        try:
            captions = read_webvtt(path("captions").read_bytes()) if "captions" in plan.files else None
            scenes = [(path(key), start, seconds) for key, start, seconds in params["scenes"]]
            data = join(scenes, captions, Loudness(*params["loudness"]), params["seconds"])
        except (AssemblyError, CaptionError) as error:
            raise StepError(str(error)) from error
        return StepOutput(data, duration_seconds=params["seconds"])


def join(scenes: list[tuple[Path, float, float]], captions: list[Cue] | None, loudness: Loudness,
         seconds: float) -> bytes:
    """One MP4 of scenes' videos, each (its file, when it starts, how long it lasts), with the captions as its text
    track and its sound brought to loudness, lasting seconds. Each scene is one clip and its mix one sound, played for
    as long as the scene lasts (the last frame of its sound can run a little longer); the scenes' own fades take one
    into the next. Raises AssemblyError for a file that can't be read."""
    return assemble(
        [Clip(path, length, start) for path, start, length in scenes],
        [Sound(path, start, 0.0, seconds=length) for path, start, length in scenes],
        [],
        [],
        captions,
        loudness,
        seconds,
    )


@dataclass(frozen=True)
class _Scene:
    """A scene as the film plays it: its assembled video in use, its captions (those it was put together with), and
    where it starts in the film and how long it lasts."""

    number: int
    video: InputFile
    captions: InputFile | None
    start: float
    seconds: float


def _project_targets(ctx) -> list[Target]:
    """The project's own output, in a context without a scene; none in a scene's, whose outputs these aren't."""
    return [Target.for_project()] if ctx.scene is None else []


def _scene_numbers(ctx) -> list[int]:
    """The project's scenes in story order."""
    return ctx.store.scene_numbers(ctx.project.id)


def _assemblies(ctx) -> list[tuple[str, Target]]:
    """Every scene's assembled video, in story order."""
    return [(_ASSEMBLY, Target.for_scene(number)) for number in _scene_numbers(ctx)]


def _scenes(ctx) -> list[_Scene]:
    """Every scene as the film plays it, in story order, raising StepError for one that isn't put together yet."""
    scenes: list[_Scene] = []
    start = 0.0
    for number in _scene_numbers(ctx):
        scene_target = Target.for_scene(number)
        scene_ctx = ctx.context_for(scene_target)
        take = scene_ctx.selected_take(_ASSEMBLY, scene_target)
        name = f"{names().capital_scene} {ctx.scene_place(number)}"
        if take is None or take.media_key is None:
            raise StepError(f"{name} isn't put together yet")
        if take.duration_seconds is None:
            raise StepError(f"{name}'s length isn't known; put it together again")
        video = InputFile(_ASSEMBLY, scene_target, take)
        scenes.append(_Scene(number, video, _captions(scene_ctx, video), start, take.duration_seconds))
        start = _seconds(start + take.duration_seconds)
    return scenes


def _captions(scene_ctx, video: InputFile) -> InputFile | None:
    """The captions a scene's video was put together with: the subtitles take its take records as an input, or for one
    made before takes recorded their inputs, the subtitles take in use; None for a scene without captions."""
    target = video.target
    slot = scene_ctx.slot(_SUBTITLES, target)
    if video.take.inputs is None:
        take = slot.selected_take()
    else:
        key = output_key(_SUBTITLES, target, target.scene)
        number = next((each.take for each in video.take.inputs if each.output == key), None)
        take = next((each for each in slot.takes if each.number == number), None)
    if take is None or take.media_key is None:
        return None
    return InputFile(_SUBTITLES, target, take)


def _no_scenes() -> str:
    return f"The {names().project} has no {names().scenes} yet"


def _seconds(seconds: float) -> float:
    """A time as plans hold it, the same however it was added up."""
    return round(seconds, 3)
