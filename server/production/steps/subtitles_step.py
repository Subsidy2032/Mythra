"""Captions for a scene as a WebVTT file, built from the script and voice timings without calling a model.

They're captions for deaf and hard-of-hearing viewers: narration in italics, on-screen dialogue with the
speaker's name, sound effects in brackets at their times, and the scene's ambience and music as it opens.
Each shot starts where the previous shot's clip ends, and a line lasts as long as its voice take.
"""

import html
import textwrap

from server.production.steps.base_step import Plan, Step, StepError, StepOutput
from server.production.steps.video_step import shot_seconds, voice_seconds
from server.production.target import Target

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
    AFTER = "music"
    BEFORE = None

    def targets(self, ctx):
        return [Target.for_scene(ctx.current_scene.number)]

    def dependencies(self, ctx, target):
        # Line timings come from the voice takes.
        voices = [("voice", Target.for_shot(target.scene_number, shot.assigned_id)) for shot in ctx.shots()]
        return [("script", target), *voices]

    def plan(self, ctx, target):
        script = ctx.script()
        cues = []
        offset = 0.0
        for shot in script.shots:
            clip = shot_seconds(ctx, target.scene_number, shot.assigned_id)
            if shot.line:
                duration = voice_seconds(ctx, Target.for_shot(target.scene_number, shot.assigned_id))
                if duration is None:
                    raise StepError(f"{shot.id} has no voice take yet, so its line can't be timed")
                cues.append(_cue(shot.assigned_id, offset, offset + duration, _line_text(ctx, shot)))
            for effect in shot.sounds:
                if effect.start_seconds >= clip:
                    raise StepError(
                        f"{effect.id} starts at {effect.start_seconds:g}s but {shot.id}'s clip is {clip}s; "
                        "move it or shorten the shot"
                    )
                start, end = offset + effect.start_seconds, offset + effect.start_seconds + effect.duration_seconds
                cues.append(_cue(effect.assigned_id, start, end, _caption(effect.description)))
            offset += clip

        opening = min(OPENING_CAPTION_SECONDS, offset)
        if script.ambience.needed:
            cues.append(_cue("ambience", 0, opening, _caption(script.ambience.description)))
        if script.music.needed:
            cues.append(_cue("music", 0, opening, _caption(script.music.description, music=True)))
        if not cues:
            return Plan(skip_reason="The scene has no lines or sounds to caption")
        cues.sort(key=lambda cue: (cue["start"], cue["id"]))
        # The cues are the whole output, so any change to a line or a timing makes the file stale.
        return Plan(params={"cues": cues})

    def produce(self, ctx, target, plan):
        return StepOutput(render_webvtt(plan.params["cues"]).encode())


def render_webvtt(cues: list[dict]) -> str:
    blocks = ["WEBVTT"]
    for cue in cues:
        blocks.append(f"{cue['id']}\n{_timestamp(cue['start'])} --> {_timestamp(cue['end'])}\n{cue['text']}")
    return "\n\n".join(blocks) + "\n"


def _line_text(ctx, shot) -> str:
    """On-screen dialogue starts with the speaker's name; narration is in italics."""
    if shot.line_kind == "dialogue":
        speaker = ctx.project.character(shot.speaker)
        name = speaker.name if speaker else shot.speaker
        return _wrap(f"{name.upper()}: {shot.line}")
    return f"<i>{_wrap(shot.line)}</i>"


def _caption(description: str, *, music: bool = False) -> str:
    return _wrap(f"♪ {description} ♪" if music else f"[{description}]")


def _wrap(text: str) -> str:
    """Break text into lines of at most LINE_WIDTH visible characters, then escape it for WebVTT."""
    lines = textwrap.wrap(text, LINE_WIDTH) or [text]
    return "\n".join(html.escape(line, quote=False) for line in lines)


def _cue(cue_id: str, start: float, end: float, text: str) -> dict:
    return {"id": cue_id, "start": round(start, 3), "end": round(end, 3), "text": text}


def _timestamp(seconds: float) -> str:
    milliseconds = round(seconds * 1000)
    hours, milliseconds = divmod(milliseconds, 3_600_000)
    minutes, milliseconds = divmod(milliseconds, 60_000)
    secs, milliseconds = divmod(milliseconds, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{milliseconds:03d}"
