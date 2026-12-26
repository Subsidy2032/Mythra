"""Where things play in a scene: each shot's clip length, the shots laid out with their trims and transitions, its
lines and sound effects within their shots, and its music and ambience; read by the steps that time their outputs to
the scene (sound effects, music, ambience, subtitles, assembly), lip sync and the editor.

The shot's picture comes from the workflow's picture step (its video) and its line from whichever step the workflow
has make lines (see LineMaker), so nothing here names them.
"""

from dataclasses import dataclass

from server.clients.video_files import video_length
from server.constants.ai_platforms import Model
from server.production.audio import InvalidAudioError, read_audio
from server.production.models import (
    BED_FADE_SECONDS,
    LINE_PAUSE_SECONDS,
    MIN_EFFECT_SECONDS,
    MIN_SHOT_SECONDS,
    WORDS_PER_SECOND,
    BedEdit,
    Cut,
    Edge,
    EffectEdit,
    EndCard,
    Heard,
    Shot,
    ShotEdit,
    SoundEffect,
    Take,
)
from server.production.names import names
from server.production.steps.base_step import LineMaker, Step, StepError
from server.production.target import Target


def shot_seconds(ctx, scene: int, shot_id: str) -> int:
    """Length of a shot's clip: the shortest the chosen video model offers that fits the shot's spoken line and the
    length its script plans."""
    target = Target.for_shot(scene, shot_id)
    return clip_seconds(ctx.model(ctx.workflow.picture), line_end(ctx, target), ctx.shot(target).seconds)


# A clip read from its file within this of a whole second is that whole second: models make clips of whole seconds,
# give or take a frame, and a scene laid out from them stays as it was planned (and as scenes put together before
# clips were read recorded it).
_WHOLE_SECOND = 0.15
# How long each picture file is (see _file_seconds), by its content hash: a file never changes, so it's read once.
_file_lengths: dict[str, float | None] = {}


def clip_in_use_seconds(ctx, scene: int, shot: Shot) -> float:
    """How long a shot's clip is: the picture in use (its lip-synced clip, else its video), read from its file, or as
    it's planned (shot_seconds) until there's one, or when it can't be read. A video made before the shot's length
    changed keeps its own length until it's made again: the scene is laid out from what it shows."""
    target = Target.for_shot(scene, shot.assigned_id)
    take = _lip_sync_in_use(ctx, target) or ctx.selected_take(ctx.workflow.picture.NAME, target)
    seconds = _file_seconds(ctx, take) if take is not None and take.media_key else None
    return shot_seconds(ctx, scene, shot.assigned_id) if seconds is None else seconds


def clip_take(ctx, scene: int, shot: Shot) -> int | None:
    """The number of the video take a shot's picture in use is: the one its lip-synced clip was made from, when it
    plays one that records it, else its video take in use; None until there's one. What's edited about the shot
    belongs to it (see shot_edit)."""
    target = Target.for_shot(scene, shot.assigned_id)
    lip_sync = _lip_sync_in_use(ctx, target)
    if lip_sync is not None:
        video = target.slot_key(ctx.workflow.picture.NAME)
        made_from = next((each.take for each in lip_sync.inputs or [] if each.output == video), None)
        if made_from is not None:
            return made_from
    take = ctx.selected_take(ctx.workflow.picture.NAME, target)
    return take.number if take else None


def _lip_sync_in_use(ctx, target: Target) -> Take | None:
    """The shot's lip-synced take in use, or None when it plays its video (or has no lip sync made yet, or its workflow
    has none)."""
    # Imported here: lip sync's step reads clip lengths from this one.
    from server.production.steps.lipsync_step import LipSyncStep, lip_synced

    if not ctx.workflow.uses(LipSyncStep.NAME):
        return None
    return ctx.selected_take(LipSyncStep.NAME, target) if lip_synced(ctx, target) else None


