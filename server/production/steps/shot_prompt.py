"""Helpers shared by the steps that picture a shot: its description and its reference images."""

from server.production.models import Project, Shot
from server.production.target import Target


def describe_shot(project: Project, shot: Shot) -> str:
    lines = [shot.visual]
    if shot.camera:
        lines.append(f"Camera: {shot.camera}")
    for character_id in shot.characters:
        character = project.character(character_id)
        if character is not None:
            lines.append(f"{character.name}: {character.description}")
    location = project.location(shot.location) if shot.location else None
    if location is not None:
        lines.append(f"Location: {location.name}, {location.description}")
    if project.style:
        lines.append(f"Style: {project.style}")
    return "\n".join(lines)


def reference_targets(shot: Shot) -> list[Target]:
    """Bible assets shown in a shot: its characters, then its location."""
    targets = [Target.for_asset("character", character_id) for character_id in shot.characters]
    if shot.location:
        targets.append(Target.for_asset("location", shot.location))
    return targets


def reference_file_name(target: Target) -> str:
    return f"reference:{target.asset_kind}:{target.asset_id}"
