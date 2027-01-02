"""Helpers shared by the steps that picture a shot: its description, its reference images, and which stills it has.

A step that sends a shot's reference images says which, in order, with Step.references: the bible's images (asset
targets) and, for the keyframe and end frame, keyframes (shot targets): the keyframe of the earlier shot a shot
matches, and a shot's own keyframe for its end frame."""

from collections import Counter
from typing import TYPE_CHECKING

from server.production.models import MAIN_IMAGE, AssetKind, Character, Location, Project, Prop, Shot
from server.production.steps.base_step import InputFile, LeftOut, Step
from server.production.target import Target

if TYPE_CHECKING:
    from server.production.context import StepContext

MUST_MATCH = "must look exactly as in its reference image: same shape, colours, label and logo"
# Image models often draw several pictures in one when asked for a character reference (a sheet of views) or given a
# list of reference images (a collage of them), so a keyframe's and a reference image's prompts end by asking for one.
ONE_PICTURE = "Make one single picture that fills the whole frame, not a grid, collage, split screen or sheet of views."
# The steps that make a shot's stills: its keyframe, the still its video starts from, and its end frame, the still it
# ends on.
KEYFRAME = "keyframe"
END_FRAME = "end_frame"
# What a keyframe sent as a reference image is told to keep. Neither names a shot by its number, which changes when
# shots move and would make the pictures drawn from it stale.
MATCHED = "An earlier shot of this scene: keep its place, the people's clothes and the light, framed as described above"
OWN_KEYFRAME = "This shot's first frame: the same place, people and light, at the end of the shot"


def has_keyframe(ctx: "StepContext", shot: Shot) -> bool:
    """Whether the shot's video starts from a keyframe: the workflow makes them, and the shot doesn't go without."""
    return ctx.workflow.uses(KEYFRAME) and shot.keyframe


def has_end_frame(ctx: "StepContext", shot: Shot) -> bool:
    """Whether the shot ends on an end frame: it has a keyframe and a last frame, and the workflow makes them."""
    return has_keyframe(ctx, shot) and ctx.workflow.uses(END_FRAME) and bool(shot.last_frame.strip())


def keyframe_target(ctx: "StepContext", shot_id: str | None) -> Target:
    """A shot's keyframe as a reference: in the loaded scene, or with none loaded (a script being edited), without
    one."""
    return Target(scene=ctx.scene.number if ctx.scene is not None else None, shot=shot_id or "")


def matched_keyframe(ctx: "StepContext", shot: Shot) -> list[Target]:
    """The keyframe of the earlier shot this one matches, when it has a keyframe itself and the earlier one still has
    one (prepare_script checks both for a saved script); none otherwise."""
    if shot.match_shot is None or not has_keyframe(ctx, shot):
        return []
    if ctx.scene is not None:
        matched = next((each for each in ctx.shots() if each.id == shot.match_shot), None)
        if matched is None or not has_keyframe(ctx, matched):
            return []
    return [keyframe_target(ctx, shot.match_shot)]


def picture_input(ctx: "StepContext", reference: Target) -> InputFile:
    """The take a reference sends: a bible image's, or a shot's keyframe's."""
    return ctx.selected_media(_step_of(reference), reference)


def picture_dependency(reference: Target) -> tuple[str, Target]:
    return _step_of(reference), reference


def _step_of(reference: Target) -> str:
    return "reference_image" if reference.is_asset else KEYFRAME


def one_picture(prompt: str) -> str:
    """The prompt, ending by asking for one picture."""
    return f"{prompt}\n{ONE_PICTURE}"


def before_one_picture(prompt: str) -> str:
    """What a plan hashes in place of a prompt that ends by asking for one picture: the prompt as it was before it
    did, so takes made then stay current (a keyframe made again would make its video stale too)."""
    return prompt.removesuffix(f"\n{ONE_PICTURE}")


def describe_keyframe(project: Project, shot: Shot, references: list[Target]) -> str:
    """The prompt for the shot's keyframe: the frame it opens on, or without one, what happens in it, as one
    picture."""
    return one_picture(_describe(project, shot, references, [shot.first_frame or shot.visual]))


def describe_end_frame(project: Project, shot: Shot, references: list[Target]) -> str:
    """The prompt for the shot's end frame: the frame it ends on, as one picture."""
    return one_picture(_describe(project, shot, references, [shot.last_frame]))


def describe_video(
    project: Project, shot: Shot, references: list[Target], *, ends: bool = False, opens: bool = True,
    described: bool = True,
) -> str:
    """The prompt for the shot's video: what happens in it, the frame it opens on when it has one (unless opens is
    False), and with ends, the frame it ends on. described: whether it says what the shot's characters and props look
    like. A shot without a first frame gets the prompt it had before shots had first frames, so its takes stay
    current."""
    opening = [f"It opens on: {shot.first_frame}"] if shot.first_frame and opens else []
    # Only for a shot with an end frame, so others keep their prompt.
    ending = [f"It ends on: {shot.last_frame}"] if ends else []
    return _describe(project, shot, references, [shot.visual, *opening, *ending], described=described)


