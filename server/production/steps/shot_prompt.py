"""Helpers shared by the steps that picture a shot: its description and its reference images."""

from server.production.models import Project, Shot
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
    """Bible assets shown in a shot, most important first, since models that take fewer drop the rest:
    must-match props (a product must look right), characters, the location, then other props."""
    def props(must_match: bool) -> list[Target]:
        return [
            Target.for_asset("prop", prop_id)
            for prop_id in shot.props
            if (prop := project.prop(prop_id)) is not None and prop.must_match == must_match
        ]

    targets = props(True) + [Target.for_asset("character", character_id) for character_id in shot.characters]
    if shot.location:
        targets.append(Target.for_asset("location", shot.location))
    return targets + props(False)


def reference_file_name(target: Target) -> str:
    return f"reference:{target.asset_kind}:{target.asset_id}"
