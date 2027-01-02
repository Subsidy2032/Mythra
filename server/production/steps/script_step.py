"""Writes a scene as a list of shots, from the premise, the bible, earlier scenes and the user's direction."""

import copy
import json
from collections.abc import Collection
from dataclasses import asdict, dataclass, replace
from typing import TYPE_CHECKING, Literal, get_args

import pydantic

from server.clients.payloads import TextInput
from server.clients.usage import Size
from server.constants.ai_platforms import ModelType
from server.production.models import (
    MAIN_IMAGE,
    MAX_CHANGE_CHARS,
    MAX_RULE_CHARS,
    MAX_RULES,
    WORDS_PER_SECOND,
    AssetKind,
    ExtraImage,
    LineKind,
    Project,
    Record,
    SceneState,
    Script,
    Shot,
    SoundEffect,
    Take,
    Track,
    TrackKind,
)
from server.production.names import in_words, names
from server.production.staging import describe_set
from server.production.steps.base_step import Plan, Step, StepError, StepOutput, invalid_reply, json_reply
from server.production.steps.reference_image_step import must_match, picture_steps
from server.production.steps.staged import SET, set_target, sets_in_use, staged_locations
from server.production.steps.tracks import track_kind, track_steps
from server.production.target import PLACE, Action, Target

if TYPE_CHECKING:
    from server.production.workflow import Workflow


@dataclass(frozen=True)
class Writes:
    """What a scene's script is asked to write, from its project's workflow (see writes)."""

    lines: bool = True
    # Lines a narrator says over the picture, and lines said on screen by a character.
    narration: bool = True
    dialogue: bool = True
    effects: bool = True
    ambience: bool = True
    music: bool = True
    # The still picture each shot opens on, for its keyframe.
    first_frames: bool = True
    # The most shots a scene can have; None for as many as it needs.
    max_shots: int | None = None
    # The kinds of the project's tracks it can use: those made by their own step, which plays a track as it is.
    tracks: tuple[TrackKind, ...] = ("music", "effect", "ambience")
    # Whether a shot can end on an end frame, where the workflow makes them (and the video model takes one, which the
    # prompt is told separately), and whether it can go without a keyframe.
    end_frames: bool = True
    optional_keyframes: bool = False

    def content(self) -> dict:
        """What it asks the script to contain, which a script written for something else isn't up to date with
        (the tracks it can use only change what it's told about, and end frames and keyframes are what a shot may
        have: a script without them is still up to date, and one that has what it no longer may is outdated)."""
        return {key: value for key, value in asdict(self).items() if key not in _NOT_CONTENT}


_NOT_CONTENT = ("tracks", "end_frames", "optional_keyframes")


def _before_dialogue(content: dict) -> dict:
    """What a script was asked to write, as scripts recorded it before dialogue could be turned off: without it while
    it's allowed."""
    return {key: value for key, value in content.items() if not (key == "dialogue" and value)}
# What a script writes in a workflow with everything: what scripts were asked before workflows.
EVERYTHING = Writes()


def writes(workflow: "Workflow") -> Writes:
    """What the workflow's scripts write: the sounds it makes, a first frame where it makes keyframes, and its
    script rules."""
    tracks = tuple(kind for kind in get_args(TrackKind) if workflow.made_alone(kind) is not None)
    return Writes(
        lines=workflow.maker("line") is not None,
        narration=workflow.script.narration,
        dialogue=workflow.script.dialogue,
        effects=workflow.maker("effect") is not None,
        ambience=workflow.maker("ambience") is not None,
        music=workflow.maker("music") is not None,
        first_frames=workflow.uses("keyframe"),
        max_shots=workflow.script.max_shots,
        tracks=tracks,
        end_frames=workflow.uses("end_frame"),
        optional_keyframes=workflow.uses("keyframe") and workflow.script.optional_keyframes,
    )

_EXAMPLE = {
    "summary": "One or two sentences describing what happens in this scene, naming who and what by name",
    "music": {
        "needed": True,
        "description": "Style and mood of the score, or empty if not needed",
        "track": "the id of one of the project's music tracks to use as the score, or null to have music made",
        "variation_of": "the id of a music track the music made is a variation on, or null",
        "caption": "What captions call the music, in a few words, e.g. upbeat acoustic music, or empty if not needed",
    },
    "ambience": {
        "needed": True,
        "description": "The scene's continuous background sound, e.g. heavy rain",
        "track": "the id of one of the project's ambience tracks to use, or null to have ambience made",
        "caption": "What captions call it, in a few words, e.g. rain falling, or empty if viewers needn't be told",
    },
    "new_characters": [{"id": "lowercase_id", "name": "Name", "description": "Look and personality"}],
    "new_locations": [{"id": "lowercase_id", "name": "Name", "description": "What the place looks like"}],
    "new_props": [{"id": "lowercase_id", "name": "Name", "description": "What the object looks like"}],
    "new_images": [
        {
            "kind": "character, location or prop",
            "entry": "the id of the character, location or prop",
            "id": "lowercase_id",
            "label": "What the image shows, in a few words, e.g. seen from behind",
            "description": "What it shows in full, where that differs from the entry's description, or empty",
        }
    ],
    "shots": [
        {
            "visual": "What happens in the shot as the camera sees it, with characters, places and props by name",
            "first_frame": "The still picture the shot opens on, carrying on from where the shot before ends",
            "last_frame": "The still picture the shot must end on, or empty",
            "keyframe": True,
            "match_shot": "the number of an earlier shot whose picture this one should match, or null",
            "crop": False,
            "camera": "Framing and movement, e.g. wide, slow push in",
            "location": "a location id",
            "characters": ["character ids visible in the shot"],
            "props": ["prop ids visible in the shot"],
            "images": {"an id from characters, location or props": ["main", "or one of its other image ids"]},
            "line": "One spoken line, or empty",
            "delivery": "How the line is said, in a few words, e.g. whispering, out of breath, or empty",
            "line_start_seconds": 0,
            "speaker": "a character id, or null for the narrator",
            "line_kind": "dialogue if spoken on screen, otherwise narration (also when there's no line)",
            "seconds": 4,
            "sounds": [
                {
                    "description": "One distinct sound event, e.g. a metal door slams",
                    "start_seconds": 1.5,
                    "duration_seconds": 1.0,
                    "track": "the id of one of the project's sound effect tracks to play, or null to have one made",
                }
            ],
        }
    ],
}


