"""Joins the scene's shots into one video with its sound mixed under it, without calling a model (see assembly.py).

Each shot shows its lip-synced clip, or its video when it has none, for as long as its clip lasts, less what's trimmed
off it, put together with the scene's transitions and black (see scene_timeline): the timeline the subtitles use, so
the scene's captions fit it. The sound comes from the takes of the steps the workflow has make each kind on its own
(voice, effects, ambience, music) rather than from the clips, so a lip-synced clip's voice isn't heard twice; the
scene's editing can move each one's level and place the ambience and the music (see Editing). What the workflow makes
with the picture is each shot's clip sound: the soundtrack of the video its picture was made from, under the shot as
it's trimmed, at a level of its own. The captions go in as a text track, so a downloaded scene carries them. The
editing can end the scene on a card: one of the project's graphics, drawn over the end of the picture and held after
it.

What the editing leaves alone is planned exactly as before there was any (a trim, a level or a bed's place is only in
the plan when it's set), so scenes put together before stay up to date.
"""

from server.production.assembly import AssemblyError, Bed, Card, Clip, Sound, assemble
from server.production.captions import CaptionError, read_webvtt
from server.production.loudness import STANDARDS, Loudness
from server.production.models import BedEdit, Cut, required
from server.production.names import names
from server.production.steps.base_step import InputFile, Plan, Step, StepError, StepOutput
from server.production.steps.lipsync_step import LipSyncStep
from server.production.steps.subtitles_step import SubtitlesStep
from server.production.target import Target
from server.production.timing import (
    SceneTimeline,
    bed_problems,
    bed_time,
    clip_take,
    effect_edit,
    effect_start,
    heard_line,
    kept_effects,
    line_dependencies,
    line_start,
    scene_timeline,
    shot_edit,
)

