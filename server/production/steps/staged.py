"""Helpers shared by the steps that stage a scene in 3D (server/production/staging.py): a location's set, the scene's
staging, each staged shot's plate, and its keyframe drawn in layers.

A project stages its scenes when its workflow runs the staging step (the "Staging" choice, "in 3D"). A scene is staged
at each of its places on its own: a location that shots with a keyframe of their own (not cropped out of another's) are
at, and whose set isn't turned off (places). Each place has its staging (Target.for_place), which stays there, as it
was, while the scene has no shot there.

A place with a set is staged unless it's written down that it isn't (StagingSettings), and the shots at one that isn't
are drawn as without staging (why_unstaged). The person says so, or it's written down just before the place gets a set
it didn't have in use, or can have one again (Pipeline._keep_finished), where pictures there are done by then, so what's
finished doesn't go out of date because of the set: the person has the place staged if they want it. Without a set, only
the place most shots are at waits for one, while nothing is drawn there, and one the person wants staged.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, Literal

import numpy as np
import pydantic

from server.production import crops, layers, render
from server.production.models import MAIN_IMAGE, Record, Shot, Take
from server.production.names import names
from server.production.staging import Camera, Set, Staging
from server.production.steps.base_step import InputFile, Plan, StepError
from server.production.steps.shot_prompt import KEYFRAME, has_keyframe
from server.production.target import Target

if TYPE_CHECKING:
    from server.production.context import StepContext

SET, STAGING, PLATE = "set", "staging", "plate"


class SetSettings(Record):
    # Off for a place that isn't worth a set (a plain sky, a blur of a street): its shots are drawn as without staging.
    needed: bool = True


class StagingSettings(Record):
    # Whether the scene is staged at the place, as written down, or None while it isn't: it's then staged once the place
    # has a set (see why_unstaged).
    needed: bool | None = None


def stages(ctx: "StepContext") -> bool:
    """Whether the project's workflow stages its scenes in 3D."""
    return ctx.workflow.uses(STAGING)


def set_target(location: str) -> Target:
    return Target.for_asset("location", location)


def set_needed(ctx: "StepContext", location: str) -> bool:
    return SetSettings.model_validate(ctx.slot(SET, set_target(location)).settings).needed


def stageable(ctx: "StepContext") -> set[tuple[str, bool]]:
    """The bible's locations that scenes can be staged at, those whose set isn't turned off, each with whether it has
    one in use; none when the project doesn't stage."""
    if not stages(ctx):
        return set()
    return {(location.id, ctx.selected_take(SET, set_target(location.id)) is not None)
            for location in ctx.project.locations if set_needed(ctx, location.id)}


def places(ctx: "StepContext", shots: Sequence[Shot] | None = None) -> list[str]:
    """The locations the current scene can be staged at, in the order its shots come to them: of the bible's, those its
    drawn shots are at, but for one whose set is turned off. None when the project doesn't stage. shots: another script
    take's, for where the scene can be with that one; the script in use's without."""
    return list(_drawn_at(ctx, shots))


def _drawn_at(ctx: "StepContext", shots: Sequence[Shot] | None) -> Counter[str]:
    """How many drawn shots are at each of the scene's places (places)."""
    if not stages(ctx):
        return Counter()
    counted = Counter(shot.location for shot in (ctx.shots() if shots is None else shots)
                      if shot.location is not None and _drawn(ctx, shot))
    return Counter({location: count for location, count in counted.items()
                    if ctx.project.location(location) is not None and set_needed(ctx, location)})


# Why a scene isn't staged at a location: none of its shots is drawn there, or the location's set is turned off; it's
# written down that its shots are drawn from the script; or it has no set to stage them in.
Unstaged = Literal["no shots", "set off", "from the script", "no set"]


def _unstaged(ctx: "StepContext", location: str, shots: Sequence[Shot] | None = None) -> Unstaged | None:
    """Why the current scene isn't staged at a location, or None when it is, whether its staging is made or not. shots:
    as places has them."""
    drawn_at = _drawn_at(ctx, shots)
    if location not in drawn_at:
        return "no shots" if set_needed(ctx, location) else "set off"
    slot = ctx.slot(STAGING, Target.for_place(ctx.current_scene.number, location))
    needed = StagingSettings.model_validate(slot.settings).needed
    if needed is not None:
        return None if needed else "from the script"
    if ctx.selected_take(SET, set_target(location)) is not None:
        return None
    main = location == drawn_at.most_common(1)[0][0]
    return None if main and not _any_drawn(ctx, location, shots) else "no set"