class ScriptStep(Step):
    NAME = "script"
    LABEL = "Script"
    MODEL_TYPE = ModelType.TEXT
    SCOPE = "scene"
    EXTENSION = ".json"
    UPLOADABLE = False
    # It adds the characters, locations and props a script brings to the bible, and numbers new shots and effects.
    EXCLUSIVE = True

    def targets(self, ctx):
        return [Target.for_scene(ctx.current_scene.number)]

    def plan(self, ctx, target):
        project = ctx.project
        direction = ctx.current_scene.direction
        target_seconds = ctx.current_scene.target_seconds
        rules = writes(ctx.workflow)
        length = _length_rule(target_seconds, ctx.model(ctx.workflow.picture).clip_seconds, rules)
        hash_basis = {
            "premise": project.premise,
            "style": project.style,
            "direction": direction,
            "documents": [[document.name, document.text] for document in project.documents],
            "target_seconds": target_seconds,
            # A workflow that asks for something else (no narration, one shot) makes scripts written for another out
            # of date.
            "writes": rules.content(),
        }
        return Plan(
            prompt=_prompt(
                project, ctx.previous_summaries(), direction, _reference_limit(ctx), length, rules,
                ends=_takes_end_frames(ctx, rules), sets=sets_in_words(ctx),
            ),
            # The bible (with its locations' sets), earlier scenes and the video model are context; only these make a
            # script outdated.
            # Documents are instructions, like the premise. The project's rules aren't: a script written before one
            # stays as it is (it records those it was written with, Script.rules) until the user applies it.
            hash_basis=hash_basis,
        )

    def older_plans(self, ctx, target, plan):
        # Until 2026-12-09, the scene's target length (from 2026-10-27) was left out when it had none, and what the
        # script writes (from workflows, 2026-12-06) when it was everything, its dialogue while it was allowed.
        basis = dict(plan.hash_basis)
        if basis.get("target_seconds") is None:
            del basis["target_seconds"]
        writes = _before_dialogue(basis.pop("writes"))
        if writes != _before_dialogue(EVERYTHING.content()):
            basis["writes"] = writes
        return [replace(plan, hash_basis=basis)]

    def produce(self, ctx, target, plan):
        # A script has many rules to keep (declared IDs, the bible's images, track kinds); reasoning keeps them.
        reply = ctx.client(self, plan).generate(TextInput(plan.prompt, reasoning=True))
        script = parse_script(reply)
        script = prepare_script(ctx.project, ctx.current_scene, script, keep_ids=False, rules=writes(ctx.workflow))
        script.rules = list(ctx.project.rules)
        script.sets = sets_in_words(ctx)
        return StepOutput(content=script.model_dump(mode="json"))

    def check_take(self, ctx, take: Take):
        try:
            Script.model_validate(take.content)
        except pydantic.ValidationError as error:
            return f"Script is invalid: {error}"
        return None

    def outdated(self, ctx, take: Take):
        """The bible is only context for a script, but one that uses something deleted since, or a track as a kind it
        isn't any more, has to be written again; so does one with shots without keyframes, once the workflow makes
        them for every shot again."""
        script = Script.model_validate(take.content)
        problems = [problem for use in script_uses(script) if (problem := _missing(ctx.project, use)) is not None]
        if problems:
            return f"The script uses {'; '.join(problems)}"
        if ctx.workflow.uses("keyframe") and not writes(ctx.workflow).optional_keyframes:
            without = [f"Shot {place}" for place, shot in enumerate(script.shots, start=1) if not shot.keyframe]
            if without:
                return f"{', '.join(without)} has no keyframe, and every shot starts from one now"
        return None

    def can_change(self, ctx, take: Take):
        # By rewriting some of its shots (Pipeline._change_script).
        return True

    def change_size(self, ctx, target, take: Take):
        # Of every shot: the whole script is sent for a change of one too.
        try:
            script = ctx.read_script(take)
        except pydantic.ValidationError as error:
            raise StepError("This take can't be read") from error
        return Size(chars=len(script_change_prompt(ctx, script, [shot.assigned_id for shot in script.shots], " ")))

    def made_before(self, ctx, take: Take):
        return [Action(SET, set_target(place)) for place in before_sets(ctx, Script.model_validate(take.content))]


@dataclass(frozen=True)
class ScriptUse:
    """Something of the project a script uses: an entry of the bible, or with image, one of its extra images; or a
    track, used as_kind (music, a sound effect or ambience)."""

    kind: AssetKind | Literal["track"]
    id: str
    image: str | None = None
    as_kind: TrackKind | None = None


def script_uses(script: Script) -> list[ScriptUse]:
    """What a script's shots show and say, and the tracks its music, ambience and sound effects use, each once."""
    uses: list[ScriptUse] = []
    for track_id in (script.music.track, script.music.variation_of):
        if track_id is not None:
            uses.append(ScriptUse("track", track_id, as_kind="music"))
    if script.ambience.track is not None:
        uses.append(ScriptUse("track", script.ambience.track, as_kind="ambience"))
    for shot in script.shots:
        shown = _shown(shot)
        uses += [ScriptUse(kind, entry_id) for kind, entry_id in shown]
        if shot.speaker is not None:
            uses.append(ScriptUse("character", shot.speaker))
        for asset_id, images in shot.images.items():
            uses += [
                ScriptUse(kind, asset_id, image=image)
                for image in images
                if image != MAIN_IMAGE
                for kind, entry_id in shown
                if entry_id == asset_id
            ]
        uses += [ScriptUse("track", effect.track, as_kind="effect") for effect in shot.sounds if effect.track]
    return list(dict.fromkeys(uses))


def _missing(project: Project, use: ScriptUse) -> str | None:
    """What's wrong with something a script uses, if it isn't in the project as the script uses it."""
    if use.kind == "track":
        track = project.track(use.id)
        if track is None:
            return f"track {use.id!r}, which was deleted"
        if use.as_kind is not None and track.kind != use.as_kind:
            return f"track {use.id!r} as {track_kind(use.as_kind).phrase}, but it's {track_kind(track.kind).phrase} now"
        return None
    entry = project.asset(use.kind, use.id)
    if entry is None:
        return f"{use.kind} {use.id!r}, which was deleted"
    if use.image is not None and entry.extra_image(use.image) is None:
        return f"image {use.image!r} of {use.kind} {use.id!r}, which was deleted"
    return None


def _shown(shot: Shot) -> list[tuple[AssetKind, str]]:
    """The entries a shot shows, by kind and ID."""
    shown: list[tuple[AssetKind, str]] = [("character", c) for c in shot.characters]
    shown.extend(("prop", p) for p in shot.props)
    if shot.location is not None:
        shown.append(("location", shot.location))
    return shown


# What an entry of each of a script's lists is called where a reply's problems are told (invalid_reply): a shot as
# everywhere, by its place.
_ENTRIES = {"shots": "Shot", "sounds": "effect", "new_characters": "new character", "new_locations": "new location",
            "new_props": "new prop", "new_images": "new image"}