# Levels in the mix, in dB: lines and effects in front, music and ambience under them; the sound a clip was made
# with (whatever of these the workflow makes with the picture) as it comes.
CLIP_DB = 0.0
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
    REQUIRES = ("script", "video")
    # It's made from the takes it shows, so a scene edited elsewhere would go stale as soon as it's uploaded.
    UPLOADABLE = False
    DELIVERABLE = True

    def targets(self, ctx):
        return [Target.for_scene(ctx.current_scene.number)]

    def dependencies(self, ctx, target):
        scene = target.scene_number
        workflow = ctx.workflow
        dependencies = [("script", target)]
        dependencies += [(step.NAME, target) for step in (*_beds(ctx), _subtitles(ctx)) if step is not None]
        effects = workflow.made_alone("effect")
        for shot in ctx.shots():
            shot_target = Target.for_shot(scene, shot.assigned_id)
            dependencies += [*line_dependencies(ctx, shot_target), (workflow.picture.NAME, shot_target)]
            if workflow.uses(_LIPSYNC.NAME):
                dependencies.append((_LIPSYNC.NAME, shot_target))
            if effects is not None:
                dependencies += [
                    (effects.NAME, Target.for_effect(scene, shot.assigned_id, effect.assigned_id))
                    for effect in kept_effects(ctx, shot)
                ]
        return dependencies

    def plan(self, ctx, target):
        scene = target.scene_number
        files: dict[str, InputFile] = {}
        clips, sounds, beds, spoken, clip_sounds = [], [], [], [], []
        timeline = scene_timeline(ctx, scene)
        for index, time in enumerate(timeline.shots):
            shot = time.shot
            shot_target = Target.for_shot(scene, shot.assigned_id)
            picture = picture_step(ctx, shot_target)
            files[key := f"picture/{shot.assigned_id}"] = ctx.selected_media(picture, shot_target)
            # A dissolve is the clips' overlap; fades are to and from black, at the scene's edges or through a cut.
            fade_in = timeline.opening.fade_seconds if index == 0 else _black_half(time.cut)
            last = index == len(timeline.shots) - 1
            fade_out = timeline.ending.fade_seconds if last else _black_half(timeline.cut_after(index))
            # With where it starts in its clip, for a shot whose start is trimmed off.
            offset = [time.offset] if time.offset else []
            clips.append([key, round(time.start, 3), time.seconds, fade_in, fade_out, *offset])
            played = shot_edit(ctx, shot)
            if has_line(ctx, shot_target):
                voice_step = required(ctx.workflow.made_alone("line"), "No step makes the lines")
                files[key := f"voice/{shot.assigned_id}"] = voice = ctx.selected_media(voice_step.NAME, shot_target)
                said = time.at(line_start(shot, played))
                sounds.append([key, said, VOICE_DB + played.line_gain_db])
                duration = voice.take.duration_seconds
                spoken.append([said, said + duration if duration else time.end])
            # Each effect's step checked that it starts within its shot.
            effects = ctx.workflow.made_alone("effect")
            for effect in kept_effects(ctx, shot) if effects is not None else []:
                effect_target = Target.for_effect(scene, shot.assigned_id, effect.assigned_id)
                effect_step = required(effects, "No step makes the effects").NAME
                files[key := f"effect/{shot.assigned_id}/{effect.assigned_id}"] = ctx.selected_media(
                    effect_step, effect_target
                )
                edit = effect_edit(played, effect)
                # With what's cut off its sound and its fade out (as Sound takes them), for one that's trimmed.
                cut = [edit.trim_start_seconds, edit.trim_end_seconds, edit.fade_out_seconds]
                cut = cut if any(cut) else []
                sounds.append([key, time.at(effect_start(effect, played)), EFFECT_DB + edit.gain_db, *cut])
            if ctx.workflow.picture_sounds():
                files[key := f"sound/{shot.assigned_id}"] = _clip_sound(ctx, shot_target, shot)
                clip_sounds.append([key, round(time.start, 3), CLIP_DB + played.sound_gain_db, _number(time.offset),
                                    _number(time.seconds)])
                heard = heard_line(ctx, scene, shot, played) if ctx.workflow.in_picture("line") else None
                if heard is not None:
                    # When the clip says its line: as the editing marks it, or as the script plans it, for as long as
                    # its words take.
                    said = time.at(heard.start)
                    spoken.append([said, said + heard.seconds])
        # Ambience is made to loop, and plays under the whole picture; music is made as long as the clips, and drops
        # under spoken lines. The editing can give each a place of its own.
        editing = ctx.current_scene.editing
        ambience, music = _beds(ctx)
        if ambience is not None and _needed(ctx, ambience, target):
            files["ambience"] = ctx.selected_media(ambience.NAME, target)
            beds.append(["ambience", AMBIENCE_DB + editing.ambience.gain_db, True, False,
                         *_place(timeline, "ambience", editing.ambience)])
        if music is not None and _needed(ctx, music, target):
            files["music"] = ctx.selected_media(music.NAME, target)
            beds.append(["music", MUSIC_DB + editing.music.gain_db, False, True,
                         *_place(timeline, "music", editing.music)])
        # The captions file rather than the subtitles' cues, since it can be an uploaded edit.
        subtitles = _subtitles(ctx)
        if subtitles is not None and _needed(ctx, subtitles, target):
            files["captions"] = ctx.selected_media(subtitles.NAME, target)
        # The project's loudness standard, by its levels, so changing it (or its levels changing) makes the scene stale.
        loudness = STANDARDS[ctx.project.loudness].loudness
        # The timing and the mix are part of the output, so moving an effect or changing a level makes it stale.
        params = {"clips": clips, "sounds": sounds, "beds": beds, "spoken": spoken,
                  "loudness": [loudness.lufs, loudness.true_peak_db], "seconds": round(timeline.seconds, 3)}
        if editing.end_card:
            params["end_card"] = _card_params(ctx, timeline)
        # Only where the workflow makes sound with the picture, so other scenes keep the plans they had.
        if clip_sounds:
            params["clip_sounds"] = clip_sounds
        return Plan(params=params, files=files)

    def produce(self, ctx, target, plan):
        params = plan.params

        def path(key):
            return ctx.media_path(plan.files[key].take)

        try:
            captions = read_webvtt(path("captions").read_bytes()) if "captions" in plan.files else None
            data = assemble(
                [
                    Clip(path(key), seconds, start, fade_in, fade_out, *offset)
                    for key, start, seconds, fade_in, fade_out, *offset in params["clips"]
                ],
                [Sound(path(key), start, gain, *cut) for key, start, gain, *cut in params["sounds"]] + [
                    Sound(path(key), start, gain, offset, seconds=seconds, silent_without_audio=True)
                    for key, start, gain, offset, seconds in params.get("clip_sounds", [])
                ],
                [Bed(path(key), gain, loop, ducked, *place) for key, gain, loop, ducked, *place in params["beds"]],
                [(start, end) for start, end in params["spoken"]],
                captions,
                Loudness(*params["loudness"]),
                params["seconds"],
                _card(ctx, params["end_card"]) if "end_card" in params else None,
            )
        except (AssemblyError, CaptionError) as error:
            raise StepError(str(error)) from error
        return StepOutput(data, duration_seconds=params["seconds"])