def _file_seconds(ctx, take) -> float | None:
    """How long a picture take's file plays, to the millisecond, or the whole second it's within _WHOLE_SECOND of;
    None when it can't be read."""
    if take.content_hash not in _file_lengths:
        length = video_length(ctx.store.media.path(take.media_key))
        seconds = None if length is None else length[0]
        if seconds is not None:
            whole = round(seconds)
            seconds = whole if whole > 0 and abs(seconds - whole) <= _WHOLE_SECOND else round(seconds, 3)
        _file_lengths[take.content_hash] = seconds
    return _file_lengths[take.content_hash]


def clips_seconds(ctx, scene: int) -> int:
    """The scene's shots' clips back to back: how long its music and ambience are made, so editing how the shots are put
    together never changes what a model makes."""
    return sum(shot_seconds(ctx, scene, shot.id) for shot in ctx.script().shots)


@dataclass(frozen=True)
class ShotTime:
    shot: Shot
    # When the shot starts in the scene, and how long it plays: its clip's length, less what's trimmed off it.
    start: float
    seconds: float
    # How it begins after the shot before it; None for the first shot.
    cut: Cut | None
    # How far into its clip the shot starts (what's trimmed off its start), and how long its whole clip is (see
    # clip_in_use_seconds).
    offset: float = 0
    clip_seconds: float = 0

    @property
    def end(self) -> float:
        return self.start + self.seconds

    def at(self, clip_time: float) -> float:
        """When a moment of the shot's clip (seconds from the clip's start, as lines and effects are timed) plays in
        the scene."""
        return self.start + clip_time - self.offset


@dataclass(frozen=True)
class SceneTimeline:
    """Where each shot's clip plays in the scene, with its transitions, its end card, and the black before and after
    it."""

    shots: list[ShotTime]
    opening: Edge
    ending: Edge
    end_card: EndCard | None = None

    @property
    def picture_start(self) -> float:
        return self.opening.black_seconds

    @property
    def picture_end(self) -> float:
        return self.shots[-1].end if self.shots else self.picture_start

    @property
    def card_start(self) -> float:
        """When the end card comes in (the picture's end without one)."""
        return self.picture_end - (self.end_card.over_seconds if self.end_card else 0)

    @property
    def card_end(self) -> float:
        """When the end card goes, after it's held past the picture (the picture's end without one)."""
        return self.picture_end + (self.end_card.after_seconds if self.end_card else 0)

    @property
    def seconds(self) -> float:
        """How long the whole scene runs, its end card and black included."""
        return self.card_end + self.ending.black_seconds

    def cut_after(self, index: int) -> Cut | None:
        """How the shot at index ends into the next one; None for the last shot."""
        return self.shots[index + 1].cut if index + 1 < len(self.shots) else None


@dataclass(frozen=True)
class BedTime:
    """Where the scene's music, or its ambience, plays in it: from start to end (seconds into the scene), starting
    offset seconds into its file, fading in and out over fade_in and fade_out; gain_db is over the mix's level."""

    start: float
    end: float
    offset: float
    fade_in: float
    fade_out: float
    gain_db: float


def bed_time(timeline: SceneTimeline, edit: BedEdit) -> BedTime:
    """Where a bed plays, as it's edited: under the whole picture and the end card held after it, fading with them,
    unless it's set otherwise; where it comes in or goes out at a time of its own, it fades over BED_FADE_SECONDS
    unless that's set too."""
    start = timeline.picture_start if edit.start_seconds is None else min(edit.start_seconds, timeline.seconds)
    end = timeline.card_end if edit.end_seconds is None else min(edit.end_seconds, timeline.seconds)
    fade_in, fade_out = edit.fade_in_seconds, edit.fade_out_seconds
    if fade_in is None:
        fade_in = timeline.opening.fade_seconds if edit.start_seconds is None else BED_FADE_SECONDS
    if fade_out is None:
        fade_out = picture_fade_out(timeline) if edit.end_seconds is None else BED_FADE_SECONDS
    return BedTime(start, end, edit.offset_seconds, fade_in, fade_out, edit.gain_db)


def picture_fade_out(timeline: SceneTimeline) -> float:
    """How long the scene's end fades out, which beds that go out with it fade over: the end card's fade out when
    it's held after the picture and has one, or the scene's fade out."""
    card = timeline.end_card
    if card and card.after_seconds and card.fade_out_seconds:
        return card.fade_out_seconds
    return timeline.ending.fade_seconds