def _any_drawn(ctx: "StepContext", location: str, shots: Sequence[Shot] | None = None) -> bool:
    """Whether a shot at a location has a keyframe in use that was drawn there, or uploaded, so the place waits for no
    set; not one from where the shot was before. shots: as places has them."""
    scene, there = ctx.current_scene.number, shots_at(ctx, ctx.shots() if shots is None else shots, location)
    for shot in there:
        in_use = ctx.selected_take(KEYFRAME, Target.for_shot(scene, shot.assigned_id))
        take = _drawn_as(ctx, in_use) or in_use
        if take is None:
            continue
        # The places whose set or reference images it was made from, or could have been.
        of = {each.output.split("/")[2] for each in [*(take.inputs or []), *take.left_out]
              if each.output.startswith((f"{SET}/location/", "reference_image/location/"))}
        if not of or location in of:
            return True
    return False


def why_unstaged(ctx: "StepContext", location: str) -> str | None:
    """Why the current scene isn't staged at a location, for people to read, or None when it is."""
    why, name = _unstaged(ctx, location), ctx.location_name(location)
    if why is None:
        return None
    return {
        "no shots": f"No shot is drawn at {name}",
        "set off": f"{name} needs no set: its shots are drawn as without staging",
        "from the script": f"{name} isn't staged in this {names().scene}: its shots are drawn from the script",
        "no set": f"{name} has no set, so its shots are drawn as without staging",
    }[why]


def lacks_set(ctx: "StepContext", location: str) -> bool:
    """Whether it's only for want of a set that the current scene isn't staged at a location: once it has one, it is.
    Not where something is drawn, which goes on without it."""
    return _unstaged(ctx, location) == "no set" and not _any_drawn(ctx, location)


def staged_locations(ctx: "StepContext", shots: Sequence[Shot] | None = None) -> list[str]:
    """The locations the current scene is staged at, in the order its shots come to them. shots: as places has them."""
    return [location for location in places(ctx, shots) if _unstaged(ctx, location, shots) is None]


def is_staged(ctx: "StepContext", shot: Shot) -> bool:
    """Whether a shot of the current scene is staged: drawn, at a location the scene is staged at."""
    return _drawn(ctx, shot) and shot.location is not None and _unstaged(ctx, shot.location) is None


def why_shot_unstaged(ctx: "StepContext", shot: Shot) -> str | None:
    """Why a shot of the current scene that's drawn isn't staged, for people to read: its place isn't (why_unstaged).
    None for one that is, or that isn't drawn."""
    return why_unstaged(ctx, shot.location) if _drawn(ctx, shot) and shot.location is not None else None


def _drawn_as(ctx: "StepContext", take: Take | None) -> Take | None:
    """The keyframe take that one was first drawn as, before it was cropped or changed: itself, when it's neither. None
    for none, and for one cropped from a keyframe the scene hasn't any more."""
    # A take is only made from one that was there before it, so this ends.
    while take is not None and take.source in ("cropped", "changed") and take.inputs:
        made_from = take.inputs[0]
        source = ctx.current_scene.slots.get(made_from.output)
        take = None if source is None else next((each for each in source.takes if each.number == made_from.take), None)
    return take


def pictured_from_staging(ctx: "StepContext", shot: Shot) -> bool:
    """Whether a shot's keyframe shows where a staging put everyone: its take in use was drawn on a plate, or was
    cropped or changed from one that was. The take says so, not whether the shot is staged now, since a keyframe can be
    kept when its place's set is turned off, or the project isn't staged any more. An uploaded one shows what its maker
    wanted, unless it's the very picture of an earlier take. Before there's a take: whether the shot, or the one it's
    cropped out of, is staged."""
    slot = ctx.slot(KEYFRAME, Target.for_shot(ctx.current_scene.number, shot.assigned_id))
    in_use = slot.selected_take()
    take = None if in_use is None else next(each for each in slot.takes if each.content_hash == in_use.content_hash)
    if take is None:
        shots = {each.id: each for each in ctx.shots()}
        # A shot only matches an earlier one, so this ends.
        while shot.crop and shot.match_shot in shots:
            shot = shots[shot.match_shot]
        return is_staged(ctx, shot)
    take = _drawn_as(ctx, take)
    return take is not None and any(each.output.startswith(f"{PLATE}/") for each in take.inputs or [])


def staged_shots(ctx: "StepContext") -> list[Shot]:
    """The current scene's staged shots, in the script's order."""
    staged = staged_locations(ctx)
    return [shot for shot in ctx.shots() if _drawn(ctx, shot) and shot.location in staged]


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
        raise StepError(no_staging(ctx, location))
    return take


def no_staging(ctx: "StepContext", location: str | None = None) -> str:
    """What the person is told where the current scene has to be staged first: at a location, which is named when the
    scene has others."""
    which = f" at {ctx.location_name(location)}" if location is not None and len(places(ctx)) > 1 else ""
    return f"{ctx.scene_name(ctx.current_scene.number).capitalize()} has no staging{which} yet"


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