_LIPSYNC, _SUBTITLES = LipSyncStep(), SubtitlesStep()


def _number(seconds: float) -> float:
    """A time as plans hold it, the same however it was worked out (a whole 4 and 4.0 hash differently)."""
    return int(seconds) if float(seconds).is_integer() else round(seconds, 3)


def _clip_sound(ctx, shot_target: Target, shot) -> InputFile:
    """The video take whose soundtrack is the shot's clip sound: the one its picture in use was made from (see
    clip_take), so a lip-synced clip has the sound of the video it was made from."""
    picture = ctx.workflow.picture.NAME
    number = clip_take(ctx, shot_target.scene_number, shot)
    if number is None:
        raise StepError(f"No {picture} selected for {ctx.describe(shot_target)}")
    return InputFile(picture, shot_target, ctx.slot(picture, shot_target).take(number))


def _beds(ctx) -> tuple[Step | None, Step | None]:
    """The steps that make the scene's ambience and music on their own, as beds under the picture; None for each
    that the workflow makes with the picture, or not at all."""
    return ctx.workflow.made_alone("ambience"), ctx.workflow.made_alone("music")


def _subtitles(ctx) -> Step | None:
    return ctx.workflow.step(_SUBTITLES.NAME) if ctx.workflow.uses(_SUBTITLES.NAME) else None


def _place(timeline: SceneTimeline, name: str, edit: BedEdit) -> list[float]:
    """A bed's place of its own, as Bed takes it after its level (start, end, fade_in, fade_out, offset); nothing for
    one that's left under the whole picture, which assembly places itself. Raises StepError for a place it can't
    play at."""
    if edit == BedEdit(gain_db=edit.gain_db):
        return []
    problems = bed_problems(timeline, name, edit)
    if problems:
        raise StepError(problems[0])
    time = bed_time(timeline, edit)
    return [round(time.start, 3), round(time.end, 3), time.fade_in, time.fade_out, time.offset]


def _card_params(ctx, timeline: SceneTimeline) -> dict:
    """The end card as the plan holds it: with its graphic's hash, so replacing the graphic makes the scene stale.
    scene_timeline has checked the graphic is in the project."""
    card = required(timeline.end_card, "The scene has no end card")
    graphic = required(ctx.project.graphic(card.graphic), f"No graphic {card.graphic!r}")
    return {
        "graphic": graphic.id,
        "graphic_hash": graphic.content_hash,
        "start": round(timeline.card_start, 3),
        "end": round(timeline.card_end, 3),
        "fade_in": card.fade_in_seconds,
        "fade_out": card.fade_out_seconds,
        "size": card.size,
        "position": card.position,
        "background": card.background,
    }


def _card(ctx, params: dict) -> Card:
    graphic = ctx.project.graphic(params["graphic"])
    if graphic is None:
        raise StepError(f"The end card's graphic {params['graphic']!r} isn't in the {names().project}")
    background = params["background"]
    return Card(
        ctx.store.media.path(graphic.media_key),
        params["start"],
        params["end"],
        params["fade_in"],
        params["fade_out"],
        params["size"],
        params["position"],
        (int(background[1:3], 16), int(background[3:5], 16), int(background[5:7], 16)),
    )


def _black_half(cut: Cut | None) -> float:
    """How long a shot fades to or from black at a fade through black: half the transition."""
    return cut.seconds / 2 if cut and cut.kind == "fade_black" else 0


def picture_step(ctx, shot_target: Target) -> str:
    """The step whose take is a shot's picture: its lip sync, or its video when it needs none (or the workflow has
    no lip sync)."""
    if ctx.workflow.uses(_LIPSYNC.NAME) and _asked_for(ctx, _LIPSYNC, shot_target):
        return _LIPSYNC.NAME
    return ctx.workflow.picture.NAME


def has_line(ctx, shot_target: Target) -> bool:
    """Whether a shot has a line that's heard on its own: one the step that makes lines alone makes for it."""
    voice = ctx.workflow.made_alone("line")
    return voice is not None and _asked_for(ctx, voice, shot_target)


def _asked_for(ctx, step: Step, target: Target) -> bool:
    """Whether the step makes an output for the target, also while what it's made from isn't there yet."""
    try:
        return _needed(ctx, step, target)
    except StepError:
        return True


def _needed(ctx, step: Step, target: Target) -> bool:
    """Whether the step makes an output for the target, by its own rule (a shot without a line has no voice)."""
    return step.plan(ctx, target).skip_reason is None