def bed_problems(timeline: SceneTimeline, name: str, edit: BedEdit) -> list[str]:
    """What keeps a bed (by its name, such as "music") from playing as it's edited."""
    time = bed_time(timeline, edit)
    if time.end <= time.start:
        return [f"The {name} goes out at {time.end:g}s, before it comes in at {time.start:g}s"]
    return []


def scene_timeline(ctx, scene: int) -> SceneTimeline:
    """Each shot of the scene with its clip's place in it (see lay_out). Raises StepError when a trim or a transition
    doesn't fit."""
    timeline, problems = lay_out(ctx, scene)
    if problems:
        raise StepError(problems[0])
    return timeline


def lay_out(ctx, scene: int) -> tuple[SceneTimeline, list[str]]:
    """Each shot of the scene with its clip's place in it: after the black held before the scene, each plays its clip
    less what's trimmed off it, from where the previous shot ends, or that much earlier when it dissolves in. With
    what doesn't fit, which a scene can't be put together with: a shot keeps at least MIN_SHOT_SECONDS and its whole
    line, a transition takes at most half of each shot it touches, and a dissolve can't run over the line of the shot
    it leaves. Raises StepError when a shot's clip length can't be worked out at all."""
    editing = ctx.current_scene.editing
    problems: list[str] = []
    timeline: list[ShotTime] = []
    start = editing.opening.black_seconds
    for shot in ctx.script().shots:
        clip = clip_in_use_seconds(ctx, scene, shot)
        edit = shot_edit(ctx, shot)
        problems += _trim_problems(ctx, scene, shot, clip, edit)
        trimmed = edit.trim_start_seconds + edit.trim_end_seconds
        # An untrimmed shot keeps its clip's length as it is (a whole number), as scenes put together before trims
        # recorded it.
        seconds = clip if not trimmed else round(max(clip - trimmed, MIN_SHOT_SECONDS), 3)
        cut = None
        if timeline:
            before = timeline[-1]
            cut = editing.cuts.get(shot.assigned_id, Cut(kind="cut"))
            problems += _cut_problems(ctx, scene, before, shot, seconds, cut)
            if cut.kind == "dissolve":
                start -= cut.seconds
        timeline.append(ShotTime(shot, start, seconds, cut, edit.trim_start_seconds, clip))
        start += seconds
    if timeline:
        problems += _fade_problems(ctx, editing.opening, "fade in", timeline[0])
        problems += _fade_problems(ctx, editing.ending, "fade out", timeline[-1])
    if editing.end_card:
        problems += _card_problems(ctx, editing.end_card, timeline[-1] if timeline else None)
    return SceneTimeline(timeline, editing.opening, editing.ending, editing.end_card), problems


_WHOLE = ShotEdit()
_UNCUT = EffectEdit()


def _trim_problems(ctx, scene: int, shot: Shot, clip: float, edit: ShotEdit) -> list[str]:
    head, tail = edit.trim_start_seconds, edit.trim_end_seconds
    # A clip is made long enough for its line where the script plans it.
    if not head and not tail and edit.line_start_seconds is None and edit.line_heard is None:
        return []
    name = ctx.shot_name(shot.assigned_id)
    if clip - head - tail < MIN_SHOT_SECONDS:
        return [
            f"{name}'s clip is {clip}s and {head + tail:g}s is trimmed off it, but a shot keeps at least "
            f"{MIN_SHOT_SECONDS:g}s"
        ]
    if not shot.line:
        return []
    heard = heard_line(ctx, scene, shot, edit)
    start = line_start(shot, edit) if heard is None else heard.start
    end = None if heard is None else heard.end
    if start < head:
        return [
            f"{name}'s line starts {start:g}s into its clip, and {head:g}s is trimmed off its start; trim less, or "
            "move the line"
        ]
    if end is not None and end > clip - tail + _ROUNDING:
        if not tail:
            return [f"{name}'s line ends {end:.1f}s into its {clip}s clip, after it ends; move the line earlier"]
        return [
            f"{name}'s line ends {end:.1f}s into its {clip}s clip, and {tail:g}s is trimmed off its end; trim "
            "less, or move the line"
        ]
    return []


