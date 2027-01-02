"""A staged shot's keyframe, drawn in layers on its plate (server/production/layers.py): the extras first, all in one
call, then the shot's characters one at a time, farthest first, each in their plain figure's place; then, only if the
staging asks for something to be added, a finishing pass over the whole picture.

Each character's call gets the picture so far with their figure laid over it (or, for someone small in the shot, a
piece of it around them, enlarged), and their reference images. Only the area around them is kept from its answer, and
what of the set stands in front of them is put back over it. Characters whose figures don't overlap are drawn at the
same time; one drawn over another waits for them.

It's one generation of the keyframe step, of several calls, each made through the step's client so it's charged.
"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass

import numpy as np

from server.clients.payloads import ImageInput
from server.clients.usage import Size
from server.production import layers
from server.production.models import Shot
from server.production.parts import colour_of
from server.production.staging import Camera, Extra, PlacedProp, Placement, seen_from
from server.production.steps.base_step import InputFile, Plan, Step, StepError
from server.production.steps.formats import aspect_ratio_for
from server.production.steps.shot_prompt import reference_file_name, reference_targets
from server.production.steps.staged import (
    PLATE,
    SET,
    STAGING,
    read_set,
    read_staging,
    set_take,
    set_target,
    staging_of_shot,
)
from server.production.target import Target

# How many characters are drawn at the same time, at most.
AT_ONCE = 4
# The longest side of a character's reference image as it's sent.
REFERENCE_SIZE = 720


def character_references(ctx, step: Step, shot: Shot) -> list[Target]:
    """The reference images a staged shot's characters are drawn with: each character's the shot chose, as many as
    the model takes besides the picture it draws in."""
    room = max(ctx.model(step).max_reference_images - 1, 0)
    by_character: dict[str, list[Target]] = {}
    for target in reference_targets(ctx.project, shot):
        if target.asset_kind == "character":
            by_character.setdefault(target.asset_id or "", []).append(target)
    return [target for targets in by_character.values() for target in targets[:room]]


def size(ctx, step: Step, shot: Shot) -> Size:
    """About what a staged shot's keyframe asks: a call for each of its characters, each with the picture and their
    reference images, one for the extras and one to finish when the staging has them. Who of them is seen isn't known
    until the views are drawn, so every placed character counts."""
    characters = [each for each in dict.fromkeys(shot.characters) if ctx.project.character(each) is not None]
    calls = len(characters)
    with suppress(StepError):
        staging = read_staging(staging_of_shot(ctx, shot))
        shot_staging = staging.shots.get(shot.assigned_id)
        calls += bool(staging.extras) + bool(shot_staging is not None and shot_staging.add.strip())
    references = character_references(ctx, step, shot)
    return Size(chars=1200, images=1 + round(len(references) / max(len(characters), 1)), calls=max(calls, 1))


def dependencies(ctx, step: Step, target: Target, shot: Shot) -> list[tuple[str, Target]]:
    found = [("script", Target.for_scene(target.scene_number))]
    if shot.location is not None:
        found.append((STAGING, Target.for_place(target.scene_number, shot.location)))
    found.append((PLATE, target))
    with suppress(StepError):
        found.append((SET, set_target(read_staging(staging_of_shot(ctx, shot)).location)))
    return found + [("reference_image", each) for each in character_references(ctx, step, shot)]


def plan(ctx, step: Step, target: Target, shot: Shot) -> Plan:
    staging = read_staging(staging_of_shot(ctx, shot))
    shot_staging = staging.shots.get(shot.assigned_id)
    if shot_staging is None:
        raise StepError(f"The staging has no camera for {ctx.shot_name(shot.assigned_id)}")
    set_file = set_take(ctx, staging.location)
    set_ = read_set(set_file)
    plate = ctx.selected_media(PLATE, target)
    references = character_references(ctx, step, shot)
    files = {
        "plate": plate,
        "set": InputFile(SET, set_target(staging.location), set_file),
        **{reference_file_name(each): ctx.selected_media("reference_image", each) for each in references},
    }
    placed = staging.placed(shot.assigned_id)
    people = {}
    for character in dict.fromkeys(shot.characters):
        entry = ctx.project.character(character)
        if entry is None or character not in placed:
            continue
        colour = colour_of(staging, character)
        images = [reference_file_name(each) for each in references if each.asset_id == character]
        people[character] = {
            "placement": placed[character].model_dump(mode="json", exclude={"character"}),
            "colour": list(colour),
            "prompt": person_prompt(entry.name, colour[0], placed[character].pose, seen_from(shot_staging.camera,
                                    placed[character]), shot_staging.doing.get(character, ""), len(images)),
            "references": images,
        }
    location = ctx.project.location(staging.location)
    look = set_.look or (location.description if location is not None else "")
    extras = extras_prompt(look, shot_staging.extras) if staging.extras else None
    finish = finish_prompt(look, shot_staging.add) if shot_staging.add.strip() else None
    prompts = [each["prompt"] for each in people.values()] + [each for each in (extras, finish) if each]
    return Plan(
        prompt="\n\n".join(prompts),
        params={
            "aspect_ratio": aspect_ratio_for(ctx.model(step), ctx.project.aspect_ratio),
            # What it reads of the staging, not the staging as a file: changing another shot's camera, or where
            # someone not in it stands, leaves it as it is.
            "camera": shot_staging.camera.model_dump(mode="json"),
            "props": [prop.model_dump(mode="json") for prop in staging.props],
            "extras_placed": [extra.model_dump(mode="json") for extra in staging.extras],
            "people": people,
            "extras": extras,
            "finish": finish,
        },
        files=files,
    )


@dataclass(frozen=True)
class _Drawn:
    """One character's answer laid into the picture it was drawn on: the picture after it, and where it's taken."""

    after: np.ndarray
    zone: np.ndarray


def draw(ctx, step: Step, target: Target, plan: Plan) -> bytes:
    """The keyframe, drawn in layers on the plate as the plan says."""
    params = plan.params
    set_ = read_set(plan.files["set"].take)
    picture = layers.decode(ctx.read_media(plan.files["plate"].take))
    height, width = picture.shape[:2]
    people = params["people"]
    shot_layers = layers.shot_layers(
        set_, Camera.model_validate(params["camera"]),
        {key: Placement.model_validate(each["placement"]) for key, each in people.items()},
        {key: (each["colour"][0], each["colour"][1]) for key, each in people.items()},
        [Extra.model_validate(each) for each in params["extras_placed"]],
        [PlacedProp.model_validate(each) for each in params["props"]], width, height,
    )

    def ask(prompt: str, images: list[bytes]) -> np.ndarray:
        answer = ctx.client(step, plan).generate(
            ImageInput(prompt=prompt, reference_images=tuple(images), aspect_ratio=params["aspect_ratio"]))
        try:
            return layers.decode(answer)
        except ValueError as error:
            raise StepError("The image model's answer isn't an image that can be read") from error

    if shot_layers.extras is not None and params["extras"]:
        figures, mask = shot_layers.extras
        given = layers.paste(picture, figures, mask)
        answer = layers.put_back(picture, ask(params["extras"], [layers.encode(given)]), (0, 0, width, height))
        picture = layers.blend(picture, answer, layers.kept(picture, answer, mask, np.zeros(mask.shape, np.uint8)))

    def person(layer: layers.Layer, before: np.ndarray) -> _Drawn:
        box = layers.crop_box(layer.mask)
        given = layers.cut(layers.paste(before, layer.figure, layer.mask), box)
        wanted = params["people"][layer.key]
        references = [layers.encode(layers.decode(ctx.read_media(plan.files[name].take)), REFERENCE_SIZE)
                      for name in wanted["references"]]
        answer = ask(wanted["prompt"], [layers.encode(given), *references])
        moved = layers.drift(given, answer, layers.cut(layer.mask, box))
        if moved > layers.MAX_DRIFT:
            name = ctx.project.character(layer.key)
            raise StepError(f"The image model redrew the whole picture instead of drawing "
                            f"{name.name if name else layer.key} in ({moved:.0%} of it changed); try again")
        after = layers.put_back(before, answer, box)
        return _Drawn(after, layers.kept(before, after, layer.mask, layer.front))

    for level in sorted({layer.level for layer in shot_layers.people}):
        group = [layer for layer in shot_layers.people if layer.level == level]
        # Leaving the pool waits for every call it started, even after one failed, so what each came to is known by the
        # time the run ends: _put_off (server/production/pipeline.py) relies on it to tell whether anything was made.
        with ThreadPoolExecutor(min(AT_ONCE, len(group))) as pool:
            drawn = list(pool.map(person, group, [picture] * len(group)))
        for each in drawn:
            picture = layers.blend(picture, each.after, each.zone)

    if params["finish"]:
        picture = layers.put_back(picture, ask(params["finish"], [layers.encode(picture)]), (0, 0, width, height))
    return layers.encode(picture)


def person_prompt(name: str, colour: str, pose: str, seen: str, doing: str, references: int) -> str:
    shows = "image 2" if references <= 1 else f"images 2 to {references + 1}"
    doing = f" {doing.strip()}" if doing.strip() else ""
    return (
        f"Image 1 is a film still in which a plain, bright {colour} dummy marks the place of a person. Replace the "
        f"{colour} dummy with {name}, the person in {shows}: the same face, hair, build and clothes.\n"
        f"{name} takes exactly the dummy's place: their head where its head is and as big as it, their shoulders, "
        f"arms and legs where its are, turned the same way. {name} is {pose}. We see them {seen}.{doing} {name} "
        "doesn't look at the camera.\n"
        f"{name} belongs in the scene: the same light, shadows, grain and sharpness as the rest of the still, with a "
        "soft shadow where they touch things.\n"
        "Change nothing else. The room, the furniture, the signs and the people already there stay exactly as they "
        f"are, and the framing doesn't move. Don't add anyone or anything else. Nothing {colour} is left."
    )


def extras_prompt(look: str, extras: str) -> str:
    who = extras.strip().rstrip(".") or "ordinary people who would be there"
    return (
        f"Image 1 is a film still of {look.rstrip('.')}, in which plain light grey dummies mark where people belong. "
        f"Replace every grey dummy with a different person: {who}. Each takes exactly the place, size, pose and "
        "direction of a dummy: the ones seen from behind are seen from behind.\n"
        "They belong in the scene: the same light, shadows, grain and sharpness as the rest of the still.\n"
        "Change nothing else. The room, the furniture and the signs stay exactly as they are, and the framing "
        "doesn't move. Add nobody else. No grey dummy is left."
    )


def finish_prompt(look: str, add: str) -> str:
    return (
        "Image 1 is a film still put together from parts. Make it one natural photograph: the same light, shadows, "
        "colours and film grain on everything, clean edges, soft shadows where people touch the furniture.\n"
        "Keep every person exactly where they are, with the same face, hair, clothes, size and pose, looking the "
        "same way, and keep the camera, the room, the furniture and the signs exactly as they are. Add only this: "
        f"{add.strip()}\n"
        f"A 35mm film still of {look.rstrip('.')}, with subtle grain. One single picture that fills the whole frame."
    )