def parse_script(reply: str) -> Script:
    """Parse a model's reply into a Script, tolerating a surrounding Markdown code fence, and any line_kind for a shot
    without a line (models write "" or "none" there), which is narration since nothing is said.

    The model names the earlier shot a shot matches by its number, since shots get their IDs when the script is
    prepared: each shot gets a provisional ID by its place, and a match by number becomes that ID, which
    prepare_script carries over to the shot's new one.

    Raises StepError for a reply that isn't a valid script, told as invalid_reply says."""
    data = json_reply(reply, "script")
    shots = data.get("shots") if isinstance(data, dict) else None
    shots = shots if isinstance(shots, list) else []
    for place, shot in enumerate(shots, start=1):
        if isinstance(shot, dict):
            _as_parsed(shot, _provisional_id(place), _provisional_id)
    if isinstance(data, dict):
        # Only the server records which rules and sets a script was written with.
        data.pop("rules", None)
        data.pop("sets", None)
    try:
        return Script.model_validate(data)
    except pydantic.ValidationError as error:
        raise invalid_reply("script", error, _ENTRIES) from error


def _as_parsed(shot: dict, shot_id: str, match_id) -> None:
    """A shot as the model wrote it, made ready to validate: its ID, any line_kind for a shot without a line taken as
    narration, the earlier shot it matches turned from its number into an ID by match_id (None for a number that
    names no shot), and empty fields a shot or a sound effect doesn't have left out (GPT-6.3 Astra once gave a shot a
    sound effect's "track": null). An unknown field with a value is still refused: it may mean something."""
    _drop_empty_unknown(shot, Shot)
    for sound in shot.get("sounds") or []:
        if isinstance(sound, dict):
            _drop_empty_unknown(sound, SoundEffect)
    if not shot.get("line") and shot.get("line_kind") not in get_args(LineKind):
        shot["line_kind"] = "narration"
    shot["id"] = shot_id
    match = shot.get("match_shot")
    if isinstance(match, int | str) and not isinstance(match, bool) and str(match).strip().isdigit():
        shot["match_shot"] = match_id(int(match))


def _drop_empty_unknown(written: dict, record: type[Record]) -> None:
    """Leave out the fields a record doesn't have that the model left empty (null, "", [] or {}), which say nothing."""
    empty = [key for key, value in written.items() if key not in record.model_fields and value in (None, "", [], {})]
    for key in empty:
        del written[key]


def _provisional_id(place: int) -> str:
    """The ID a generated shot has from parse_script until prepare_script gives it its own: by its place."""
    return f"shot-{place}"


def prepare_script(
    project: Project, scene: SceneState, script: Script, *, keep_ids: bool, rules: Writes = EVERYTHING
) -> Script:
    """Give shots and sound effects IDs, check every reference and what the workflow's scripts write (rules), and add
    new characters and locations to the bible.

    Generated scripts always get fresh IDs; edited scripts keep the IDs they have. IDs are never reused within a
    scene, so outputs of a removed shot or effect can't be mistaken for a new one's. People don't see them: shots and
    effects are numbered by their place (Pipeline.numbering), as the messages here name them. The scene's next numbers
    only move on once the script has passed every check, so one that fails doesn't use any up.
    """
    script = script.model_copy(deep=True)
    if rules.max_shots is not None and len(script.shots) > rules.max_shots:
        most = "one shot" if rules.max_shots == 1 else f"{rules.max_shots} shots"
        raise StepError(
            f"The script has {len(script.shots)} shots, and this workflow's {names().scenes} have at most {most}"
        )
    used_shots, used_effects = set(), set()
    for key in scene.slots:
        _, target = Target.from_slot_key(key, scene.number)
        if target.shot is not None:
            used_shots.add(target.shot)
        if target.effect is not None:
            used_effects.add(target.effect)
    effects = [effect for shot in script.shots for effect in shot.sounds]
    provisional = [shot.id for shot in script.shots]
    next_shot_number = _assign_ids(script.shots, used_shots, "shot", scene.next_shot_number, keep_ids)
    if any(shot.id == PLACE for shot in script.shots):
        # Its outputs' keys would be read as those of one of the scene's places (Target.from_slot_key).
        raise StepError(f"A shot can't have the ID {PLACE!r}")
    if not keep_ids:
        # Matches by provisional ID (see parse_script) follow their shots to their new IDs.
        new_ids = {old: shot.id for old, shot in zip(provisional, script.shots, strict=True) if old is not None}
        for shot in script.shots:
            if shot.match_shot is not None:
                shot.match_shot = new_ids.get(shot.match_shot, shot.match_shot)
    next_effect_number = _assign_ids(effects, used_effects, "sfx", scene.next_effect_number, keep_ids)

    characters = {c.id for c in project.characters} | {c.id for c in script.new_characters}
    locations = {loc.id for loc in project.locations} | {loc.id for loc in script.new_locations}
    props = {prop.id for prop in project.props} | {prop.id for prop in script.new_props}
    requested = _check_new_images(project, script, {"character": characters, "location": locations, "prop": props})
    for number, shot in enumerate(script.shots, start=1):
        name = f"Shot {number}"
        unknown = [c for c in shot.characters if c not in characters]
        if shot.speaker is not None and shot.speaker not in characters:
            unknown.append(shot.speaker)
        if unknown:
            raise StepError(f"{name} refers to unknown characters: {', '.join(unknown)}")
        if shot.location is not None and shot.location not in locations:
            raise StepError(f"{name} refers to unknown location {shot.location!r}")
        unknown_props = [p for p in shot.props if p not in props]
        if unknown_props:
            raise StepError(f"{name} refers to unknown props: {', '.join(unknown_props)}")
        _check_images(project, shot, name, requested)
        _check_pictures(script.shots, number, rules)
        if shot.line_kind == "dialogue" and (shot.speaker is None or not shot.line):
            raise StepError(f"{name} is dialogue, so it needs a line and a speaker")
        if shot.line and shot.line_kind == "narration" and not rules.narration:
            raise StepError(f"{name}'s line is narration, and this workflow has none; make it dialogue")
        if shot.line_kind == "dialogue" and not rules.dialogue:
            raise StepError(f"{name}'s line is dialogue, and this workflow has only voice-over; make it narration")

    if script.music.track is not None and script.music.variation_of is not None:
        raise StepError("The music uses a track as it is or makes a variation on one, not both")
    for track_id in (script.music.track, script.music.variation_of):
        if track_id is not None:
            _check_track(project, track_id, "music", "The music")
            if not script.music.needed:
                raise StepError("The music has a track but isn't needed; set music.needed to use it")
    if script.ambience.track is not None:
        _check_track(project, script.ambience.track, "ambience", "The ambience")
        if not script.ambience.needed:
            raise StepError("The ambience has a track but isn't needed; set ambience.needed to use it")
    for shot_number, shot in enumerate(script.shots, start=1):
        for effect_number, effect in enumerate(shot.sounds, start=1):
            if effect.track is not None:
                track = _check_track(project, effect.track, "effect", f"Effect {effect_number} in Shot {shot_number}")
                # It plays for as long as the track lasts.
                effect.duration_seconds = track.duration_seconds

    scene.next_shot_number, scene.next_effect_number = next_shot_number, next_effect_number
    for character in script.new_characters:
        if project.character(character.id) is None:
            project.characters.append(character)
    for location in script.new_locations:
        if project.location(location.id) is None:
            project.locations.append(location)
    for prop in script.new_props:
        # Only the user's own objects must match; one the script makes up is drawn like anything else.
        prop.must_match = False
        if project.prop(prop.id) is None:
            project.props.append(prop)
    for image in script.new_images:
        entry = project.asset(image.kind, image.entry)
        assert entry is not None
        if entry.extra_image(image.id) is None:
            entry.extra_images.append(ExtraImage(id=image.id, label=image.label, description=image.description))
    return script


