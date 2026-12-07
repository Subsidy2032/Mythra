"""What a scene's editor shows and saves: the scene laid out along its timeline, with the takes it plays, and the
checks an edit has to pass before it's kept.

The edits are the scene's Editing: transitions, where the music and ambience play, and, for each shot's video take,
its trims and when its line and sound effects start and how loud they are. The script plans when lines and effects
start; an edit moves them against one take's picture and leaves the script as it is. Sounds the workflow makes with
the picture are in its clip: they can't be moved, and only the clip sound's level is edited, but where the clip has
them can be marked, for their captions, and an effect left out of them. None of it is something a model is asked,
except a lip-synced line's start: the mouth moves when the line is heard, so moving it needs lip sync again.
"""

from dataclasses import dataclass

from server.production.models import Cut, Editing, required
from server.production.steps.assembly_step import has_line, picture_step
from server.production.target import Target
from server.production.timing import (
    BedTime,
    bed_problems,
    bed_time,
    clip_take,
    effect_edit,
    effect_problems,
    effect_removed,
    effect_seconds,
    effect_start,
    heard_effect,
    heard_line,
    lay_out,
    line_seconds,
    line_start,
    take_edit,
)


@dataclass(frozen=True)
class LineItem:
    """A shot's spoken line: when it starts, in seconds from the start of the shot's clip (as the shot's video take
    in use is edited, and as the script plans it), and its voice take in use with how long it lasts (None until it's
    made)."""

    start: float
    planned_start: float
    take: int | None
    seconds: float | None
    # In dB over the level lines are mixed at.
    gain_db: float
    # Whether the shot's picture is lip-synced to it, so moving it needs lip sync again.
    lip_synced: bool
    # Whether the clip says it (the workflow makes lines with the picture): it can't be moved or leveled on its own (the
    # clip sound's level is its). start and seconds are then where the video take's edit marks that the clip says it,
    # which its caption shows, and planned_start and planned_seconds where the script plans it, for as long as its
    # words take.
    in_picture: bool = False
    planned_seconds: float | None = None


@dataclass(frozen=True)
class EffectItem:
    """A sound effect of a shot: when it starts, in seconds from the start of the shot's clip (as the shot's video take
    in use is edited, and as the script plans it), and its take in use (None until it's made) with how long its whole
    sound lasts, or is planned to; and, as the shot's video take in use is edited, what's trimmed off its start and
    end, how long it fades out, its level over the mix's, and whether it's removed."""

    id: str
    description: str
    start: float
    planned_start: float
    take: int | None
    seconds: float
    trim_start: float
    trim_end: float
    fade_out: float
    gain_db: float
    removed: bool
    # Whether it's part of the clip's sound (the workflow makes effects with the picture): it plays where the clip
    # has it, so it can't be moved, trimmed or leveled on its own, and removing it only leaves it out of the captions.
    # start and seconds are then where the video take's edit marks that the clip has it, which its caption shows, and
    # planned_start and planned_seconds where the script plans it.
    in_picture: bool = False
    planned_seconds: float = 0


@dataclass(frozen=True)
class ClipSoundItem:
    """The sound a shot's clip was made with: what kinds of the scene's sound it has (lines, effects, ambience,
    music) and its level in dB over the mix's, as the shot's video take in use is edited."""

    kinds: list[str]
    gain_db: float


@dataclass(frozen=True)
class ShotItem:
    """A shot in the scene: when it starts and how long it plays, out of its whole clip, with what's trimmed off its
    start and end; how it begins after the shot before it (None for the first); its picture, the take in use of
    picture_step (None until it's made); and the video take what's edited about it belongs to (see clip_take; None
    until there's one, when it can't be edited)."""

    id: str
    start: float
    seconds: float
    clip_seconds: float
    trim_start: float
    trim_end: float
    cut: Cut | None
    picture_step: str
    picture_take: int | None
    video_take: int | None
    line: LineItem | None
    effects: list[EffectItem]
    # None when the workflow makes all the scene's sound on its own, so the clip is silent.
    sound: ClipSoundItem | None = None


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
        video_take = clip_take(ctx, scene, shot)
        edit = take_edit(ctx, shot, video_take)
        picture = picture_step(ctx, target)
        line = None
        if has_line(ctx, target):
            voice = ctx.selected_take(required(ctx.workflow.made_alone("line"), "No lines").NAME, target)
            line = LineItem(
                start=line_start(shot, edit),
                planned_start=shot.line_start_seconds,
                take=voice.number if voice else None,
                seconds=voice.duration_seconds if voice else None,
                gain_db=edit.line_gain_db,
                lip_synced=picture == "lipsync",
            )
        elif ctx.workflow.in_picture("line") and shot.line:
            heard = required(heard_line(ctx, scene, shot, edit), "A line the clip says is as long as its words")
            line = LineItem(
                start=heard.start,
                planned_start=shot.line_start_seconds,
                take=None,
                seconds=heard.seconds,
                gain_db=0,
                lip_synced=False,
                in_picture=True,
                planned_seconds=line_seconds(ctx, target),
            )
        effects = []
        effect_step = ctx.workflow.made_alone("effect")
        in_picture = ctx.workflow.in_picture("effect")
        for effect in shot.sounds if effect_step is not None or in_picture else []:
            take = None if effect_step is None else ctx.selected_take(
                effect_step.NAME, Target.for_effect(scene, shot.assigned_id, effect.assigned_id)
            )
            cut = effect_edit(edit, effect)
            heard = heard_effect(effect, edit)
            effects.append(EffectItem(
                id=effect.assigned_id,
                description=effect.description,
                start=heard.start if in_picture else effect_start(effect, edit),
                planned_start=effect.start_seconds,
                take=take.number if take else None,
                seconds=heard.seconds if in_picture else effect_seconds(ctx, scene, shot, effect),
                trim_start=cut.trim_start_seconds,
                trim_end=cut.trim_end_seconds,
                fade_out=cut.fade_out_seconds,
                gain_db=cut.gain_db,
                removed=effect_removed(edit, effect),
                in_picture=in_picture,
                planned_seconds=effect.duration_seconds,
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
            video_take=video_take,
            line=line,
            effects=effects,
            sound=ClipSoundItem(list(kinds), edit.sound_gain_db) if (kinds := ctx.workflow.picture_sounds()) else None,
        ))

    def bed(kind: str, needed: bool, loop: bool) -> BedItem | None:
        step = ctx.workflow.made_alone(kind)
        if not needed or step is None:
            return None
        take = ctx.selected_take(step.NAME, Target.for_scene(scene))
        place = bed_time(laid_out, getattr(editing, kind))
        return BedItem(step.NAME, take.number if take else None, take.duration_seconds if take else None, loop, place)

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
    beds = [kind for kind in ("music", "ambience") if ctx.workflow.made_alone(kind) is not None]
    return [
        *effect_problems(ctx, laid_out),
        *[problem for kind in beds for problem in bed_problems(laid_out, kind, getattr(editing, kind))],
    ]