# Times are sent and saved to the millisecond.
_ROUNDING = 0.0005


def _cut_problems(ctx, scene: int, before: ShotTime, shot: Shot, seconds: float, cut: Cut) -> list[str]:
    # A fade through black spends half its length on each shot; a dissolve its whole length on both.
    if cut.kind == "cut":
        return []
    used = cut.seconds if cut.kind == "dissolve" else cut.seconds / 2
    name = "dissolve" if cut.kind == "dissolve" else "fade through black"
    into = ctx.shot_name(shot.assigned_id)
    for other, other_seconds in ((before.shot, before.seconds), (shot, seconds)):
        if used > other_seconds / 2:
            return [
                f"The {name} into {into} is {cut.seconds:g}s, but a transition can take at most half of a shot, "
                f"and {ctx.shot_name(other.assigned_id)}'s clip is {other_seconds:g}s"
            ]
    line = played_line_end(ctx, scene, before.shot, shot_edit(ctx, before.shot))
    # How long the shot it leaves plays after its line.
    after_line = None if line is None else before.seconds - (line - before.offset)
    if cut.kind == "dissolve" and after_line is not None and cut.seconds > after_line:
        return [
            f"The dissolve into {into} would start before {ctx.shot_name(before.shot.assigned_id)}'s line ends; "
            "shorten the dissolve to "
            f"{max(after_line, 0):.1f}s or less, or the line"
        ]
    return []


def _fade_problems(ctx, edge: Edge, name: str, time: ShotTime) -> list[str]:
    if edge.fade_seconds > time.seconds / 2:
        return [
            f"The scene's {name} is {edge.fade_seconds:g}s, but a fade can take at most half of a shot, and "
            f"{ctx.shot_name(time.shot.assigned_id)}'s clip is {time.seconds:g}s"
        ]
    return []


def _card_problems(ctx, card: EndCard, last: ShotTime | None) -> list[str]:
    if ctx.project.graphic(card.graphic) is None:
        return [f"The end card's graphic {card.graphic!r} isn't in the {names().project}; choose another, or remove "
                "the card"]
    if not card.seconds:
        return ["The end card isn't shown: give it time over the end of the picture, after it, or both"]
    if last and card.over_seconds > last.seconds:
        return [
            f"The end card comes in {card.over_seconds:g}s before the picture ends, but "
            f"{ctx.shot_name(last.shot.assigned_id)}, the last "
            f"shot, plays {last.seconds:g}s"
        ]
    if card.fade_in_seconds + card.fade_out_seconds > card.seconds + _ROUNDING:
        return [
            f"The end card fades in over {card.fade_in_seconds:g}s and out over {card.fade_out_seconds:g}s, but it's "
            f"shown for {card.seconds:g}s"
        ]
    return []


def check_effect_fits(ctx, effect: SoundEffect, shot: Shot, clip: float, edit: ShotEdit = _WHOLE) -> None:
    """Raise StepError when the effect starts (as edit has it, or the script plans it; see heard_effect) after the
    shot's clip has ended, or in a part trimmed off it."""
    start = heard_effect(effect, edit).start
    name, shot_name = effect_name(shot, effect), ctx.shot_name(shot.assigned_id)
    if start >= clip:
        raise StepError(
            f"{name} starts at {start:g}s but {shot_name}'s clip is {clip}s; move it or shorten the shot"
        )
    if start < edit.trim_start_seconds or start >= clip - edit.trim_end_seconds:
        raise StepError(
            f"{name} starts {start:g}s into {shot_name}'s clip, in a part trimmed off it; move it or trim less"
        )


