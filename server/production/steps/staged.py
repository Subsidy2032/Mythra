"""Helpers shared by the steps that stage a scene in 3D (server/production/staging.py): a location's set, the scene's
staging, each staged shot's plate, and its keyframe drawn in layers.

A project stages its scenes when its workflow runs the staging step (the "Staging" choice, "in 3D"). A scene is staged
at one location, the one most of its drawn shots are at whose set is needed; its shots there that have a keyframe of
their own (not cropped out of another's) are staged, and the rest are drawn as without staging. Its staging is that
place's (Target.for_place), so one it had at another place is kept there, as it was, for when it's staged there again.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import replace
from typing import TYPE_CHECKING

import numpy as np
import pydantic

from server.production import crops, layers, render
from server.production.models import MAIN_IMAGE, Record, Shot, Take
from server.production.staging import Camera, Set, Staging
from server.production.steps.base_step import InputFile, Plan, StepError
from server.production.steps.shot_prompt import has_keyframe
from server.production.target import Target

if TYPE_CHECKING:
    from server.production.context import StepContext

SET, STAGING, PLATE = "set", "staging", "plate"


class SetSettings(Record):
    # Off for a place that isn't worth a set (a plain sky, a blur of a street): its shots are drawn as without staging.
    needed: bool = True


def stages(ctx: "StepContext") -> bool:
    """Whether the project's workflow stages its scenes in 3D."""
    return ctx.workflow.uses(STAGING)


def set_target(location: str) -> Target:
    return Target.for_asset("location", location)


def set_needed(ctx: "StepContext", location: str) -> bool:
    return SetSettings.model_validate(ctx.slot(SET, set_target(location)).settings).needed


def staged_location(ctx: "StepContext", shots: Sequence[Shot] | None = None) -> str | None:
    """The location the current scene is staged at: of the locations its drawn shots are at, whose set is needed, the
    one most of them are at (the first of those, in a tie); None without one, or when the project doesn't stage. shots:
    another script take's, for where the scene is staged with that one; the script in use's without."""
    if not stages(ctx):
        return None
    counted = Counter(
        shot.location for shot in (ctx.shots() if shots is None else shots)
        if _drawn(ctx, shot) and shot.location and ctx.project.location(shot.location) is not None
        and set_needed(ctx, shot.location)
    )
    return counted.most_common(1)[0][0] if counted else None


def why_unstaged(ctx: "StepContext", location: str) -> str | None:
    """Why the current scene isn't staged at a location, for people to read, or None when it is."""
    staged = staged_location(ctx)
    if staged == location:
        return None
    return "No shot is at a place with a set" if staged is None else (
        f"The scene is staged at {ctx.location_name(staged)}")


def is_staged(ctx: "StepContext", shot: Shot) -> bool:
    """Whether a shot of the current scene is staged: drawn, at the scene's staged location."""
    return _drawn(ctx, shot) and shot.location is not None and shot.location == staged_location(ctx)


def pictured_from_staging(ctx: "StepContext", shot: Shot) -> bool:
    """Whether a shot's keyframe shows where a staging put everyone: its take in use was drawn on a plate, or was
    cropped or changed from one that was. The take says so, not whether the shot is staged now, since a keyframe can be
    kept when its place's set is turned off, or the project isn't staged any more. An uploaded one shows what its maker
    wanted, unless it's the very picture of an earlier take. Before there's a take: whether the shot, or the one it's
    cropped out of, is staged."""
    slot = ctx.slot("keyframe", Target.for_shot(ctx.current_scene.number, shot.assigned_id))
    in_use = slot.selected_take()
    take = None if in_use is None else next(each for each in slot.takes if each.content_hash == in_use.content_hash)
    if take is None:
        shots = {each.id: each for each in ctx.shots()}
        # A shot only matches an earlier one, so this ends.
        while shot.crop and shot.match_shot in shots:
            shot = shots[shot.match_shot]
        return is_staged(ctx, shot)
    # A take is only made from one that was there before it, so this ends too.
    while take is not None and take.source in ("cropped", "changed") and take.inputs:
        made_from = take.inputs[0]
        source = ctx.current_scene.slots.get(made_from.output)
        take = None if source is None else next((each for each in source.takes if each.number == made_from.take), None)
    return take is not None and any(each.output.startswith(f"{PLATE}/") for each in take.inputs or [])


def staged_shots(ctx: "StepContext") -> list[Shot]:
    location = staged_location(ctx)
    return [] if location is None else shots_at(ctx, ctx.shots(), location)


def shots_at(ctx: "StepContext", shots: Sequence[Shot], location: str) -> list[Shot]:
    """Those of a script's shots that are staged when its scene is staged at this location."""
    return [shot for shot in shots if _drawn(ctx, shot) and shot.location == location]


def _drawn(ctx: "StepContext", shot: Shot) -> bool:
    """Whether the shot's keyframe is drawn by the image model: it has one, not cropped out of another's."""
    return has_keyframe(ctx, shot) and not shot.crop


# Reading takes


def set_take(ctx: "StepContext", location: str) -> Take:
    """The location's set in use, raising StepError while it has none."""
    take = ctx.selected_take(SET, set_target(location))
    if take is None or take.content is None:
        name = ctx.project.location(location)
        raise StepError(f"{name.name if name else location} has no set yet")
    return take