def _check_new_images(project: Project, script: Script, entries: dict[AssetKind, set[str]]) -> set[tuple[str, str]]:
    """The images the script asks for (new_images), by entry ID and image ID, checked: each of an entry of the bible
    or one the script brings (entries, by kind), asked for once, not called the main image, and not of a prop that
    must match, whose images are uploaded. One the entry has already is the entry's, as it is: a changed script asks
    again for the images it brought."""
    requested: set[tuple[str, str]] = set()
    for image in script.new_images:
        if image.entry not in entries[image.kind]:
            raise StepError(f"new_images asks for an image of unknown {image.kind} {image.entry!r}")
        if image.id == MAIN_IMAGE:
            raise StepError(f"new_images asks for an image of {image.entry!r} called {MAIN_IMAGE!r}, which it has")
        if not image.label.strip():
            raise StepError(f"new_images asks for image {image.id!r} of {image.entry!r} without saying what it shows")
        if (image.entry, image.id) in requested:
            raise StepError(f"new_images asks for image {image.id!r} of {image.entry!r} twice")
        entry = project.asset(image.kind, image.entry)
        if entry is not None and entry.extra_image(image.id) is None and must_match(entry):
            raise StepError(
                f"new_images asks for an image of {entry.name}, which must match exactly: its images are uploaded, so "
                "choose among those it has"
            )
        requested.add((image.entry, image.id))
    return requested


def _check_pictures(shots: list[Shot], number: int, rules: Writes) -> None:
    """The shot at number (from 1) may go without a keyframe only where the workflow allows it, and then has no end
    frame and matches nothing; a shot it matches must come before it and have a keyframe, and a cropped shot matches
    one."""
    shot, name = shots[number - 1], f"Shot {number}"
    if not shot.keyframe:
        if not rules.optional_keyframes:
            raise StepError(f"{name} has no keyframe, and this workflow's shots always start from one")
        if shot.last_frame.strip():
            raise StepError(f"{name} has no keyframe, so it can't end on a last frame; clear last_frame")
        if shot.match_shot is not None:
            raise StepError(f"{name} has no keyframe, so it can't match another shot")
    if shot.match_shot is None:
        if shot.crop:
            raise StepError(f"{name} is cropped, so it needs a shot to crop from: set match_shot, or clear crop")
        return
    places = {each.id: place for place, each in enumerate(shots, start=1)}
    place = places.get(shot.match_shot)
    if place is None:
        raise StepError(f"{name} matches a shot that isn't in the script")
    if place >= number:
        raise StepError(f"{name} matches Shot {place}, which doesn't come before it; a shot matches an earlier one")
    if not shots[place - 1].keyframe:
        raise StepError(f"{name} matches Shot {place}, which has no keyframe to match")


def _check_track(project: Project, track_id: str, kind: TrackKind, user: str) -> Track:
    """The project's track a script refers to, which must be of the kind it's used as."""
    track = project.track(track_id)
    if track is None:
        raise StepError(f"{user} refers to unknown track {track_id!r}")
    if track.kind != kind:
        raise StepError(
            f"{user} uses track {track_id!r}, which is {track_kind(track.kind).phrase}, not {track_kind(kind).phrase}"
        )
    return track


def _check_images(project: Project, shot: Shot, name: str, requested: set[tuple[str, str]]) -> None:
    """A shot's images must be of entries in the shot, and be ones they have: MAIN_IMAGE, an extra image, or one the
    script asks for (requested, by entry ID and image ID). name: the shot's, as messages call it."""
    shown = _shown(shot)
    for asset_id, images in shot.images.items():
        kinds = [kind for kind, entry_id in shown if entry_id == asset_id]
        if not kinds:
            raise StepError(f"{name} chooses images of {asset_id!r}, which isn't in the shot")
        # Entries the script adds aren't in the bible yet, and have only a main image and those it asks for.
        entries = [entry for kind in kinds if (entry := project.asset(kind, asset_id)) is not None]
        for image in images:
            known = image == MAIN_IMAGE or (asset_id, image) in requested
            if not known and not any(entry.extra_image(image) for entry in entries):
                raise StepError(
                    f"{name} chooses image {image!r} of {asset_id!r}, which has no such image; ask for it in new_images"
                )


def _assign_ids(items: list, used: set[str], prefix: str, next_number: int, keep_ids: bool) -> int:
    """Give items without an ID the next unused `prefix_NN`, check IDs are unique, and return the next number."""
    for item in items:
        if not keep_ids:
            item.id = None
        if item.id is not None:
            used.add(item.id)
    for item in items:
        if item.id is None:
            while f"{prefix}_{next_number:02d}" in used:
                next_number += 1
            item.id = f"{prefix}_{next_number:02d}"
            used.add(item.id)
            next_number += 1
    ids = [item.id for item in items]
    if len(ids) != len(set(ids)):
        raise StepError(f"IDs must be unique: {', '.join(sorted(i for i in set(ids) if ids.count(i) > 1))}")
    return next_number


def _reference_limit(ctx) -> int:
    """How many reference images are sure to reach both a shot's keyframe and its video: the fewest that a model
    taking any takes, or 0 when neither takes any. An end frame is left out: it isn't drawn for every shot, and its
    model is the keyframe's."""
    steps = [step for step in picture_steps(ctx) if step.FRAME != "last"]
    return min((limit for step in steps if (limit := ctx.model(step).max_reference_images)), default=0)


def _images_rule(reference_limit: int) -> str:
    """What the prompt says about how many images a shot can choose."""
    if not reference_limit:
        return "The image and video models take no reference images, so leave images empty."
    images = "1 reference image" if reference_limit == 1 else f"{reference_limit} reference images"
    return (
        f"Only {images} are sure to reach a shot's pictures, every entry's first image before any entry's second, "
        "so give an entry more than one image only when it matters and the shot shows few entries."
    )


