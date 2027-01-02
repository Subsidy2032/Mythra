"""Captions for a scene as a WebVTT file, built from the script and voice timings without calling a model.

They're captions for deaf and hard-of-hearing viewers: narration in italics, on-screen dialogue with the
speaker's name, sound effects in brackets at their times, and the scene's ambience and music as it opens, by the
script's captions for them (their descriptions are prompts for a model, which viewers shouldn't read).
Shots are timed as the scene is put together (see scene_timeline), and a line lasts as long as its voice take. A line
or an effect the clip makes is captioned where the scene's editing marks that the clip has it (see heard_line).
"""

import html
import textwrap

from server.production.captions import Cue, render_webvtt
from server.production.names import names
from server.production.steps.base_step import Plan, Step, StepError, StepOutput
from server.production.steps.lipsync_step import LipSyncStep
from server.production.target import Target
from server.production.timing import (
    BedTime,
    bed_time,
    check_effect_fits,
    heard_effect,
    heard_line,
    kept_effects,
    line_dependencies,
    scene_timeline,
    shot_edit,
)

# How long the scene's ambience and music are captioned for as it opens.
OPENING_CAPTION_SECONDS = 3.0
# Characters per caption line, a common subtitling limit.
LINE_WIDTH = 42


class SubtitlesStep(Step):
    NAME = "subtitles"
    LABEL = "Subtitles"
    MODEL_TYPE = None
    SCOPE = "scene"
    EXTENSION = ".vtt"
    # The cues are timed by the shots' clips (see affected_by).
    REQUIRES = ("script", "video")
    DELIVERABLE = True

    def targets(self, ctx):
        return [Target.for_scene(ctx.current_scene.number)]

    def dependencies(self, ctx, target):
        # Line timings come from the lines' takes.
        lines = [
            dependency
            for shot in ctx.shots()
            for dependency in line_dependencies(ctx, Target.for_shot(target.scene_number, shot.assigned_id))
        ]
        return [("script", target), *lines]

    def affected_by(self, ctx, target):
        # The cues are timed by each shot's clip as made (read from its file), lip-synced where it is, so another take
        # of either can move them.
        makers = [ctx.workflow.picture.NAME, *([LipSyncStep.NAME] if ctx.workflow.uses(LipSyncStep.NAME) else [])]
        shots = [
            (maker, Target.for_shot(target.scene_number, shot.assigned_id)) for shot in ctx.shots() for maker in makers
        ]
        return [*self.dependencies(ctx, target), *shots]

    def plan(self, ctx, target):
        script = ctx.script()
        cues = []
        timeline = scene_timeline(ctx, target.scene_number)
        for time in timeline.shots:
            shot = time.shot
            played = shot_edit(ctx, shot)
            # A workflow without lines has nothing said, whatever the script has.
            if shot.line and ctx.workflow.maker("line") is not None:
                heard = heard_line(ctx, target.scene_number, shot, played)
                if heard is None:
                    name = ctx.shot_name(shot.assigned_id)
                    raise StepError(f"{name} has no voice take yet, so its line can't be timed")
                start = time.at(heard.start)
                cues.append(_cue(shot.assigned_id, start, start + heard.seconds, _line_text(ctx, shot)))
            for effect in kept_effects(ctx, shot) if ctx.workflow.maker("effect") is not None else []:
                check_effect_fits(ctx, effect, shot, time.clip_seconds, played)
                heard = heard_effect(effect, played)
                start = time.at(heard.start)
                # An effect played from a track may have no description.
                if effect.description.strip():
                    cues.append(_cue(effect.assigned_id, start, start + heard.seconds, _caption(effect.description)))

        # From when each comes in: with the picture, after any black held before it, unless it's edited to another time.
        editing = ctx.current_scene.editing
        if script.ambience.needed and script.ambience.caption.strip() and ctx.workflow.maker("ambience"):
            start, end = _opening(bed_time(timeline, editing.ambience))
            cues.append(_cue("ambience", start, end, _caption(script.ambience.caption)))
        if script.music.needed and ctx.workflow.maker("music"):
            start, end = _opening(bed_time(timeline, editing.music))
            cues.append(_cue("music", start, end, _caption(script.music.caption.strip() or "Music", music=True)))
        if not cues:
            return Plan(skip_reason=f"The {names().scene} has no lines or sounds to caption")
        cues.sort(key=lambda cue: (cue["start"], cue["id"]))
        # The cues are the whole output, so any change to a line or a timing makes the file stale.
        return Plan(params={"cues": cues})

    def produce(self, ctx, target, plan):
        return StepOutput(render_webvtt([Cue(**cue) for cue in plan.params["cues"]]).encode())


def _opening(bed: BedTime) -> tuple[float, float]:
    """When a bed is captioned: as it comes in, for OPENING_CAPTION_SECONDS or as long as it plays."""
    return bed.start, bed.start + max(min(OPENING_CAPTION_SECONDS, bed.end - bed.start), 0)


def _line_text(ctx, shot) -> str:
    """On-screen dialogue starts with the speaker's name; narration is in italics."""
    if shot.line_kind == "dialogue":
        speaker = ctx.project.character(shot.speaker)
        name = speaker.name if speaker else shot.speaker
        return _wrap(f"{name.upper()}: {shot.line}")
    return f"<i>{_wrap(shot.line)}</i>"


def _caption(text: str, *, music: bool = False) -> str:
    return _wrap(f"♪ {text} ♪" if music else f"[{text}]")


def _wrap(text: str) -> str:
    """Break text into lines of at most LINE_WIDTH visible characters, then escape it for WebVTT."""
    lines = textwrap.wrap(text, LINE_WIDTH) or [text]
    return "\n".join(html.escape(line, quote=False) for line in lines)


def _cue(cue_id: str, start: float, end: float, text: str) -> dict:
    return {"id": cue_id, "start": round(start, 3), "end": round(end, 3), "text": text}
