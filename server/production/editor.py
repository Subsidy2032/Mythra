"""What a scene's editor shows and saves: the scene laid out along its timeline, with the takes it plays, and the
checks an edit has to pass before it's kept.

The edits are the scene's Editing (trims, levels, where the music and ambience play, transitions) and, in its script,
when each line and sound effect starts. None of them is something a model is asked, except a lip-synced line's
start: the mouth moves when the line is heard, so moving it needs lip sync again.
"""

from dataclasses import dataclass

from server.production.models import Cut, Editing, Script
from server.production.steps.assembly_step import has_line, picture_step
from server.production.steps.base_step import StepError
from server.production.steps.video_step import (
    BedTime,
    bed_problems,
    bed_time,
    effect_edit,
    effect_problems,
    effect_seconds,
    lay_out,
    shot_edit,
    shot_seconds,
    shot_seconds_with_line_at,
)
from server.production.target import Target


@dataclass(frozen=True)
class LineItem:
    """A shot's spoken line: when it starts, in seconds from the start of the shot's clip, and its voice take in use
    with how long it lasts (None until it's made)."""

    start: float
    take: int | None
    seconds: float | None
    # In dB over the level lines are mixed at.
    gain_db: float
    # Whether the shot's picture is lip-synced to it, so moving it needs lip sync again.
    lip_synced: bool


@dataclass(frozen=True)
class EffectItem:
    """A sound effect of a shot: when it starts, in seconds from the start of the shot's clip, and its take in use
    (None until it's made) with how long its whole sound lasts, or is planned to; what's trimmed off its start and
    end, how long it fades out, and its level over the mix's."""

    id: str
    description: str
    start: float
    take: int | None
    seconds: float
    trim_start: float
    trim_end: float
    fade_out: float
    gain_db: float


@dataclass(frozen=True)
class ShotItem:
    """A shot in the scene: when it starts and how long it plays, out of its whole clip, with what's trimmed off its
    start and end; how it begins after the shot before it (None for the first); and its picture, the take in use of
    picture_step (None until it's made)."""

    id: str
    start: float
    seconds: float
    clip_seconds: float
    trim_start: float
    trim_end: float
    cut: Cut | None
    picture_step: str
    picture_take: int | None
    line: LineItem | None
    effects: list[EffectItem]


@dataclass(frozen=True)
class BedItem:
    """The scene's music, or its ambience: its take in use (None until it's made) with how long its file lasts
    (None when that isn't recorded), whether it repeats to fill its place, and where it plays (see BedTime)."""

    step: str
    take: int | None
    seconds: float | None
    loop: bool
    place: BedTime


@dataclass(frozen=True)
class Timeline:
    """A scene as its editor shows it. problems: what keeps it from being put together as it's edited now."""

    seconds: float
    picture_start: float
    picture_end: float
    # When the end card comes in and goes (both the picture's end without one).
    card_start: float
    card_end: float
    shots: list[ShotItem]
    # None for one the script doesn't ask for.
    music: BedItem | None
    ambience: BedItem | None
    editing: Editing
    problems: list[str]