def _length_rule(target_seconds: int | None, clip_seconds: tuple[int, ...], rules: Writes = EVERYTHING) -> str:
    """What the prompt says about the scene's length and its shots' seconds."""
    if target_seconds is None:
        rule = "Make the scene as long as the story needs."
    elif rules.max_shots == 1:
        rule = f"This scene should run about {target_seconds} seconds: its shot's seconds are about that."
    else:
        rule = f"This scene should run about {target_seconds} seconds: its shots' seconds add up to about that."
    if not clip_seconds:
        clips = "Keep each shot to a few seconds."
    elif list(clip_seconds) == list(range(clip_seconds[0], clip_seconds[-1] + 1)):
        clips = f"The video model makes clips of {clip_seconds[0]} to {clip_seconds[-1]} seconds."
    else:
        lengths = ", ".join(str(seconds) for seconds in clip_seconds[:-1]) + f" or {clip_seconds[-1]}"
        clips = f"The video model makes clips of {lengths} seconds, so give each shot one of those."
    lines = (
        f" A spoken line takes about {WORDS_PER_SECOND:g} words a second plus a short pause, and its shot has to be "
        "long enough for it."
    ) if rules.lines else ""
    return f"{rule} Give each shot its length in seconds. {clips}{lines}"


def _images(entry) -> str:
    """An entry's other images, for the prompt's list of the bible: each image's ID and label, and its description
    when it has one."""
    if not entry.extra_images:
        return ""
    images = [
        f"{image.id}: {image.label}" + (f", {image.description}" if image.description else "")
        for image in entry.extra_images
    ]
    return f" (other images: {'; '.join(images)})"


def _track(project: Project, track: Track) -> str:
    """A track for the prompt's list of the project's audio, with what it belongs to."""
    line = f"- {track.id}: {track.name}, {track.duration_seconds:.0f}s"
    if track.description:
        line += f", {track.description}"
    if track.owner is not None:
        owner = project.asset(track.owner.kind, track.owner.id)
        line += f" (belongs to {track.owner.kind} {track.owner.id}" + (f", {owner.name})" if owner else ")")
    return line


def _new_images_rule() -> str:
    """What the prompt says about asking for images an entry hasn't got (new_images)."""
    return (
        "When a shot needs a character, location or prop seen in a way none of its images shows (a place from the "
        "side its main image doesn't show, a character from behind, a box opened), ask for that image in new_images: "
        "the entry's kind and id (one listed above or one you add), a new lowercase id for the image, a label saying "
        "what it shows, and a description where it shows the entry otherwise than its own description says (the "
        "other side of the room), else empty. Then choose it by its id in the images of that shot and of any other "
        "shot that needs the same view. Each image asked for is drawn and paid for, so ask only for one a shot "
        "chooses and only where the entry's images would mislead the picture, and never for a prop that must match "
        "exactly, whose images are uploaded."
    )


def _shots_rule(rules: Writes) -> str:
    if rules.max_shots == 1:
        shots = "Tell the scene in a single shot, a continuous clip without cuts"
    elif rules.max_shots is not None:
        shots = f"Break the scene into at most {rules.max_shots} shots"
    else:
        shots = "Break the scene into shots"
    if not rules.lines:
        return f"{shots}, with no spoken lines."
    if rules.max_shots == 1:
        return f"{shots}, with at most one spoken line."
    return f"{shots}, with at most one spoken line per shot."


def _takes_end_frames(ctx, rules: Writes) -> bool:
    """Whether the script can give shots end frames: the workflow makes them, and the video model ends on one."""
    model = ctx.model(ctx.workflow.picture)
    return rules.first_frames and rules.end_frames and model.supports_first_frame and model.supports_last_frame


def _matches(rules: Writes) -> bool:
    """Whether a shot can match an earlier one: the workflow makes keyframes, and a scene has more than one shot."""
    return rules.first_frames and rules.max_shots != 1