def sets_in_use(ctx: "StepContext") -> dict[str, Set]:
    """The sets of the bible's locations, by location, while the project stages its scenes: each needed set's take in
    use, if it has one that reads. What a script is told of its places (see describe_set)."""
    if not stages(ctx):
        return {}
    sets = {}
    for location in ctx.project.locations:
        target = set_target(location.id)
        # Only a location's slot that's there already: looking one up makes it.
        if target.slot_key(SET) not in ctx.project.project_slots or not set_needed(ctx, location.id):
            continue
        take = ctx.selected_take(SET, target)
        if take is None or take.content is None:
            continue
        try:
            sets[location.id] = read_set(take)
        except StepError:
            continue
    return sets


def staging_take(ctx: "StepContext", location: str) -> Take:
    """The current scene's staging in use at one of its places, raising StepError while it has none there."""
    take = ctx.selected_take(STAGING, Target.for_place(ctx.current_scene.number, location))
    if take is None or take.content is None:
        raise StepError(no_staging(ctx))
    return take


def no_staging(ctx: "StepContext") -> str:
    """What the person is told where the current scene has to be staged first."""
    return f"{ctx.scene_name(ctx.current_scene.number).capitalize()} has no staging yet"


def staging_of_shot(ctx: "StepContext", shot: Shot) -> Take:
    """The staging in use that a shot of the current scene is drawn from, its place's, raising StepError for a shot
    that isn't staged, and while there's none."""
    if shot.location is None or not is_staged(ctx, shot):
        raise StepError(f"{ctx.shot_name(shot.assigned_id)} isn't staged")
    return staging_take(ctx, shot.location)


def read_set(take: Take) -> Set:
    """A set take as a Set (read once per content, and not to be changed), raising StepError for one that isn't."""
    return _read(Set, take, "set")


def read_staging(take: Take) -> Staging:
    """A staging take as a Staging (read once per content, and not to be changed), raising StepError for one that
    isn't."""
    return _read(Staging, take, "staging")


_read_takes: dict[tuple[str, str], Record] = {}


def _read[T: Record](model: type[T], take: Take, what: str) -> T:
    key = (what, take.content_hash)
    found = _read_takes.get(key)
    if found is None:
        try:
            found = model.model_validate(take.content)
        except pydantic.ValidationError as error:
            raise StepError(f"The {what} isn't valid: {error}") from error
        if len(_read_takes) >= 128:
            _read_takes.clear()
        _read_takes[key] = found
    assert isinstance(found, model)
    return found


def unseen_change(ctx: "StepContext", take: Take, plan: Plan) -> bool:
    """Whether a staged shot's plate, or its keyframe, was made from its plan but for the location's set, which has
    changed since only where the shot's camera doesn't see it: it would be drawn from the same view again. A change of
    the look in words, or of the names of what's seen, is in the plan's prompt too, so it's never one of these. No for
    a plan without a set."""
    file = plan.files.get("set")
    if file is None:
        return False
    for then in ctx.slot(file.step, file.target).takes:
        made_from = replace(plan, files={**plan.files, "set": replace(file, take=then)})
        if then.content_hash == file.take.content_hash or ctx.plan_hash(made_from) != take.input_hash:
            continue
        try:
            before, now = read_set(then), read_set(file.take)
        except StepError:
            return False
        camera = Camera.model_validate(plan.params["camera"])
        return render.seen_alike(before, now, camera, crops.aspect_value(plan.params["aspect_ratio"]))
    return False


# The location's reference images: what its set is made from, and its signs are cut out of


def location_images(ctx: "StepContext", location: str) -> list[tuple[str, Target]]:
    """The location's reference images, by image ID (MAIN_IMAGE first), with their targets."""
    entry = ctx.project.location(location)
    if entry is None:
        return []
    return [(MAIN_IMAGE, Target.for_asset("location", location))] + [
        (image.id, Target.for_asset("location", location, image.id)) for image in entry.extra_images
    ]


def sign_files(ctx: "StepContext", location: str, set_: Set) -> dict[str, InputFile]:
    """The reference images the set's signs are cut out of, by file name, as takes in use."""
    wanted = {sign.image for sign in set_.signs}
    return {
        f"sign:{image}": ctx.selected_media("reference_image", target)
        for image, target in location_images(ctx, location)
        if image in wanted and ctx.selected_take("reference_image", target) is not None
    }


def sign_pictures(ctx: "StepContext", set_: Set, files: dict[str, InputFile]) -> dict[str, np.ndarray]:
    """The set's signs' pictures by name, cut out of the reference images in files (as sign_files names them); one
    whose image isn't there, or that can't be read, is left out."""
    images: dict[str, np.ndarray] = {}
    pictures = {}
    for sign in set_.signs:
        file = files.get(f"sign:{sign.image}")
        if file is None:
            continue
        if sign.image not in images:
            try:
                images[sign.image] = layers.decode(ctx.read_media(file.take))
            except ValueError:
                continue
        piece = layers.cut_sign(images[sign.image], sign.crop)
        if piece is not None:
            pictures[sign.name] = piece
    return pictures