def timeline(ctx, scene: int) -> Timeline:
    """The scene along its timeline. Raises StepError while it has no script, or a shot's clip length can't be worked
    out."""
    laid_out, problems = lay_out(ctx, scene)
    editing = ctx.current_scene.editing
    script = ctx.script()
    shots = []
    for time in laid_out.shots:
        shot = time.shot
        target = Target.for_shot(scene, shot.assigned_id)
        edit = shot_edit(ctx, shot)
        picture = picture_step(ctx, target)
        line = None
        if has_line(ctx, target):
            voice = ctx.selected_take("voice", target)
            line = LineItem(
                start=shot.line_start_seconds,
                take=voice.number if voice else None,
                seconds=voice.duration_seconds if voice else None,
                gain_db=edit.line_gain_db,
                lip_synced=picture == "lipsync",
            )
        effects = []
        for effect in shot.sounds:
            take = ctx.selected_take("sound_effect", Target.for_effect(scene, shot.assigned_id, effect.assigned_id))
            cut = effect_edit(ctx, effect)
            effects.append(EffectItem(
                id=effect.assigned_id,
                description=effect.description,
                start=effect.start_seconds,
                take=take.number if take else None,
                seconds=effect_seconds(ctx, scene, shot, effect),
                trim_start=cut.trim_start_seconds,
                trim_end=cut.trim_end_seconds,
                fade_out=cut.fade_out_seconds,
                gain_db=cut.gain_db,
            ))
        picture_take = ctx.selected_take(picture, target)
        shots.append(ShotItem(
            id=shot.assigned_id,
            start=round(time.start, 3),
            seconds=time.seconds,
            clip_seconds=time.clip_seconds,
            trim_start=edit.trim_start_seconds,
            trim_end=edit.trim_end_seconds,
            cut=time.cut,
            picture_step=picture,
            picture_take=picture_take.number if picture_take else None,
            line=line,
            effects=effects,
        ))

    def bed(step: str, needed: bool, loop: bool) -> BedItem | None:
        if not needed:
            return None
        take = ctx.selected_take(step, Target.for_scene(scene))
        place = bed_time(laid_out, getattr(editing, step))
        return BedItem(step, take.number if take else None, take.duration_seconds if take else None, loop, place)

    return Timeline(
        seconds=round(laid_out.seconds, 3),
        picture_start=laid_out.picture_start,
        picture_end=round(laid_out.picture_end, 3),
        card_start=round(laid_out.card_start, 3),
        card_end=round(laid_out.card_end, 3),
        shots=shots,
        music=bed("music", script.music.needed, False),
        ambience=bed("ambience", script.ambience.needed, True),
        editing=editing,
        problems=problems + _sound_problems(ctx, laid_out),
    )


def edit_problems(ctx, scene: int) -> list[str]:
    """What keeps the scene from being put together as it's edited: trims, transitions and an end card that don't fit
    (see lay_out), effects that start outside what their shot plays or are trimmed away, and music or ambience that
    goes out before it comes in."""
    laid_out, problems = lay_out(ctx, scene)
    return problems + _sound_problems(ctx, laid_out)


def _sound_problems(ctx, laid_out) -> list[str]:
    editing = ctx.current_scene.editing
    return [
        *effect_problems(ctx, laid_out),
        *bed_problems(laid_out, "music", editing.music),
        *bed_problems(laid_out, "ambience", editing.ambience),
    ]


def move_sounds(ctx, scene: int, line_starts: dict[str, float], effect_starts: dict[str, float]) -> Script:
    """The scene's script with lines (by shot ID) and sound effects (by effect ID) starting at new times, in seconds
    from the start of their shot's clip; the same script when none moves. Raises LookupError for a shot or effect the
    script doesn't have, and ValueError for a shot without a line, or a line whose new start would change how long
    its shot's clip is: that makes the shot's video again, which editing never does."""
    script = ctx.script()
    moved = script.model_copy(deep=True)
    shots = {shot.assigned_id: shot for shot in moved.shots}
    effects = {effect.assigned_id: effect for shot in moved.shots for effect in shot.sounds}
    for shot_id, start in line_starts.items():
        shot = shots.get(shot_id)
        if shot is None:
            raise LookupError(f"Scene {scene}'s script has no shot {shot_id!r}")
        if not shot.line:
            raise ValueError(f"{shot_id} has no line to move")
        if start != shot.line_start_seconds:
            _check_line_fits(ctx, scene, shot_id, start)
            shot.line_start_seconds = start
    for effect_id, start in effect_starts.items():
        effect = effects.get(effect_id)
        if effect is None:
            raise LookupError(f"Scene {scene}'s script has no sound effect {effect_id!r}")
        effect.start_seconds = start
    return script if moved == script else moved


def _check_line_fits(ctx, scene: int, shot_id: str, start: float) -> None:
    clip = shot_seconds(ctx, scene, shot_id)
    try:
        needed = shot_seconds_with_line_at(ctx, scene, shot_id, start)
    except StepError:
        needed = None
    if needed != clip:
        raise ValueError(
            f"{shot_id}'s line can't start at {start:g}s: its clip is {clip}s, and the line would need "
            f"{'a longer one' if needed is None else f'one of {needed}s'}, so its video would be made again. Change "
            "it in the script editor if that's what you want"
        )