def _rules(
    rules: Writes, reference_limit: int, length: str, ends: bool = False, project_rules: bool = False,
    sets: bool = False,
) -> list[str]:
    """The prompt's instructions, a paragraph each, for what the script writes. ends: whether shots can have end
    frames; project_rules: whether the project has rules for every shot to keep to; sets: whether some of its
    locations have a set."""
    paragraphs = [f"{_shots_rule(rules)} {length}"]
    if sets:
        paragraphs.append(
            "A location listed with its set has its pictures drawn in that 3D model of the place, so what's in it "
            "stays where the set has it, whatever a shot says. Keep every shot at such a place to its set: put people "
            "by what the set has, and say what's on the left or right of the picture as the camera sees it. The set "
            "is told as seen from the entrance (or without one, from where its main reference image was taken): a "
            "camera there looking in sees the set's left on the left of the picture, and one looking back towards "
            "the entrance sees it the other way round."
        )
    if project_rules:
        pictured = ["visual"] + ["first_frame"] * rules.first_frames + ["last_frame"] * ends
        fields = pictured[0] if len(pictured) == 1 else f"{', '.join(pictured[:-1])} and {pictured[-1]}"
        paragraphs.append(
            "Every shot keeps to each of the project's rules, and none contradicts one. The pictures are drawn from "
            f"each shot's {fields} alone, without the rules, so write what a rule decides into every shot it bears "
            "on (where each person seen sits, say, and who is beside or across from them). Check each shot against "
            "every rule before you reply."
        )
    if rules.lines:
        paragraphs.append(
            "A line starts when its shot does, unless line_start_seconds says how many seconds later. Start it "
            "later when action comes first, always when the speaker's mouth is busy or hidden at first (drinking, "
            "eating, a hand over it), and make the shot long enough for that action and the line."
        )
        paragraphs.append(
            "In a line, write only the words that are said, since its captions show it as it is. How it's said goes in "
            "delivery, which directs the voice and is never heard or shown: a few words for the feeling, volume or "
            "pace of this moment (wry, tired; shouting over the crowd; quiet, trying not to sound scared), not what "
            "the character does or how their voice always is. Leave it empty for a line said plainly."
        )
        if not rules.narration:
            paragraphs.append(
                "There's no narrator: every line is dialogue, said on screen by a character in the shot, so set "
                "line_kind to dialogue and speaker to who says it."
            )
        if not rules.dialogue:
            paragraphs.append(
                "Every line is a voice-over, heard over the picture and never said on screen, so set line_kind to "
                "narration; speaker is the character whose voice it is, or null for the narrator."
            )
    paragraphs.append(
        "A video model plays what it's asked at its own pace and rushes a crowded shot, so give each shot about one "
        "action for every two or three seconds of it, and split a shot that needs more."
        if rules.max_shots != 1 else
        "A video model plays what it's asked at its own pace and rushes a crowded clip, so give it about one action "
        "for every two or three seconds of it."
    )
    if rules.first_frames:
        paragraphs.append(
            "Each shot's video starts from a still picture of its first frame, drawn from first_frame: describe the "
            "moment the shot opens on, before its action, as one picture. Carry on from where the shot before ends, "
            "so an action already shown isn't shown again (after a drink, the bottle is already lowered). The picture "
            "shows only what first_frame describes and whoever the shot lists, so a place it doesn't fill is drawn "
            "empty: describe everyone who'd be seen in the frame, even far off or out of focus, and list them in "
            "characters. Frame a detail shot (a speaker, a screen) tightly on its detail, or say who is seen around "
            "it."
        )
    if ends:
        paragraphs.append(
            "A shot can also end on a still picture of its last frame, which its video ends on: describe it in "
            "last_frame only where the shot has to land on an exact picture (the product shown as it must be seen, a "
            "character reaching their mark, the picture the next shot opens on). Leave it empty otherwise, so the "
            "video ends where its action takes it."
        )
    if _matches(rules):
        paragraphs.append(
            "A shot that shows the same place or people as an earlier shot of this scene, from another angle or closer "
            "(a reverse angle in the same room, the same moment from nearer, a detail of the room such as a screen on "
            "its wall), can match it: set match_shot to that shot's number in this scene's list (1 for the first), so "
            "its picture is drawn with the earlier one's and keeps its place, clothes and light. Leave it null "
            "otherwise. Of the shots it could match, match the latest whose picture is most like the one this shot "
            "opens on: once something has changed (people woke, a screen lit up), a later shot that shows the change, "
            "not the first one. Set crop to true as well when the picture this shot opens on is a nearer view, from "
            "the same angle, of the earlier shot's picture as it is, with everything it shows already there in the "
            "same state, poses and light (a closer two-shot of people seated in the wide shot); what happens after it "
            "is acted out by the video. Its picture is then cropped out of the earlier one, exactly as it is. Leave "
            "crop false for another angle, or when this shot opens on something the earlier picture doesn't show as it "
            "is. A crop is at most about twice as close as the earlier picture (half its width), so it suits a medium "
            "shot or two-shot of people already seen in a wide shot, not a tight close-up. When a shot only needs to "
            "show people or things already in an earlier wide picture from nearer, prefer that shot's angle and crop "
            "it: a picture drawn again rarely keeps every seat, prop and light the same."
        )
    if rules.optional_keyframes:
        paragraphs.append(
            "Set keyframe to false for a shot no single picture can stand for (fast action, a camera moving through a "
            "place): its video is made from its description and reference images instead. Such a shot has no "
            "last_frame, and no shot matches it, nor does it match one."
        )
    id_fields = ["location", "characters", "props", "images"] + ["speaker"] * rules.lines
    named_fields = (
        ["summary", "visual"] + ["first_frame"] * rules.first_frames + ["last_frame"] * ends + ["camera"]
        + ["line"] * rules.lines
    )
    paragraphs += [
        f"In the fields that take ids ({', '.join(id_fields)}{' and the tracks' if rules.tracks else ''}), refer to "
        "characters, locations and props by their ids, and list the props visible in each shot. In the "
        f"{', '.join(named_fields[:-1])} and {named_fields[-1]}, call them by their names, as a viewer would.",
        "Some have other images besides their main one (listed with them, by id). In a shot's images, give the ids "
        "of the images of an entry that fit what the camera sees, such as a side view for a profile shot; an entry "
        "left out shows its main image. An image listed with a description shows the entry as that says, rather than "
        f"as its own description does. {_images_rule(reference_limit)}",
        *([_new_images_rule()] if reference_limit else []),
        "Add any character, location or prop not listed above to new_characters, new_locations or new_props with a "
        "new lowercase id. Props marked \"must match exactly\" are real objects, such as the product being "
        "advertised: show them as they are, never redesign, relabel or invent variants of them.",
    ]
    sound = []
    if rules.music:
        music = "Set music.needed to true only if the scene benefits from a score."
        if "music" in rules.tracks:
            music += (
                " To score it with one of the project's music tracks as it is, set music.track to its id. To bring "
                "back a recurring theme in a new form, set music.variation_of to its id instead and describe the "
                "variation. Otherwise leave both null and describe the music to make."
            )
        else:
            music += " Describe the music to make, and leave music.track and music.variation_of null."
        sound.append(music)
    if rules.ambience:
        ambience = "Describe the background sound of the place in ambience"
        sound.append(f"{ambience}; to use one of the project's ambience tracks, set ambience.track to its id."
                     if "ambience" in rules.tracks else f"{ambience}, and leave ambience.track null.")
    if rules.effects:
        effects = (
            "Give each shot the distinct sound events the audience should hear (none is fine), timed in seconds from "
            "the start of the shot; keep them within the shot's few seconds."
        )
        sound.append(f"{effects} To play one of the project's sound effect tracks, set the sound's track to its id; "
                     "it lasts as long as the track." if "effect" in rules.tracks else
                     f"{effects} Leave each sound's track null.")
    if rules.tracks:
        sound.append(
            "Use a track only as its kind: music tracks for music, ambience tracks for ambience, sound effect tracks "
            "for sounds. Reuse the project's audio rather than describing new sounds like it, and prefer the audio "
            "that belongs to a character, location or prop when it's in the scene or shot."
        )
    if rules.music or rules.ambience:
        sound.append(
            "The music's and ambience's captions are read by deaf and hard-of-hearing viewers, so name the sound as a "
            "viewer would, without the direction in their descriptions."
        )
    if sound:
        paragraphs.append(" ".join(sound))
    return paragraphs


def _example(rules: Writes, ends: bool = False, images: bool = True) -> dict:
    """The JSON the script is written in, with only the fields it writes (ends: whether shots can have end frames;
    images: whether its models take reference images, so it can ask for more)."""
    example = copy.deepcopy(_EXAMPLE)
    if not images:
        del example["new_images"]
    for cue in ("music", "ambience"):
        if not getattr(rules, cue):
            del example[cue]
        elif cue not in rules.tracks:
            example[cue].pop("track")
            example[cue].pop("variation_of", None)
    [shot] = example["shots"]
    if not rules.lines:
        for field in ("line", "delivery", "line_start_seconds", "speaker", "line_kind"):
            del shot[field]
    elif not rules.narration:
        shot["speaker"] = "the id of the character who says the line"
        shot["line_kind"] = "dialogue"
    elif not rules.dialogue:
        shot["speaker"] = "a character id whose voice it is, or null for the narrator"
        shot["line_kind"] = "narration"
    if not rules.first_frames:
        del shot["first_frame"]
    if not ends:
        del shot["last_frame"]
    if not rules.optional_keyframes:
        del shot["keyframe"]
    if not _matches(rules):
        del shot["match_shot"]
        del shot["crop"]
    if not rules.effects:
        del shot["sounds"]
    elif "effect" not in rules.tracks:
        shot["sounds"][0].pop("track")
    return example


def _prompt(
    project: Project,
    summaries: list[tuple[int, str]],
    direction: str | None,
    reference_limit: int,
    length: str,
    rules: Writes = EVERYTHING,
    *,
    ends: bool = False,
    sets: dict[str, list[str]] | None = None,
) -> str:
    called = names()
    return f"""You are writing the next {called.scene} of a {called.project}.

{_brief(project, summaries, direction, reference_limit, length, rules, ends=ends, sets=sets or {})}

Reply with only a JSON object in this format:
{json.dumps(_example(rules, ends, images=bool(reference_limit)), indent=2)}"""