def _describe(
    project: Project, shot: Shot, references: list[Target], lines: list[str], *, described: bool = True
) -> str:
    """A prompt for a picture of the shot: lines, then what's in it (without its characters and props unless
    described), ending with what each of the reference images sent with it shows."""
    lines = list(lines)
    if shot.camera:
        lines.append(f"Camera: {shot.camera}")
    for character_id in shot.characters if described else []:
        character = project.character(character_id)
        if character is not None:
            lines.append(f"{character.name}: {_looks(character, shot)}")
    for prop_id in shot.props if described else []:
        prop = project.prop(prop_id)
        if prop is not None:
            name = f"{prop.name} ({MUST_MATCH})" if prop.must_match else prop.name
            lines.append(f"{name}: {_looks(prop, shot)}")
    location = project.location(shot.location) if shot.location else None
    if location is not None:
        lines.append(f"Location: {location.name}, {_looks(location, shot)}")
    if project.style:
        lines.append(f"Style: {project.style}")
    if references:
        lines.append("Reference images, in order:")
        lines += [f"{number}. {_shows(project, shot, reference)}" for number, reference in enumerate(references, 1)]
    return "\n".join(lines)


def _looks(entry: Character | Location | Prop, shot: Shot) -> str:
    """How a shot's text describes an entry in it: by each of its images the shot shows, an extra image with a
    description of its own by that, after its label as the list of reference images names it ("Side view: ..."), the
    others by the entry's description. A shot that shows none with a description of its own gets the entry's alone, as
    before images had them, so its takes stay current."""
    parts: list[str] = []
    for image_id in _chosen_images(entry, entry.id, shot):
        image = entry.extra_image(image_id) if image_id is not None else None
        part = f"{image.label}: {image.description}" if image is not None and image.description else entry.description
        if part not in parts:
            parts.append(part)
    if len(parts) == 1:
        return parts[0]
    return " ".join(part if part.endswith((".", "!", "?")) else f"{part}." for part in parts)


def _chosen_images(entry: Character | Location | Prop | None, asset_id: str, shot: Shot) -> list[str | None]:
    """The images of an entry a shot shows, in the order it chose them: None for the main image, which it shows when
    it chose none. An ID the entry doesn't have (one meant for another kind of entry with the same ID, or of an entry
    the bible doesn't have yet) is left out."""
    chosen = shot.images.get(asset_id) or [MAIN_IMAGE]
    picked = [image for image in chosen if image == MAIN_IMAGE or (entry and entry.extra_image(image))]
    return [None if image == MAIN_IMAGE else image for image in dict.fromkeys(picked or [MAIN_IMAGE])]


def _shows(project: Project, shot: Shot, reference: Target) -> str:
    """What a reference image shows: its entry's name, and an extra image's label; or for a keyframe, what to keep
    from it."""
    if not reference.is_asset:
        return OWN_KEYFRAME if reference.shot == shot.id else MATCHED
    entry = project.asset(*reference.asset_ref)
    if entry is None:
        return reference.asset_ref[1]
    image = entry.extra_image(reference.image) if reference.image is not None else None
    return f"{entry.name}, {image.label}" if image is not None else entry.name


def reference_targets(project: Project, shot: Shot) -> list[Target]:
    """Reference images of the bible assets shown in a shot, most important first, since pick_references keeps the
    first when a model takes fewer: must-match props (a product must look right), characters, the location, then
    other props. Each asset gives the images the shot chose for it, or its main image."""
    def images(kind: AssetKind, asset_id: str) -> list[Target]:
        entry = project.asset(kind, asset_id)
        return [Target.for_asset(kind, asset_id, image) for image in _chosen_images(entry, asset_id, shot)]

    def props(must_match: bool) -> list[Target]:
        return [
            target
            for prop_id in shot.props
            if (prop := project.prop(prop_id)) is not None and prop.must_match == must_match
            for target in images("prop", prop_id)
        ]

    targets = props(True) + [target for c in shot.characters for target in images("character", c)]
    if shot.location:
        targets += images("location", shot.location)
    return targets + props(False)


def pick_references(targets: list[Target], limit: int) -> list[Target]:
    """The references a model that takes at most limit gets, in the order of targets: every entry's first image
    before any entry's second, so one entry's extra images can't crowd another entry out."""
    images_so_far: Counter[tuple[AssetKind, str]] = Counter()
    ranks = []
    for index, target in enumerate(targets):
        ranks.append((images_so_far[target.asset_ref], index))
        images_so_far[target.asset_ref] += 1
    kept = {index for _, index in sorted(ranks)[:limit]}
    return [target for index, target in enumerate(targets) if index in kept]


def sent_references(ctx: "StepContext", step: Step, shot: Shot) -> list[Target]:
    """The bible's reference images a step that pictures the shot sends its model (see Step.references)."""
    return [target for target in step.references(ctx, shot) if target.is_asset]


def bible_references(ctx: "StepContext", step: Step, shot: Shot, room: int | None = None) -> list[Target]:
    """The bible's reference images of the shot, as many as the step's model takes (or room, when other images go
    first)."""
    limit = ctx.model(step).max_reference_images if room is None else room
    return pick_references(reference_targets(ctx.project, shot), max(limit, 0))


def left_out_references(
    ctx: "StepContext", step: Step, shot: Shot, wanted: list[Target] | None = None
) -> list[LeftOut]:
    """The reference images a step that pictures the shot would send (wanted: the bible's by default) but doesn't,
    since its model takes fewer."""
    limit = ctx.model(step).max_reference_images
    if not limit:
        reason = "The model takes no reference images"
    else:
        reason = f"The model takes only {limit} reference image{'' if limit == 1 else 's'}"
    sent = step.references(ctx, shot)
    wanted = reference_targets(ctx.project, shot) if wanted is None else wanted
    return [LeftOut(_step_of(target), target, reason) for target in wanted if target not in sent]


def reference_file_name(target: Target) -> str:
    if not target.is_asset:
        return f"picture:{KEYFRAME}:{target.shot}"
    # The main image's name is the one from before extra images, so existing shots' inputs don't change.
    image = "" if target.image is None else f":{target.image}"
    return f"reference:{target.asset_kind}:{target.asset_id}{image}"
