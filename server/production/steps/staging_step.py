"""Stages a scene in its location's set (server/production/staging.py): the text model reads the script and the set
and writes, as JSON, where each person stands or sits as the scene starts, the extras and placed props, and each staged
shot's camera, with who moves in it, what each person is doing, and what a finishing pass adds.

The user checks it from pictures of each shot's view (Pipeline.shot_view) before anything is drawn, and changes it by
hand (Pipeline.edit_staging) or by describing the change.
"""

import json

import pydantic

from server.clients.payloads import TextInput
from server.constants.ai_platforms import ModelType
from server.production.models import Take
from server.production.staging import Staging, check_staging
from server.production.steps.base_step import (
    ChangesContent,
    InputFile,
    Plan,
    Step,
    StepError,
    StepOutput,
    invalid_reply,
    json_reply,
)
from server.production.steps.set_step import COORDINATES, content_change_prompt
from server.production.steps.staged import (
    SET,
    STAGING,
    read_set,
    set_take,
    set_target,
    staged_location,
    staged_shots,
)
from server.production.target import Target

# The start of every staging prompt, by which the mock text model knows one; and the headings of the JSON it reads.
STAGING_PROMPT_OPENING = "You're staging a scene of a film in a simple 3D model of its location, its set"
SET_HEADING = "The set, as JSON:"
SHOTS_HEADING = "The shots to stage, as JSON:"

_EXAMPLE = {
    "location": "lucky-dog",
    "cast": [
        {"character": "dorothy", "position": [4.17, 7.02], "facing": 5, "pose": "sitting", "seat_height": 0.46},
        {"character": "sal", "position": [0.83, 5.05], "facing": 90, "pose": "standing"},
    ],
    "extras": [{"name": "patron 1", "position": [2.34, 1.15], "facing": 270, "pose": "sitting", "seat_height": 0.78}],
    "props": [{"prop": "backpack", "size": [0.3, 0.2, 0.45], "center": [3.8, 7.0, 0.68], "turn": 0,
               "colour": "#5a6b3c"}],
    "shots": {
        "shot_03": {
            "camera": {"position": [3.05, 0.2, 1.55], "look_at": [3.0, 7.5, 1.0], "vertical_fov": 40},
            "moved": [{"character": "dorothy", "position": [3.04, 1.72], "facing": 8, "pose": "standing"}],
            "doing": {"dorothy": "She stops just inside the door and looks across the bar towards the right of the "
                                 "picture."},
            "extras": "Ordinary regulars in summer clothes, drinking and talking.",
            "add": "",
        },
    },
}


class StagingStep(ChangesContent, Step):
    NAME = STAGING
    LABEL = "Staging"
    MODEL_TYPE = ModelType.TEXT
    SCOPE = "scene"
    EXTENSION = ".json"
    UPLOADABLE = False
    REQUIRES = ("script", SET)
    MEDIA = "layout"

    def targets(self, ctx):
        return [Target.for_scene(ctx.current_scene.number)] if staged_location(ctx) is not None else []

    def dependencies(self, ctx, target):
        location = staged_location(ctx)
        dependencies = [("script", Target.for_scene(target.scene_number))]
        return dependencies + ([(SET, set_target(location))] if location is not None else [])

    def plan(self, ctx, target):
        location_id = staged_location(ctx)
        if location_id is None:
            return Plan(skip_reason="No shot is at a place with a set")
        location = ctx.project.location(location_id)
        assert location is not None
        take = set_take(ctx, location_id)
        set_ = read_set(take)
        shots = [
            {"id": shot.assigned_id, "visual": shot.visual, "first_frame": shot.first_frame, "camera": shot.camera,
             "characters": shot.characters, "props": shot.props}
            for shot in staged_shots(ctx)
        ]
        people = {each for shot in staged_shots(ctx) for each in shot.characters}
        characters = [f"- {entry.id}: {entry.name}, {entry.description}"
                      for entry in ctx.project.characters if entry.id in people]
        wanted = {each for shot in staged_shots(ctx) for each in shot.props}
        props = [f"- {entry.id}: {entry.name}, {entry.description}"
                 for entry in ctx.project.props if entry.id in wanted]
        set_json = set_.model_dump(mode="json", exclude={"signs": {"__all__": {"crop", "image"}}})
        prompt = staging_prompt(location.id, location.name, ctx.script().summary, characters, props, set_json, shots)
        return Plan(prompt=prompt, files={"set": _set_file(ctx, location_id, take)})

    def produce(self, ctx, target, plan):
        reply = ctx.client(self, plan).generate(TextInput(plan.prompt, reasoning=True))
        staging = parse_staging(reply)
        problems = self.problems(ctx, staging)
        if problems:
            raise StepError(f"The model's staging doesn't fit the scene: {'; '.join(problems)}")
        return StepOutput(content=staging.model_dump(mode="json"))

    def problems(self, ctx, staging: Staging) -> list[str]:
        """What's wrong with a staging for the scene as it is now (see check_staging), and that it's at the location
        the scene is staged at."""
        location = staged_location(ctx)
        problems = []
        if location is not None and staging.location != location:
            entry = ctx.project.location(location)
            problems.append(f"The scene is staged at {entry.name if entry else location}")
        try:
            set_ = read_set(set_take(ctx, staging.location))
        except StepError:
            set_ = None
        return problems + check_staging(staging, ctx.project, ctx.script(), set_)

    @property
    def changeable(self) -> bool:
        return True

    def change_prompt(self, ctx, target, content, change):
        what = (f"the staging of {ctx.scene_name(target.scene_number)}: where its people are in its location's set and "
                "where each shot's camera is (shots by ID)")
        return content_change_prompt(what, content, change)

    def changed_content(self, ctx, target, reply):
        staging = parse_staging(reply)
        problems = self.problems(ctx, staging)
        if problems:
            raise StepError(f"The changed staging doesn't fit the scene: {'; '.join(problems)}")
        return staging.model_dump(mode="json")

    def check_take(self, ctx, take: Take):
        try:
            Staging.model_validate(take.content)
        except pydantic.ValidationError as error:
            return f"The staging isn't valid: {error}"
        return None

    def outdated(self, ctx, take: Take):
        # A character deleted from the bible, or a shot's characters changed by hand: what it places no longer fits.
        problems = self.problems(ctx, Staging.model_validate(take.content))
        return "; ".join(problems) if problems else None


