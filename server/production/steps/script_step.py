"""Writes a scene as a list of shots, from the premise, the bible, earlier scenes and the user's direction."""

import json
from dataclasses import dataclass
from typing import Literal, get_args

import pydantic

from server.clients.payloads import TextInput
from server.constants.ai_platforms import ModelType
from server.production.models import (
    MAIN_IMAGE,
    AssetKind,
    LineKind,
    Project,
    SceneState,
    Script,
    Shot,
    Take,
    Track,
    TrackKind,
)
from server.production.steps.base_step import Plan, Step, StepError, StepOutput
from server.production.steps.reference_image_step import PICTURE_STEPS
from server.production.steps.tracks import track_kind, track_steps
from server.production.steps.video_step import VideoStep
from server.production.target import Target

# How fast a line is spoken, for the prompt's advice on how long a shot with a line has to be.
WORDS_PER_SECOND = 2.5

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
    "shots": [
        {
            "visual": "What happens in the shot as the camera sees it, with characters, places and props by name",
            "first_frame": "The still picture the shot opens on, carrying on from where the shot before ends",
            "camera": "Framing and movement, e.g. wide, slow push in",
            "location": "a location id",
            "characters": ["character ids visible in the shot"],
            "props": ["prop ids visible in the shot"],
            "images": {"an id from characters, location or props": ["main", "or one of its other image ids"]},
            "line": "One spoken line, or empty",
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
    AFTER = None
    BEFORE = None
    UPLOADABLE = False
    # It adds the characters, locations and props a script brings to the bible, and numbers new shots and effects.
    EXCLUSIVE = True

    def targets(self, ctx):
        return [Target.for_scene(ctx.current_scene.number)]

    def plan(self, ctx, target):
        project = ctx.project
        direction = ctx.current_scene.direction
        target_seconds = ctx.current_scene.target_seconds
        length = _length_rule(target_seconds, ctx.model(VideoStep()).clip_seconds)
        hash_basis = {
            "premise": project.premise,
            "style": project.style,
            "direction": direction,
            "documents": [[document.name, document.text] for document in project.documents],
        }
        # Left out without a target, so scripts written before scenes had one aren't outdated.
        if target_seconds is not None:
            hash_basis["target_seconds"] = target_seconds
        return Plan(
            prompt=_prompt(project, ctx.previous_summaries(), direction, _reference_limit(ctx), length),
            # The bible, earlier scenes and the video model are context; only these make a script outdated.
            # Documents are instructions, like the premise.
            hash_basis=hash_basis,
        )

    def produce(self, ctx, target, plan):
        # A script has many rules to keep (declared IDs, the bible's images, track kinds); reasoning keeps them.
        reply = ctx.client(self, plan).generate(TextInput(plan.prompt, reasoning=True))
        script = parse_script(reply)
        script = prepare_script(ctx.project, ctx.current_scene, script, keep_ids=False)
        return StepOutput(content=script.model_dump(mode="json"))

    def check_take(self, ctx, take: Take):
        try:
            Script.model_validate(take.content)
        except pydantic.ValidationError as error:
            return f"Script is invalid: {error}"
        return None

    def outdated(self, ctx, take: Take):
        """The bible is only context for a script, but one that uses something deleted since, or a track as a kind it
        isn't any more, has to be written again."""
        script = Script.model_validate(take.content)
        problems = [problem for use in script_uses(script) if (problem := _missing(ctx.project, use)) is not None]
        return f"The script uses {'; '.join(problems)}" if problems else None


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


def parse_script(reply: str) -> Script:
    """Parse a model's reply into a Script, tolerating a surrounding Markdown code fence, and any line_kind for a shot
    without a line (models write "" or "none" there), which is narration since nothing is said."""
    text = reply.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        text = text.rsplit("```", 1)[0]
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise StepError(f"The model's script isn't JSON: {error}") from error
    shots = data.get("shots") if isinstance(data, dict) else None
    for shot in shots if isinstance(shots, list) else []:
        if isinstance(shot, dict) and not shot.get("line") and shot.get("line_kind") not in get_args(LineKind):
            shot["line_kind"] = "narration"
    try:
        return Script.model_validate(data)
    except pydantic.ValidationError as error:
        raise StepError(f"The model's script isn't valid: {error}") from error


def prepare_script(project: Project, scene: SceneState, script: Script, *, keep_ids: bool) -> Script:
    """Give shots and sound effects IDs, check every reference, and add new characters and locations to the bible.

    Generated scripts always get fresh IDs; edited scripts keep the IDs they have. IDs are never reused within a
    scene, so outputs of a removed shot or effect can't be mistaken for a new one's.
    """
    script = script.model_copy(deep=True)
    used_shots, used_effects = set(), set()
    for key in scene.slots:
        parts = key.split("/")
        if len(parts) >= 2:
            used_shots.add(parts[1])
        if len(parts) == 3:
            used_effects.add(parts[2])
    effects = [effect for shot in script.shots for effect in shot.sounds]
    scene.next_shot_number = _assign_ids(script.shots, used_shots, "shot", scene.next_shot_number, keep_ids)
    scene.next_effect_number = _assign_ids(effects, used_effects, "sfx", scene.next_effect_number, keep_ids)

    characters = {c.id for c in project.characters} | {c.id for c in script.new_characters}
    locations = {loc.id for loc in project.locations} | {loc.id for loc in script.new_locations}
    props = {prop.id for prop in project.props} | {prop.id for prop in script.new_props}
    for shot in script.shots:
        unknown = [c for c in shot.characters if c not in characters]
        if shot.speaker is not None and shot.speaker not in characters:
            unknown.append(shot.speaker)
        if unknown:
            raise StepError(f"{shot.id} refers to unknown characters: {', '.join(unknown)}")
        if shot.location is not None and shot.location not in locations:
            raise StepError(f"{shot.id} refers to unknown location {shot.location!r}")
        unknown_props = [p for p in shot.props if p not in props]
        if unknown_props:
            raise StepError(f"{shot.id} refers to unknown props: {', '.join(unknown_props)}")
        _check_images(project, shot)
        if shot.line_kind == "dialogue" and (shot.speaker is None or not shot.line):
            raise StepError(f"{shot.id} is dialogue, so it needs a line and a speaker")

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
    for shot in script.shots:
        for effect in shot.sounds:
            if effect.track is not None:
                track = _check_track(project, effect.track, "effect", f"{effect.id} in {shot.id}")
                # It plays for as long as the track lasts.
                effect.duration_seconds = track.duration_seconds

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
    return script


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


def _check_images(project: Project, shot: Shot) -> None:
    """A shot's images must be of entries in the shot, and be ones they have: MAIN_IMAGE, or an extra image."""
    shown = _shown(shot)
    for asset_id, images in shot.images.items():
        kinds = [kind for kind, entry_id in shown if entry_id == asset_id]
        if not kinds:
            raise StepError(f"{shot.id} chooses images of {asset_id!r}, which isn't in the shot")
        # Entries the script adds aren't in the bible yet, and have only a main image.
        entries = [entry for kind in kinds if (entry := project.asset(kind, asset_id)) is not None]
        for image in images:
            if image != MAIN_IMAGE and not any(entry.extra_image(image) for entry in entries):
                raise StepError(f"{shot.id} chooses image {image!r} of {asset_id!r}, which has no such image")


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
    taking any takes, or 0 when neither takes any."""
    return min((limit for step in PICTURE_STEPS if (limit := ctx.model(step).max_reference_images)), default=0)


def _images_rule(reference_limit: int) -> str:
    """What the prompt says about how many images a shot can choose."""
    if not reference_limit:
        return "The image and video models take no reference images, so leave images empty."
    images = "1 reference image" if reference_limit == 1 else f"{reference_limit} reference images"
    return f"""Only {images} are sure to reach a shot's pictures, every entry's first image before any
entry's second, so give an entry more than one image only when it matters and the shot shows few
entries."""


def _length_rule(target_seconds: int | None, clip_seconds: tuple[int, ...]) -> str:
    """What the prompt says about the scene's length and its shots' seconds."""
    if target_seconds is None:
        rule = "Make the scene as long as the story needs."
    else:
        rule = f"This scene should run about {target_seconds} seconds: its shots' seconds add up to about that."
    if not clip_seconds:
        clips = "Keep each shot to a few seconds."
    elif list(clip_seconds) == list(range(clip_seconds[0], clip_seconds[-1] + 1)):
        clips = f"The video model makes clips of {clip_seconds[0]} to {clip_seconds[-1]} seconds."
    else:
        lengths = ", ".join(str(seconds) for seconds in clip_seconds[:-1]) + f" or {clip_seconds[-1]}"
        clips = f"The video model makes clips of {lengths} seconds, so give each shot one of those."
    return f"""{rule} Give each shot its length in seconds. {clips}
A spoken line takes about {WORDS_PER_SECOND:g} words a second plus a short pause, and its shot has to be
long enough for it."""


def _images(entry) -> str:
    """An entry's other images, for the prompt's list of the bible."""
    if not entry.extra_images:
        return ""
    return f" (other images: {', '.join(f'{image.id}: {image.label}' for image in entry.extra_images)})"


def _track(project: Project, track: Track) -> str:
    """A track for the prompt's list of the project's audio, with what it belongs to."""
    line = f"- {track.id}: {track.name}, {track.duration_seconds:.0f}s"
    if track.description:
        line += f", {track.description}"
    if track.owner is not None:
        owner = project.asset(track.owner.kind, track.owner.id)
        line += f" (belongs to {track.owner.kind} {track.owner.id}" + (f", {owner.name})" if owner else ")")
    return line


def _prompt(
    project: Project, summaries: list[tuple[int, str]], direction: str | None, reference_limit: int, length: str
) -> str:
    characters = "\n".join(f"- {c.id}: {c.name}, {c.description}{_images(c)}" for c in project.characters)
    locations = "\n".join(f"- {loc.id}: {loc.name}, {loc.description}{_images(loc)}" for loc in project.locations)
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
    )
    documents = "".join(
        f"\nProject document \"{document.name}\" (follow it):\n{document.text.strip()}\n"
        for document in project.documents
    )
    story = "\n".join(f"Scene {number}: {summary}" for number, summary in summaries) or "This is the first scene."
    return f"""You are writing the next scene of a movie.

Premise: {project.premise}
Visual style: {project.style or "Not specified."}
{documents}
Characters:
{characters}

Locations:
{locations}

Props (products, objects and logos):
{props}

The project's own audio, by kind:
{tracks}

Story so far:
{story}

Direction for this scene: {direction or "Continue the story naturally."}

Break the scene into shots, with at most one spoken line per shot. {length}
A line starts when its shot does, unless line_start_seconds says how many seconds later. Start it
later when action comes first, always when the speaker's mouth is busy or hidden at first (drinking,
eating, a hand over it), and make the shot long enough for that action and the line.
A video model plays what it's asked at its own pace and rushes a crowded shot, so give each shot
about one action for every two or three seconds of it, and split a shot that needs more.
Each shot's video starts from a still picture of its first frame, drawn from first_frame: describe
the moment the shot opens on, before its action, as one picture. Carry on from where the shot before
ends, so an action already shown isn't shown again (after a drink, the bottle is already lowered).
In the fields that take ids (location, characters, props, images, speaker and the tracks), refer to
characters, locations and props by their ids, and list the props visible in each shot. In the
summary, visual, first_frame, camera and line, call them by their names, as a viewer would.
Some have other images besides their main one (listed with them, by id). In a shot's images, give
the ids of the images of an entry that fit what the camera sees, such as a side view for a profile
shot; an entry left out shows its main image. {_images_rule(reference_limit)}
Add any character, location or prop not listed above to new_characters, new_locations or new_props
with a new lowercase id. Props marked "must match exactly" are real objects, such as the product
being advertised: show them as they are, never redesign, relabel or invent variants of them.
Set music.needed to true only if the scene benefits from a score. To score it with one of the
project's music tracks as it is, set music.track to its id. To bring back a recurring theme in a
new form, set music.variation_of to its id instead and describe the variation. Otherwise leave
both null and describe the music to make. Describe the background sound of the place in ambience;
to use one of the project's ambience tracks, set ambience.track to its id. Give each shot the
distinct sound events the audience should hear (none is fine), timed in seconds from the start of
the shot; keep them within the shot's few seconds. To play one of the project's sound effect
tracks, set the sound's track to its id; it lasts as long as the track. Use a track only as its
kind: music tracks for music, ambience tracks for ambience, sound effect tracks for sounds. Reuse the project's audio
rather than describing new sounds like it, and prefer the audio that belongs to a character,
location or prop when it's in the scene or shot. The music's and ambience's captions are read by
deaf and hard-of-hearing viewers, so name the sound as a viewer would, without the direction in
their descriptions.

Reply with only a JSON object in this format:
{json.dumps(_EXAMPLE, indent=2)}"""
