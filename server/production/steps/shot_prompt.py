"""Helpers shared by the steps that picture a shot: its description and its reference images."""

from collections import Counter
from typing import TYPE_CHECKING

from server.production.models import MAIN_IMAGE, AssetKind, Project, Shot
from server.production.steps.base_step import LeftOut, Step
from server.production.target import Target

if TYPE_CHECKING:
    from server.production.context import StepContext

MUST_MATCH = "must look exactly as in its reference image: same shape, colours, label and logo"
# Image models often draw several pictures in one when asked for a character reference (a sheet of views) or given a
# list of reference images (a collage of them), so a keyframe's and a reference image's prompts end by asking for one.
ONE_PICTURE = "Make one single picture that fills the whole frame, not a grid, collage, split screen or sheet of views."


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


def describe_video(project: Project, shot: Shot, references: list[Target]) -> str:
    """The prompt for the shot's video: what happens in it, and the frame it opens on when it has one. A shot without
    one gets the prompt it had before shots had first frames, so its takes stay current."""
    opening = [f"It opens on: {shot.first_frame}"] if shot.first_frame else []
    return _describe(project, shot, references, [shot.visual, *opening])


def _describe(project: Project, shot: Shot, references: list[Target], lines: list[str]) -> str:
    """A prompt for a picture of the shot: lines, then what's in it, ending with what each of the reference images
    sent with it shows."""
    lines = list(lines)
    if shot.camera:
        lines.append(f"Camera: {shot.camera}")
    for character_id in shot.characters:
        character = project.character(character_id)
        if character is not None:
            lines.append(f"{character.name}: {character.description}")
    for prop_id in shot.props:
        prop = project.prop(prop_id)
        if prop is not None:
            name = f"{prop.name} ({MUST_MATCH})" if prop.must_match else prop.name
            lines.append(f"{name}: {prop.description}")
    location = project.location(shot.location) if shot.location else None
    if location is not None:
        lines.append(f"Location: {location.name}, {location.description}")
    if project.style:
        lines.append(f"Style: {project.style}")
    if references:
        lines.append("Reference images, in order:")
        lines += [f"{number}. {_shows(project, reference)}" for number, reference in enumerate(references, 1)]
    return "\n".join(lines)


def _shows(project: Project, reference: Target) -> str:
    """What a reference image shows: its entry's name, and an extra image's label."""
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
        chosen = shot.images.get(asset_id) or [MAIN_IMAGE]
        # An ID the entry doesn't have (one meant for another kind of entry with the same ID) falls back to its main.
        picked = [image for image in chosen if image == MAIN_IMAGE or (entry and entry.extra_image(image))]
        return [
            Target.for_asset(kind, asset_id, None if image == MAIN_IMAGE else image)
            for image in dict.fromkeys(picked or [MAIN_IMAGE])
        ]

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
    """The reference images a step that pictures the shot sends its model: as many as the model takes."""
    return pick_references(reference_targets(ctx.project, shot), ctx.model(step).max_reference_images)


def left_out_references(ctx: "StepContext", step: Step, shot: Shot) -> list[LeftOut]:
    """The shot's reference images that a step that pictures it doesn't send, since its model takes fewer."""
    limit = ctx.model(step).max_reference_images
    if not limit:
        reason = "The model takes no reference images"
    else:
        reason = f"The model takes only {limit} reference image{'' if limit == 1 else 's'}"
    sent = sent_references(ctx, step, shot)
    return [
        LeftOut("reference_image", target, reason)
        for target in reference_targets(ctx.project, shot)
        if target not in sent
    ]


def reference_file_name(target: Target) -> str:
    # The main image's name is the one from before extra images, so existing shots' inputs don't change.
    image = "" if target.image is None else f":{target.image}"
    return f"reference:{target.asset_kind}:{target.asset_id}{image}"