def _set_file(ctx, location: str, take: Take) -> InputFile:
    return InputFile(SET, set_target(location), take)


def staging_prompt(location_id: str, location: str, summary: str, characters: list[str], props: list[str],
                   set_json: dict, shots: list[dict]) -> str:
    cast = "\n".join(characters) or "- (no one)"
    placed = "\n".join(props) or "- (none)"
    return f"""{STAGING_PROMPT_OPENING}: where each person is when the scene starts, and where each shot's camera is. \
A plain figure of each person is drawn in the set from each shot's camera, and an image model draws the person in its \
place, so the staging decides where everyone is in every picture. Keep each shot's framing as the script describes it: \
who it's on, from where, and how close.

The scene: {summary}
It's at {location} (ID {location_id!r}).

The characters (by ID):
{cast}

The props (by ID):
{placed}

{COORDINATES}

{SET_HEADING}
{json.dumps(set_json)}

{SHOTS_HEADING}
{json.dumps(shots, indent=1)}

Write:
- location: {location_id!r}.
- cast: every character the shots show, by ID: their position on the floor (x, y), which way they face, their pose \
(standing or sitting), and for someone sitting, seat_height: the height of the top of their seat in the set. Someone \
sitting is placed at the middle of their seat, facing away from its back. Keep people apart: a person takes about \
0.5 m.
- extras: people the place would have that the script doesn't name (patrons, passers-by), if any: a name ("patron \
1"), position, facing, pose and seat_height.
- props: the shots' props that stand somewhere, as boxes: the prop's ID, size, center, turn and colour.
- shots: for each shot, by its ID:
  - camera: position (about 1.5 m high standing, 1.1 m at a seated person's eye), look_at (the point it looks at, such \
as the face of who it's on) and vertical_fov in degrees (about 50 for a wide shot, 35 medium, 20 close);
  - moved: anyone who is somewhere else in this shot than at the start, placed as in cast;
  - doing: what each character in it is doing, by ID, in a sentence for the image model, saying where they look as \
"towards the left of the picture", never at the camera; don't say which side of anything they're on, since their \
figure's place says that;
  - extras: what the extras are like and doing, or empty without any;
  - add: what the picture has besides the people and the set, such as bottles on the table, or empty for nothing.

Reply with JSON only, like this:
{json.dumps(_EXAMPLE, indent=2)}"""


def parse_staging(reply: str) -> Staging:
    """A model's reply as a Staging, tolerating a surrounding Markdown code fence."""
    try:
        return Staging.model_validate(json_reply(reply, "staging"))
    except pydantic.ValidationError as error:
        raise invalid_reply("staging", error, {"extras": "extra", "props": "prop"}) from error
