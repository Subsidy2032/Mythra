"""Helpers shared by the steps that picture a shot: its description and its reference images."""

from server.production.models import MAIN_IMAGE, AssetKind, Project, Shot
from server.production.target import Target

MUST_MATCH = "must look exactly as in its reference image: same shape, colours, label and logo"


def describe_shot(project: Project, shot: Shot) -> str:
    lines = [shot.visual]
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
    return "\n".join(lines)


def reference_targets(project: Project, shot: Shot) -> list[Target]:
    """Reference images of the bible assets shown in a shot, most important first, since models that take fewer
    drop the rest: must-match props (a product must look right), characters, the location, then other props. Each
    asset gives the images the shot chose for it, or its main image."""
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


def reference_file_name(target: Target) -> str:
    # The main image's name is the one from before extra images, so existing shots' inputs don't change.
    image = "" if target.image is None else f":{target.image}"
    return f"reference:{target.asset_kind}:{target.asset_id}{image}"