# What the prompt says before a location's set, under the location.
_SET_HEADING = "Its set, seen from the entrance:"


def sets_in_words(ctx) -> dict[str, list[str]]:
    """What's where in the sets of the bible's locations that have one in use, by location, a line each."""
    return {location: describe_set(set_) for location, set_ in sets_in_use(ctx).items()}


def told_sets(
    ctx, script: Script, rewritten: Collection[str], before: dict[str, list[str]] | None
) -> dict[str, list[str]] | None:
    """What a changed script records it was told is where in its places' sets (Script.sets): the shots in rewritten (by
    ID) with the sets as they are now, and the others as was recorded before. A place goes by all of its shots, since
    one left as it was can still have things where the set doesn't; one no shot is at is as told now. A script that
    doesn't say (before is None) goes on not saying until every shot is rewritten."""
    kept = {shot.location for shot in script.shots if shot.assigned_id not in rewritten}
    if before is None and len(rewritten) < len(script.shots):
        return None
    told = {place: words for place, words in (before or {}).items() if place in kept}
    return told | {place: words for place, words in sets_in_words(ctx).items() if place not in kept}


def before_sets(ctx, script: Script) -> list[str]:
    """The locations whose sets, as they are now, a script was written before, of those the scene is staged at with it,
    since only the shots there are drawn in their sets. Not one of which it was told that everything is where it is now
    (_moved), nor one without a set in use; and none for a script that doesn't say what it was told."""
    if script.sets is None:
        return []
    told, now = script.sets, sets_in_words(ctx)
    return [place for place in staged_locations(ctx, script.shots)
            if place in now and _moved(told.get(place), now[place])]


def _moved(told: list[str] | None, now: list[str]) -> bool:
    """Whether what a script was told of a set (describe_set's lines; None for nothing) has something elsewhere than
    the set has it now, or hasn't something it has. The room's size, the order things are told in, and a name alone
    put nothing on another side."""
    if told is None:
        return True
    # By what each is, with how many, its places in words.
    parted = ([line.rpartition(": ") for line in lines[1:]] for lines in (told, now))
    before, after = ({name: places for name, _, places in lines} for lines in parted)
    if any(before[name] != after[name] for name in before.keys() & after.keys()):
        return True
    renamed, named = ([lines[name] for name in lines.keys() - other.keys()]
                      for lines, other in ((before, after), (after, before)))
    return sorted(renamed) != sorted(named)


def fits_set(ctx, script: Script, shots: Collection[str] | None) -> bool:
    """Whether a change of these shots (by ID; None for all) without words has any to fit to a set the script was
    written before."""
    before = before_sets(ctx, script)
    return any(shot.location in before and (shots is None or shot.assigned_id in shots) for shot in script.shots)


def _brief(
    project: Project,
    summaries: list[tuple[int, str]],
    direction: str | None,
    reference_limit: int,
    length: str,
    rules: Writes,
    *,
    ends: bool,
    sets: dict[str, list[str]],
) -> str:
    """What writing a scene's script or changing it goes by: the project and its bible, with what's where in its
    locations' sets (sets, a line each by location, see describe_set), the story so far, the scene's direction, the
    project's rules and how a script is written."""
    characters = "\n".join(f"- {c.id}: {c.name}, {c.description}{_images(c)}" for c in project.characters)
    locations = "\n".join(
        f"- {loc.id}: {loc.name}, {loc.description}{_images(loc)}"
        + ("".join(f"\n  - {line}" for line in [_SET_HEADING, *sets[loc.id]]) if loc.id in sets else "")
        for loc in project.locations
    )
    props = "\n".join(
        f"- {prop.id}: {prop.name}, {prop.description}" + (" (must match exactly)" if prop.must_match else "")
        + _images(prop)
        for prop in project.props
    )
    characters, locations, props = (text or "None yet." for text in (characters, locations, props))
    tracks = "\n\n".join(
        f"{track_kind(kind).heading}:\n"
        + ("\n".join(_track(project, t) for t in project.tracks if t.kind == kind) or "None.")
        for kind in track_steps()
        if kind in rules.tracks
    )
    audio = f"The project's own audio, by kind:\n{tracks}\n\n" if tracks else ""
    documents = "".join(
        f"\nProject document \"{document.name}\" (follow it):\n{document.text.strip()}\n"
        for document in project.documents
    )
    called = names()
    story = "\n".join(f"{called.capital_scene} {number}: {summary}" for number, summary in summaries)
    story = story or f"This is the first {called.scene}."
    must = "".join(
        f"\n{place}. {rule}" for place, rule in enumerate(project.rules, start=1)
    )
    must = f"\nRules every shot must keep to:{must}\n" if must else ""
    instructions = "\n".join(
        _rules(rules, reference_limit, length, ends, project_rules=bool(project.rules), sets=bool(sets))
    )
    return f"""Premise: {project.premise}
Visual style: {project.style or "Not specified."}
{documents}
Characters:
{characters}

Locations:
{locations}

Props (products, objects and logos):
{props}

{audio}Story so far:
{story}

Direction for this {called.scene}: {direction or "Continue the story naturally."}
{must}
{instructions}"""


# Script changes: a new take of the script, some of its shots rewritten by the text model as the user described, or
# to keep to the project's rules and fit the sets of its places (Pipeline.change_take).


def check_script_change(
    project: Project, script: Script, shots: list[str] | None, change: str, keep_as_rule: bool, *,
    fits: bool | None = None,
) -> tuple[list[str], str]:
    """The shots a change of the script rewrites, by ID in the script's order (every shot without shots), and the
    change in words, raising ValueError for a shot the script doesn't have, words that are too long, or none where
    nothing else asks for a change (a rule kept from words needs them; without words, the change applies the
    project's rules, and fits the script to the sets it was written before, where it has shots to fit: fits; None in a
    project that isn't staged)."""
    change = change.strip()
    if len(change) > MAX_CHANGE_CHARS:
        raise ValueError(f"A change can be described in at most {MAX_CHANGE_CHARS} characters")
    if keep_as_rule:
        if not change:
            raise ValueError("Describe the rule to keep")
        if len(change) > MAX_RULE_CHARS:
            raise ValueError(f"A rule can have at most {MAX_RULE_CHARS} characters; shorten it to keep it as one")
        if len(project.rules) >= MAX_RULES and change not in project.rules:
            raise ValueError(f"A project can have at most {MAX_RULES} rules")
    elif not change and not project.rules and not fits:
        nothing = "the project has no rules to apply, and these shots have no set to be fitted to"
        raise ValueError("Describe the change to make" + ("" if fits is None else f": {nothing}"))
    ids = [shot.assigned_id for shot in script.shots]
    if not ids:
        raise ValueError("The script has no shots to change")
    if shots is None:
        return ids, change
    if not shots:
        raise ValueError("Choose the shots to change")
    unknown = [shot for shot in shots if shot not in ids]
    if unknown:
        raise ValueError(f"The script has no shot {unknown[0]!r}")
    return [shot for shot in ids if shot in shots], change


