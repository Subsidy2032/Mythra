"""Captions for a scene as a WebVTT file, built from the script and voice timings without calling a model.

They're captions for deaf and hard-of-hearing viewers: narration in italics, on-screen dialogue with the
speaker's name, sound effects in brackets at their times, and the scene's ambience and music as it opens, by the
script's captions for them (their descriptions are prompts for a model, which viewers shouldn't read).
Shots are timed as the scene is put together (see scene_timeline), and a line lasts as long as its voice take.
"""

import html
import textwrap

from server.production.captions import Cue, render_webvtt
from server.production.steps.base_step import Plan, Step, StepError, StepOutput
from server.production.steps.video_step import check_effect_fits, scene_timeline, voice_seconds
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
    DELIVERABLE = True

    def targets(self, ctx):
        return [Target.for_scene(ctx.current_scene.number)]

    def dependencies(self, ctx, target):
        # Line timings come from the voice takes.
        voices = [("voice", Target.for_shot(target.scene_number, shot.assigned_id)) for shot in ctx.shots()]
        return [("script", target), *voices]

    def plan(self, ctx, target):
        script = ctx.script()
        cues = []
        timeline = scene_timeline(ctx, target.scene_number)
        for time in timeline.shots:
            shot, offset = time.shot, time.start
            if shot.line:
                duration = voice_seconds(ctx, Target.for_shot(target.scene_number, shot.assigned_id))
                if duration is None:
                    raise StepError(f"{shot.id} has no voice take yet, so its line can't be timed")
                start = offset + shot.line_start_seconds
                cues.append(_cue(shot.assigned_id, start, start + duration, _line_text(ctx, shot)))
            for effect in shot.sounds:
                check_effect_fits(effect, shot, time.seconds)
                start, end = offset + effect.start_seconds, offset + effect.start_seconds + effect.duration_seconds
                # An effect played from a track may have no description.
                if effect.description.strip():
                    cues.append(_cue(effect.assigned_id, start, end, _caption(effect.description)))

        # From when the picture starts, after any black held before it.
        start = timeline.picture_start
        opening = start + min(OPENING_CAPTION_SECONDS, timeline.picture_end - start)
        if script.ambience.needed and script.ambience.caption.strip():
            cues.append(_cue("ambience", start, opening, _caption(script.ambience.caption)))
        if script.music.needed:
            cues.append(_cue("music", start, opening, _caption(script.music.caption.strip() or "Music", music=True)))
        if not cues:
            return Plan(skip_reason="The scene has no lines or sounds to caption")
        cues.sort(key=lambda cue: (cue["start"], cue["id"]))
        # The cues are the whole output, so any change to a line or a timing makes the file stale.
        return Plan(params={"cues": cues})

    def produce(self, ctx, target, plan):
        return StepOutput(render_webvtt([Cue(**cue) for cue in plan.params["cues"]]).encode())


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
