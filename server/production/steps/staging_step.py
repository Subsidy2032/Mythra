"""Stages a scene at one of its places, in the place's set (server/production/staging.py): the text model reads the
script and the set and writes, as JSON, where each person stands or sits as the scene starts, the extras and placed
props, and each staged shot's camera, with who moves in it, what each person is doing, and what a finishing pass adds.

The user checks it from pictures of each shot's view (Pipeline.shot_view) before anything is drawn, and changes it by
hand (Pipeline.edit_staging) or by describing the change.

A scene is staged at each of its places on its own, each by a call of its own with the place's set and the shots there,
so what's tried or goes wrong at one leaves the others as they are. Which places it's staged at is decided in staged.py;
the person can turn one on or off for the scene (StagingSettings).

It stays when the script or the set changes, as far as it still fits them, and a run asks the text model only for what
doesn't, and takes out what the script did (restaging.py).
"""

import json
from collections.abc import Collection, Sequence

import pydantic

from server.clients.payloads import TextInput
from server.constants.ai_platforms import ModelType
from server.production.models import Shot, Take
from server.production.staging import Staging, check_staging
from server.production.steps.base_step import (
    ChangesContent,
    Fit,
    InputFile,
    Plan,
    Step,
    StepError,
    StepOutput,
    invalid_reply,
    json_reply,
)
from server.production.steps.restaging import (
    Restaging,
    changes_in_words,
    kept_pieces,
    part_prompt,
    passed_over,
    prop_of,
    props_gone,
    restaged,
    restaging,
    sets_made_for,
    told,
)
from server.production.steps.set_step import COORDINATES, content_change_prompt
from server.production.steps.staged import (
    SET,
    STAGING,
    StagingSettings,
    places,
    read_set,
    read_staging,
    set_take,
    set_target,
    shots_at,
    why_unstaged,
)
from server.production.target import Action, Target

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
    SCOPE = "place"
    SETTINGS = StagingSettings
    EXTENSION = ".json"
    UPLOADABLE = False
    REQUIRES = ("script", SET)
    MEDIA = "layout"
    LOOKS_BACK = True

    def targets(self, ctx):
        """One for each of the scene's places, also those it isn't staged at, which are skipped saying why."""
        return [Target.for_place(ctx.current_scene.number, location) for location in places(ctx)]

    def shown_settings(self, ctx, target):
        # Whether it's staged there, which the person may not have said.
        return {"needed": why_unstaged(ctx, target.location_id) is None}

    def dependencies(self, ctx, target):
        if why_unstaged(ctx, target.location_id) is not None:
            return []
        return [("script", Target.for_scene(target.scene_number)), (SET, set_target(target.location_id))]

    def plan(self, ctx, target):
        location_id = target.location_id
        unstaged = why_unstaged(ctx, location_id)
        if unstaged is not None:
            return Plan(skip_reason=unstaged)
        location = ctx.project.location(location_id)
        assert location is not None
        take = set_take(ctx, location_id)
        set_json = read_set(take).model_dump(mode="json", exclude={"signs": {"__all__": {"crop", "image"}}})
        staged = shots_at(ctx, ctx.shots(), location_id)

        def prompt(shots: Sequence[Shot], again: str = "", besides: Collection[str] = ()) -> str:
            """The prompt that asks for these shots; again: what it says of the staging there is, when it asks for part
            of one. It has the bible's entries of every staged shot, and besides."""
            people = {each for shot in staged for each in shot.characters}.union(besides)
            characters = [f"- {entry.id}: {entry.name}, {entry.description}"
                          for entry in ctx.project.characters if entry.id in people]
            wanted = {each for shot in staged for each in shot.props}.union(besides)
            props = [f"- {entry.id}: {entry.name}, {entry.description}"
                     for entry in ctx.project.props if entry.id in wanted]
            return staging_prompt(location.id, location.name, ctx.script().summary, characters, props, set_json,
                                  [told(shot) for shot in shots], again)

        files = {"set": _set_file(ctx, location_id, take)}
        whole, part = prompt(staged), self._part(ctx, target)
        if part is None:
            return Plan(prompt=whole, files=files)
        in_use, again = part
        if not again.asks:
            # Something is only taken out of it. The hash is that of a whole one too, but for a seed, which fit minds.
            return Plan(files=files, hash_basis=whole, seeded=False)
        asked = prompt([shot for shot in staged if shot.assigned_id in again.shots],
                       part_prompt(passed_over(ctx, read_staging(in_use)), again),
                       (*again.people, *(prop_of(each) for each in again.props)))
        # A take of a part counts as made from everything there is now, as one of the whole does.
        return Plan(prompt=asked, files=files, hash_basis=whole)

    def produce(self, ctx, target, plan):
        part = self._part(ctx, target)
        reply = None
        if part is None or part[1].asks:
            reply = parse_staging(ctx.client(self, plan).generate(TextInput(plan.prompt, reasoning=True)))
        staging = reply if part is None else restaged(ctx, read_staging(part[0]), reply, part[1])
        assert staging is not None
        problems = self._problems_of_reply(ctx, target, staging)
        if problems:
            raise StepError(f"The model's staging doesn't fit the scene: {'; '.join(problems)}")
        content = staging.model_dump(mode="json")
        if part is None:
            return StepOutput(content=content)
        # What the person did to the rest of it is still theirs, so it goes on counting as one they had a hand in.
        in_use, _ = part
        return StepOutput(content=content, source="generated" if in_use.source == "generated" else "changed",
                          changed_from=in_use.number)

    def _part(self, ctx, target) -> tuple[Take, Restaging] | None:
        """The staging in use and what of it a run stages again, when that's part of it; None when a run stages all of
        it, as another take of one that's up to date does."""
        take = ctx.selected_take(self.NAME, target)
        if take is None or self.check_take(ctx, take) is not None:
            return None
        again = self._restaging(ctx, take)
        return (take, again) if again.part else None

    def _restaging(self, ctx, take: Take) -> Restaging:
        return restaging(ctx, self, take, self.problems(ctx, read_staging(take)))

    def problems(self, ctx, staging: Staging) -> list[str]:
        """What's wrong with a staging for the scene as it is now, at the staging's place (see check_staging). What it
        has of a shot that was staged once and isn't any more is no problem, nor is someone no staged shot shows,
        wherever they are and whether or not they're in the project any more; but nobody who never was in it can be
        placed."""
        try:
            set_ = read_set(set_take(ctx, staging.location))
        except StepError:
            set_ = None
        takes = ctx.slot(self.NAME, Target.for_place(ctx.current_scene.number, staging.location)).takes
        once = {shot for take in takes for shot in (take.content or {}).get("shots", {})}
        gone = once - {shot.assigned_id for shot in shots_at(ctx, ctx.script().shots, staging.location)}
        shots = {shot: each for shot, each in staging.shots.items() if shot not in gone}
        staging = staging.model_copy(update={"shots": shots})
        placed_once = {person["character"] for take in takes for person in (take.content or {}).get("cast", [])}
        people = [*staging.cast, *(person for each in shots.values() for person in each.moved)]
        unknown = [f"The character {each!r} isn't in the bible"
                   for each in dict.fromkeys(person.character for person in people)
                   if ctx.project.character(each) is None and each not in placed_once]
        return unknown + check_staging(passed_over(ctx, staging, shots), ctx.project, ctx.script(), set_)

    def _problems_of_reply(self, ctx, target, staging: Staging) -> list[str]:
        """What's wrong with a staging the model wrote for the target: what problems() finds, and that it's of another
        place than it was asked for."""
        elsewhere = staging.location != target.location_id
        told = [f"It's to be staged at {ctx.location_name(target.location_id)}"] if elsewhere else []
        return told + self.problems(ctx, staging)

    @property
    def changeable(self) -> bool:
        return True

    def change_prompt(self, ctx, target, content, change):
        what = (f"the staging of {ctx.scene_name(target.scene_number)}: where its people are in its location's set and "
                "where each shot's camera is (shots by ID)")
        return content_change_prompt(what, content, change)

    def changed_content(self, ctx, target, reply):
        staging = parse_staging(reply)
        problems = self._problems_of_reply(ctx, target, staging)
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
        # A prop that the script took out, also from a shot that isn't staged itself, being cropped out of another's
        # keyframe, or that a change by hand left in the staging, which counts as made from the script there is.
        if not props_gone(ctx, take) and not self.problems(ctx, read_staging(take)):
            return None
        again = self._restaging(ctx, take)
        return again.reason if again.whole or again.part else None

    def fit(self, ctx, target, take, plan):
        again = self._restaging(ctx, take)
        return Fit(reason=again.reason) if again.whole or again.part else Fit(kept=True)

    def run_changes(self, ctx, target, take, up_to_date):
        # Another take of one the model made is only that, and says so by itself.
        if self.check_take(ctx, take) is not None or (up_to_date and take.source == "generated"):
            return None
        return changes_in_words(ctx, take, self._restaging(ctx, take))

    def remade(self, ctx, target, take):
        return frozenset() if self.check_take(ctx, take) is not None else self._restaging(ctx, take).pieces

    def kept(self, ctx, take, content):
        if self.check_take(ctx, take) is not None:
            return {}
        return kept_pieces(ctx, take, self._restaging(ctx, take), Staging.model_validate(content))

    def made_before(self, ctx, take: Take):
        """The set as it is now, for a staging that was made for an earlier one and still fits, all of it or what a run
        or a change left of it: whoever checks it sees its shots in the new one."""
        place = set_target(read_staging(take).location)
        now = ctx.selected_take(SET, place)
        return [Action(SET, place)] if now and sets_made_for(ctx, take) - {now.content_hash} else []


def _set_file(ctx, location: str, take: Take) -> InputFile:
    return InputFile(SET, set_target(location), take)


def staging_prompt(location_id: str, location: str, summary: str, characters: list[str], props: list[str],
                   set_json: dict, shots: list[dict], again: str = "") -> str:
    """What the text model is asked to stage these shots; again: what it's told of the staging there is, when it's asked
    for part of one (part_prompt)."""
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

{again}{SHOTS_HEADING}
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