def kept_rules(project: Project, change: str, keep_as_rule: bool) -> list[str]:
    """The project's rules once a change kept as a rule is added to them (once)."""
    if keep_as_rule and change not in project.rules:
        return [*project.rules, change]
    return list(project.rules)


# What a script adds to the bible: entries, and images of them.
_ADDED = ("new_characters", "new_locations", "new_props", "new_images")


def script_change_prompt(ctx, script: Script, shots: list[str], change: str) -> str:
    """What the text model is asked to rewrite the script's shots (by ID) with: what writing the script goes by, the
    script as the model writes one, and the change, or with none, to keep the shots to the project's rules, and to fit
    them to the sets the script was written before."""
    rules = writes(ctx.workflow)
    ends = _takes_end_frames(ctx, rules)
    length = _length_rule(ctx.current_scene.target_seconds, ctx.model(ctx.workflow.picture).clip_seconds, rules)
    reference_limit = _reference_limit(ctx)
    brief = _brief(
        ctx.project, ctx.previous_summaries(), ctx.current_scene.direction, reference_limit, length, rules,
        ends=ends, sets=sets_in_words(ctx),
    )
    places = [place for place, shot in enumerate(script.shots, start=1) if shot.assigned_id in shots]
    which = (
        "every shot" if len(places) == len(script.shots)
        else f"only shot {places[0]}" if len(places) == 1
        else f"only shots {', '.join(str(place) for place in places[:-1])} and {places[-1]}"
    )
    asked = f"The change to make: {change}" if change else _without_words(ctx, script, shots)
    called = names()
    task = (
        f"Rewrite {which} to make it, and keep {'them' if len(places) > 1 else 'it'} to every rule. Change only what "
        f"that needs, keeping the rest of each shot as it is, and keep the shots before and after in mind so the "
        f"{called.scene} still flows. Don't add, remove or reorder shots."
    )
    example = _example(rules, ends, images=bool(reference_limit))
    [shot_example] = example["shots"]
    reply = {
        "shots": [{"number": "the shot's number in the script (1 for the first)", **shot_example}],
        **{key: example[key] for key in _ADDED if key in example},
    }
    return f"""You are changing the script of a {called.scene} of a {called.project}.

{brief}

The script now, its shots in order (shot 1 is the first; match_shot gives an earlier shot's number):
{json.dumps(_as_written(script), indent=2)}

{asked}
{task}

Reply with only a JSON object in this format, with each shot you rewrote whole (leave out a shot that needs no change):
{json.dumps(reply, indent=2)}"""


def _without_words(ctx, script: Script, shots: Collection[str]) -> str:
    """What a change of these shots of the script (by ID) without words asks for: to keep to the project's rules, where
    it has any, and to fit the sets the script was written before, where there are any (check_script_change refuses it
    with neither). Asked for the rules, a script that doesn't say what it was told is fitted too: it may have been
    written before its set, and says afterwards that it was told it."""
    asked = []
    if ctx.project.rules:
        asked.append("Make the shots keep to the project's rules.")
    sets = sets_in_use(ctx).keys()
    with_sets = sets & set(staged_locations(ctx, script.shots))
    unsaid = script.sets is None and any(
        shot.location in with_sets and shot.assigned_id in shots for shot in script.shots
    )
    if unsaid or fits_set(ctx, script, shots):
        asked.append(
            "Make the shots at a place with a set fit it: where a shot puts something on another side than that shot's "
            "camera sees it in the set, say it as the set has it, everywhere the shot says it."
        )
        # The prompt tells the sets of those places too.
        elsewhere = dict.fromkeys(shot.location for shot in script.shots
                                  if shot.location in sets - with_sets and shot.assigned_id in shots)
        if elsewhere:
            where = in_words([ctx.location_name(place) for place in elsewhere])
            asked.append(f"The shots at {where} aren't drawn in the set there, so they needn't fit it.")
    return " ".join(asked)


def _as_written(script: Script) -> dict:
    """The script in the format the model writes one: shots without IDs, an earlier shot matched by its number, and
    without what only the server keeps."""
    places = {shot.id: place for place, shot in enumerate(script.shots, start=1)}
    written = script.model_dump(mode="json", exclude={"rules", "sets"})
    for shot in written["shots"]:
        shot.pop("id")
        for sound in shot["sounds"]:
            sound.pop("id")
        if shot["match_shot"] is not None:
            shot["match_shot"] = places.get(shot["match_shot"])
    return written


def changed_script(script: Script, reply: str, shots: list[str]) -> Script:
    """The script with the shots (by ID) the model rewrote in its reply in their place, each keeping its ID, and its
    sound effects theirs by their place in the shot, so what was made for a shot stays with it; the new entries the
    reply adds are added too. Raises StepError for a reply that rewrites a shot it wasn't asked to, or isn't valid."""
    data = json_reply(reply, "script")
    if not isinstance(data, dict) or not isinstance(data.get("shots"), list):
        raise StepError("The model's change isn't a JSON object with shots")
    ids = [shot.assigned_id for shot in script.shots]
    changed = script.model_copy(deep=True)
    rewritten: set[int] = set()
    for written in data["shots"]:
        if not isinstance(written, dict):
            raise StepError("The model's change has a shot that isn't a JSON object")
        number = written.pop("number", None)
        if not isinstance(number, int) or isinstance(number, bool) or not 1 <= number <= len(ids):
            raise StepError(f"The model's change rewrites a shot by number {number!r}, which isn't in the script")
        if ids[number - 1] not in shots:
            raise StepError(f"The model's change rewrites Shot {number}, which it wasn't asked to change")
        if number in rewritten:
            raise StepError(f"The model's change rewrites Shot {number} twice")
        rewritten.add(number)
        _as_parsed(written, ids[number - 1], lambda place: ids[place - 1] if 1 <= place <= len(ids) else None)
        try:
            shot = Shot.model_validate(written)
        except pydantic.ValidationError as error:
            raise invalid_reply("change", error, _ENTRIES, within=("shots", number - 1)) from error
        before = script.shots[number - 1].sounds
        for place, sound in enumerate(shot.sounds):
            sound.id = before[place].id if place < len(before) else None
        changed.shots[number - 1] = shot
    for field in _ADDED:
        try:
            entries = Script.model_validate({"summary": "", "shots": [], field: data.get(field) or []})
        except pydantic.ValidationError as error:
            raise invalid_reply("change", error, _ENTRIES) from error
        added = getattr(entries, field)
        if field == "new_images":
            # An image the script asked for already, asked for again, is the same image.
            asked = {(image.entry, image.id) for image in changed.new_images}
            added = [image for image in added if (image.entry, image.id) not in asked]
        getattr(changed, field).extend(added)
    return changed