def check_effect_in_picture(ctx, scene: int, effect: SoundEffect, shot: Shot) -> None:
    """Raise StepError when an effect made on its own starts after its shot's clip has ended: its video in use, where
    that take's edit plays the effect (one it removes isn't checked), or while there's none, or a scene run would make
    it again, the clip as it's planned, where the script plans the effect. The run makes the video at its planned
    length, maybe at the same time as the effect, so the effect has to fit that one. What's trimmed off the clip is
    checked where the scene is put together."""
    picture = ctx.workflow.picture
    target = Target.for_shot(scene, shot.assigned_id)
    take = ctx.selected_take(picture.NAME, target)
    seconds = None
    if take is not None and take.media_key and not _made_again(ctx, picture, target):
        seconds = _file_seconds(ctx, take)
    if take is None or seconds is None:
        check_effect_fits(ctx, effect, shot, shot_seconds(ctx, scene, shot.assigned_id))
        return
    edit = take_edit(ctx, shot, take.number)
    if not effect_removed(edit, effect):
        whole = edit.model_copy(update={"trim_start_seconds": 0, "trim_end_seconds": 0})
        check_effect_fits(ctx, effect, shot, seconds, whole)


def _made_again(ctx, step: Step, target: Target) -> bool:
    """Whether a scene run would make a shot's output again: it isn't done (as Pipeline._state says), or something of
    the scene that it's made from isn't, such as a video's keyframe, whose new take puts the video out of date. The
    script isn't looked at, since everything waits for it, nor reference images, which a scene run doesn't make."""
    slot = ctx.slot(step.NAME, target)
    take = slot.selected_take()
    recorded = slot.skipped_hash if take is None else take.input_hash
    if slot.error is not None or recorded is None:
        return True
    if take is not None and (step.check_take(ctx, take) or step.outdated(ctx, take)):
        return True
    try:
        if not ctx.made_from(step, ctx.plan(step, target), recorded):
            return True
    except StepError:
        return True
    return any(
        _made_again(ctx, ctx.workflow.step(name), dependency)
        for name, dependency in step.dependencies(ctx, target)
        if name != "script" and not dependency.is_asset
    )


def effect_name(shot: Shot, effect: SoundEffect) -> str:
    """Such as "Effect 2": a sound effect by its place in its shot, as people number them (see Pipeline.numbering)."""
    return f"Effect {next(place for place, each in enumerate(shot.sounds, start=1) if each.id == effect.id)}"


def shot_edit(ctx, shot: Shot) -> ShotEdit:
    """What the scene's editing changes about a shot: that of its video take in use (see clip_take); nothing before
    there's one, or for a take it doesn't mention."""
    return take_edit(ctx, shot, clip_take(ctx, ctx.current_scene.number, shot))


def take_edit(ctx, shot: Shot, video_take: int | None) -> ShotEdit:
    """What the scene's editing changes about a shot as one of its video takes plays it. Edits of sounds the workflow
    makes with the picture are kept, for when they're made on their own again, but don't play: those sounds are where
    the clip has them (as the edit marks it; see heard_line and heard_effect). Those marks are kept too, unused, while
    the sounds are made on their own."""
    if video_take is None:
        return _WHOLE
    edit = ctx.current_scene.editing.shots.get(shot.assigned_id, {}).get(video_take, _WHOLE)
    changes: dict = {}
    if ctx.workflow.in_picture("line"):
        if edit.line_start_seconds is not None or edit.line_gain_db:
            changes |= {"line_start_seconds": None, "line_gain_db": 0}
    elif edit.line_heard is not None:
        changes["line_heard"] = None
    if ctx.workflow.in_picture("effect"):
        if edit.effects:
            changes["effects"] = {}
    elif edit.effects_heard or edit.effects_removed:
        changes |= {"effects_heard": {}, "effects_removed": []}
    return edit.model_copy(update=changes) if changes else edit


def line_start(shot: Shot, edit: ShotEdit) -> float:
    """When a shot's line starts, in seconds from the start of its clip: as edit moves it, or as the script plans it."""
    return shot.line_start_seconds if edit.line_start_seconds is None else edit.line_start_seconds


def effect_edit(edit: ShotEdit, effect: SoundEffect) -> EffectEdit:
    """What a shot's edit changes about one of its sound effects; nothing, for one it doesn't mention."""
    return edit.effects.get(effect.assigned_id, _UNCUT)


