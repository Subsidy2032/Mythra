"""Writes a scene as a list of shots, from the premise, the bible, earlier scenes and the user's direction."""

import json
from pathlib import Path

import pydantic

from server.constants.ai_platforms import ModelType
from server.production.models import Project, SceneState, Script
from server.production.steps.base_step import Plan, Step, StepError, StepOutput
from server.production.target import Target

_EXAMPLE = {
    "summary": "One or two sentences describing what happens in this scene.",
    "music": {"needed": True, "description": "Style and mood of the score, or empty if not needed"},
    "new_characters": [{"id": "lowercase_id", "name": "Name", "description": "Look and personality"}],
    "new_locations": [{"id": "lowercase_id", "name": "Name", "description": "What the place looks like"}],
    "shots": [
        {
            "visual": "What the camera sees",
            "camera": "Framing and movement, e.g. wide, slow push in",
            "location": "a location id",
            "characters": ["character ids visible in the shot"],
            "line": "One spoken line, or empty",
            "speaker": "a character id, or null for the narrator",
            "line_kind": "dialogue if spoken on screen, otherwise narration",
        }
    ],
}


class ScriptStep(Step):
    NAME = "script"
    MODEL_TYPE = ModelType.TEXT
    SCOPE = "scene"
    EXTENSION = ".json"

    def targets(self, ctx):
        return [Target.for_scene(ctx.scene.number)]

    def plan(self, ctx, target):
        project = ctx.project
        direction = ctx.scene.direction
        return Plan(
            prompt=_prompt(project, ctx.previous_summaries(), direction),
            # The bible and earlier scenes are context; only these make a script outdated.
            hash_basis={"premise": project.premise, "style": project.style, "direction": direction},
        )

    def produce(self, ctx, target, plan):
        reply = ctx.client(self).generate(plan.prompt)
        script = parse_script(reply)
        script = prepare_script(ctx.project, ctx.scene, script, keep_ids=False)
        return StepOutput(script.model_dump_json(indent=2).encode())

    def check_take(self, ctx, path: Path):
        try:
            Script.model_validate_json(path.read_text())
        except pydantic.ValidationError as error:
            return f"Script file is invalid: {error}"
        return None


def parse_script(reply: str) -> Script:
    """Parse a model's reply into a Script, tolerating a surrounding Markdown code fence."""
    text = reply.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        text = text.rsplit("```", 1)[0]
    try:
        return Script.model_validate_json(text)
    except pydantic.ValidationError as error:
        raise StepError(f"The model's script isn't valid: {error}") from error


def prepare_script(project: Project, scene: SceneState, script: Script, *, keep_ids: bool) -> Script:
    """Give shots IDs, check every reference, and add the script's new characters and locations to the bible.

    Generated scripts always get fresh shot IDs; edited scripts keep the IDs they have. IDs are never reused
    within a scene, so outputs of a removed shot can't be mistaken for a new one's.
    """
    script = script.model_copy(deep=True)
    used = {key.split("/", 1)[1] for key in scene.slots if "/" in key}
    for shot in script.shots:
        if not keep_ids:
            shot.id = None
        if shot.id is not None:
            used.add(shot.id)
    for shot in script.shots:
        if shot.id is None:
            while f"shot_{scene.next_shot_number:02d}" in used:
                scene.next_shot_number += 1
            shot.id = f"shot_{scene.next_shot_number:02d}"
            used.add(shot.id)
            scene.next_shot_number += 1

    ids = [shot.id for shot in script.shots]
    if len(ids) != len(set(ids)):
        raise StepError("Shot IDs must be unique")

    characters = {c.id for c in project.characters} | {c.id for c in script.new_characters}
    locations = {loc.id for loc in project.locations} | {loc.id for loc in script.new_locations}
    for shot in script.shots:
        unknown = [c for c in shot.characters if c not in characters]
        if shot.speaker is not None and shot.speaker not in characters:
            unknown.append(shot.speaker)
        if unknown:
            raise StepError(f"{shot.id} refers to unknown characters: {', '.join(unknown)}")
        if shot.location is not None and shot.location not in locations:
            raise StepError(f"{shot.id} refers to unknown location {shot.location!r}")
        if shot.line_kind == "dialogue" and (shot.speaker is None or not shot.line):
            raise StepError(f"{shot.id} is dialogue, so it needs a line and a speaker")

    for character in script.new_characters:
        if project.character(character.id) is None:
            project.characters.append(character)
    for location in script.new_locations:
        if project.location(location.id) is None:
            project.locations.append(location)
    return script


def _prompt(project: Project, summaries: list[tuple[int, str]], direction: str | None) -> str:
    characters = "\n".join(f"- {c.id}: {c.name}, {c.description}" for c in project.characters) or "None yet."
    locations = "\n".join(f"- {loc.id}: {loc.name}, {loc.description}" for loc in project.locations) or "None yet."
    story = "\n".join(f"Scene {number}: {summary}" for number, summary in summaries) or "This is the first scene."
    return f"""You are writing the next scene of a movie.

Premise: {project.premise}
Visual style: {project.style or "Not specified."}

Characters:
{characters}

Locations:
{locations}

Story so far:
{story}

Direction for this scene: {direction or "Continue the story naturally."}

Break the scene into short shots of a few seconds each, with at most one spoken line per shot.
Refer to characters and locations by their ids. Add any character or location not listed above
to new_characters or new_locations with a new lowercase id. Set music.needed to true only if the
scene benefits from a score.

Reply with only a JSON object in this format:
{json.dumps(_EXAMPLE, indent=2)}"""