def effect_start(effect: SoundEffect, edit: ShotEdit) -> float:
    """When a sound effect starts, in seconds from the start of its shot's clip: as its shot's edit moves it, or as the
    script plans it."""
    start = effect_edit(edit, effect).start_seconds
    return effect.start_seconds if start is None else start


@dataclass(frozen=True)
class Span:
    """When a line or a sound effect is heard: from start, for seconds, both from the start of its shot's clip."""

    start: float
    seconds: float

    @property
    def end(self) -> float:
        return self.start + self.seconds


def heard_effect(effect: SoundEffect, edit: ShotEdit) -> Span:
    """When a sound effect is heard as its shot's edit plays it, which its caption shows: where edit marks that the
    clip has it, for one the workflow makes with the picture (see take_edit), else from where it starts (see
    effect_start) for as long as the script plans it, less what's trimmed off it."""
    heard = edit.effects_heard.get(effect.assigned_id)
    if heard is not None:
        return Span(heard.start_seconds, heard.seconds)
    cut = effect_edit(edit, effect)
    trimmed = cut.trim_start_seconds + cut.trim_end_seconds
    seconds = max(effect.duration_seconds - trimmed, MIN_EFFECT_SECONDS) if trimmed else effect.duration_seconds
    return Span(effect_start(effect, edit), seconds)


def effect_removed(edit: ShotEdit, effect: SoundEffect) -> bool:
    """Whether a shot's edit (see take_edit) removes one of its sound effects: one made on its own from the scene and
    its captions, one the clip makes from its captions (it stays in the clip's sound)."""
    return effect_edit(edit, effect).removed or effect.assigned_id in edit.effects_removed


def kept_effects(ctx, shot: Shot) -> list[SoundEffect]:
    """The shot's sound effects that the scene plays and captions: all but those the edit of its video take
    removes."""
    edit = shot_edit(ctx, shot)
    return [effect for effect in shot.sounds if not effect_removed(edit, effect)]


def effect_seconds(ctx, scene: int, shot: Shot, effect: SoundEffect) -> float:
    """How long a sound effect's whole sound lasts: its take in use, read from its file when the take doesn't say
    (models don't always make the length they're asked for), or as its script plans until there's one."""
    maker = ctx.workflow.made_alone("effect")
    take = None if maker is None else ctx.selected_take(
        maker.NAME, Target.for_effect(scene, shot.assigned_id, effect.assigned_id)
    )
    if take is None:
        return effect.duration_seconds
    if take.duration_seconds:
        return take.duration_seconds
    try:
        return read_audio(ctx.read_media(take))[1]
    except (InvalidAudioError, OSError):
        return effect.duration_seconds


def effect_problems(ctx, timeline: SceneTimeline) -> list[str]:
    """Each sound effect that starts outside what its shot plays of its clip, as check_effect_fits says it, or that's
    trimmed to less than MIN_EFFECT_SECONDS; a removed one isn't played, so it can be anywhere. Effects made with the
    picture play where it has them, so all that's edited about them is where they're marked as heard, which has to be
    within the clip, and whether they're captioned (a removed one can be anywhere too)."""
    in_picture = ctx.workflow.in_picture("effect")
    if ctx.workflow.made_alone("effect") is None and not in_picture:
        return []
    scene = ctx.current_scene.number
    problems = []
    for time in timeline.shots:
        played = shot_edit(ctx, time.shot)
        for effect in kept_effects(ctx, time.shot):
            edit = effect_edit(played, effect)
            try:
                check_effect_fits(ctx, effect, time.shot, time.clip_seconds, played)
            except StepError as error:
                problems.append(str(error))
            if in_picture:
                heard = played.effects_heard.get(effect.assigned_id)
                name = f"{effect_name(time.shot, effect)} of {ctx.shot_name(time.shot.assigned_id)}"
                problems += _heard_problems(name, time.clip_seconds, heard)
                continue
            trimmed = edit.trim_start_seconds + edit.trim_end_seconds
            seconds = effect_seconds(ctx, scene, time.shot, effect)
            if trimmed and seconds - trimmed < MIN_EFFECT_SECONDS - _ROUNDING:
                problems.append(
                    f"{effect_name(time.shot, effect)} of {ctx.shot_name(time.shot.assigned_id)} lasts "
                    f"{round(seconds, 2):g}s and {trimmed:g}s is trimmed off it, but an effect keeps "
                    f"at least {MIN_EFFECT_SECONDS:g}s"
                )
    return problems


def _heard_problems(name: str, clip: float, heard: Heard | None) -> list[str]:
    """That a sound the clip has (by its name, such as "Effect 1 of Shot 2") is marked as heard past the clip's end."""
    if heard is None or heard.end_seconds <= clip + _ROUNDING:
        return []
    return [f"{name} is marked as heard until {heard.end_seconds:g}s into its clip, but the clip is {clip:g}s"]


def line_maker(ctx) -> LineMaker | None:
    """The step that makes the project's lines, or None for a workflow without them."""
    maker = ctx.workflow.maker("line")
    return maker if isinstance(maker, LineMaker) else None


def line_seconds(ctx, target: Target) -> float | None:
    """How long the shot's spoken line lasts, as the step that makes it says (see LineMaker): None for a shot without
    one, while it isn't known, or in a workflow without lines."""
    maker = line_maker(ctx)
    return None if maker is None else maker.line_seconds(ctx, target)


def line_dependencies(ctx, target: Target) -> list[tuple[str, Target]]:
    """What has to be done before the shot's line's length is known (see LineMaker.line_dependencies)."""
    maker = line_maker(ctx)
    return [] if maker is None else maker.line_dependencies(ctx, target)


def estimated_line_seconds(line: str) -> float:
    """How long a line takes to say, from its words, with a short pause after it: for a line no voice take times."""
    return round(len(line.split()) / WORDS_PER_SECOND + LINE_PAUSE_SECONDS, 3)


def line_end(ctx, target: Target) -> float | None:
    """How far into the shot its spoken line ends as the script plans it, which its clip is made long enough for, or
    None when the shot has no spoken line."""
    seconds = line_seconds(ctx, target)
    return None if seconds is None else ctx.shot(target).line_start_seconds + seconds


def heard_line(ctx, scene: int, shot: Shot, edit: ShotEdit) -> Span | None:
    """When a shot's spoken line is heard as edit plays it, which its caption shows and the music drops under: where
    edit marks that the clip says it, for one the workflow makes with the picture (see take_edit), else from where it
    starts (see line_start) for as long as the step that makes it says (for a line the clip says, as long as its words
    take). None for a shot without one, or while its length isn't known."""
    if edit.line_heard is not None and shot.line:
        return Span(edit.line_heard.start_seconds, edit.line_heard.seconds)
    seconds = line_seconds(ctx, Target.for_shot(scene, shot.assigned_id))
    return None if seconds is None else Span(line_start(shot, edit), seconds)


def played_line_end(ctx, scene: int, shot: Shot, edit: ShotEdit) -> float | None:
    """How far into the shot its spoken line ends as edit plays it (see heard_line), or None without one."""
    heard = heard_line(ctx, scene, shot, edit)
    return None if heard is None else heard.end


def clip_seconds(model: Model, line_end: float | None, planned_seconds: float | None = None) -> int:
    """The shortest clip length the model offers that fits the spoken line, up to where it ends, and the planned
    length. A planned length beyond the model's longest clip gets the longest; a line can't be cut short, so one too
    long for it fails."""
    if not model.clip_seconds:
        raise StepError(f"{model.id} has no clip lengths set (clip_seconds), so a clip length can't be chosen")
    planned = min(planned_seconds or 0, model.clip_seconds[-1])
    needed = max(line_end or 0, planned)
    for seconds in model.clip_seconds:
        if seconds >= needed:
            return seconds
    raise StepError(
        f"The line needs a {needed:.1f}s clip but {model.id}'s longest clip is {model.clip_seconds[-1]}s; "
        "split the shot"
    )
