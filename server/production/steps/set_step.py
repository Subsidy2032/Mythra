"""Makes a location's set: a simple 3D model of the place (server/production/staging.py), written as JSON by the text
model from the location's description and reference images, which it reads. It's made once per location, by its own
jobs like the reference images, and every scene staged there uses it.

A set can be turned off for a place that isn't worth one (SetSettings.needed); the shots there are drawn as without
staging. It's changed by hand (Pipeline.edit_set), or by describing the change to the text model.
"""

import json

import pydantic

from server.clients.payloads import TextInput
from server.clients.usage import Size
from server.constants.ai_platforms import ModelType
from server.production.models import MAIN_IMAGE, Take
from server.production.staging import Set
from server.production.steps.base_step import (
    ChangesContent,
    LeftOut,
    Plan,
    Step,
    StepError,
    StepOutput,
    invalid_reply,
    json_reply,
)
from server.production.steps.staged import SET, SetSettings, location_images, staged_location
from server.production.target import Target

# The start of every set prompt, by which the mock text model knows one.
SET_PROMPT_OPENING = "You're building a simple 3D model of a place for a film, its set"

COORDINATES = """Coordinates are in metres. Seen from the entrance (or, without one, from where the main reference \
image is taken), x runs to the right and y away, to the back wall; z is up from the floor. The room's inside runs from \
0 to its width along x, 0 to its depth along y and 0 to its height. Turns and facings are degrees clockwise seen from \
above, and 0 faces the back wall. A shape's size is (along x, along y, height) before it's turned, and its center is \
its middle: a table top 0.75 m high and 0.04 m thick has its center at z 0.73."""

_EXAMPLE = {
    "room": {"width": 5.4, "depth": 9.6, "height": 2.9},
    "surfaces": {"walls": "#70543e", "ceiling": "#3b2f27", "floor": "#4c443f"},
    "shapes": [
        {"name": "long wooden bar counter", "kind": "box", "size": [0.6, 7.0, 1.05], "center": [1.6, 4.0, 0.525],
         "turn": 0, "colour": "#5f3a1e"},
        {"name": "red vinyl bar stool", "kind": "cylinder", "size": [0.38, 0.38, 0.78], "center": [2.3, 1.2, 0.39],
         "turn": 0, "colour": "#8e1f22"},
        {"name": "old jukebox, lit", "kind": "box", "size": [0.9, 0.6, 1.5], "center": [4.8, 9.2, 0.75], "turn": 0,
         "colour": "#e0a030", "glow": True},
    ],
    "signs": [
        {"name": "beer neon", "wall": "right", "at": [5.4, 7.3, 2.1], "size": [0.9, 0.6], "image": MAIN_IMAGE,
         "crop": [0.62, 0.08, 0.14, 0.12], "glow": True},
    ],
    "cameras": [{"image": MAIN_IMAGE, "position": [3.0, 0.3, 1.6], "look_at": [2.8, 8.0, 1.0], "vertical_fov": 40}],
    "look": "a cramped, worn dive bar at night: cracked red vinyl booths, scarred dark wood, walls crowded with old "
            "stickers, warm amber light from bare bulbs, deep shadows",
}


class SetStep(ChangesContent, Step):
    NAME = SET
    LABEL = "Set"
    MODEL_TYPE = ModelType.TEXT
    SCOPE = "asset"
    EXTENSION = ".json"
    UPLOADABLE = False
    REQUIRES = ("script", "reference_image")
    SETTINGS = SetSettings
    MEDIA = "layout"

    def targets(self, ctx):
        """The set of the location the scene is staged at, which its staging waits for. A scene run doesn't make it
        (it's the project's, made by its own job), but lists it, as it does reference images."""
        location = staged_location(ctx)
        return [] if location is None else [Target.for_asset("location", location)]

    def dependencies(self, ctx, target):
        _, location = target.asset_ref
        return [("reference_image", image) for _, image in self._sent(ctx, location)]

    def _sent(self, ctx, location: str) -> list[tuple[str, Target]]:
        """The location's reference images the text model reads, as many as it takes."""
        return location_images(ctx, location)[: ctx.model(self).max_reference_images]

    def size(self, ctx, target):
        plan = ctx.plan(self, target)
        if plan.skip_reason is not None:
            return None
        return Size(chars=len(plan.prompt), images=len(plan.files))

    def plan(self, ctx, target):
        kind, location_id = target.asset_ref
        location = ctx.project.location(location_id) if kind == "location" else None
        if location is None:
            raise StepError(f"No location {location_id!r} in the bible")
        if not SetSettings.model_validate(ctx.slot(self.NAME, target).settings).needed:
            return Plan(skip_reason=f"{location.name} needs no set: its shots are drawn as without staging")
        sent = self._sent(ctx, location_id)
        files = {f"image:{image}": ctx.selected_media("reference_image", each) for image, each in sent}
        left_out = [LeftOut("reference_image", each, "The text model reads no more images")
                    for _, each in location_images(ctx, location_id)[len(sent):]]
        labels = {MAIN_IMAGE: "the main reference image"} | {
            image.id: f"{image.label}" + (f": {image.description}" if image.description else "")
            for image in location.extra_images
        }
        images = [f"Image {number} (ID {image!r}) is {labels[image]}."
                  for number, (image, _) in enumerate(sent, start=1)]
        return Plan(prompt=set_prompt(location.name, location.description, ctx.project.style, images),
                    files=files, left_out=left_out)

    def produce(self, ctx, target, plan):
        images = tuple(ctx.read_media(file.take) for file in plan.files.values())
        reply = ctx.client(self, plan).generate(TextInput(plan.prompt, reasoning=True, images=images))
        return StepOutput(content=parse_set(reply).model_dump(mode="json"))

    def run_changes(self, ctx, target, take, up_to_date):
        """That a set the person changed is made anew without what they changed, as its images and its description have
        it: whether those have changed since, so it's out of date, or it's another take they ask for."""
        if take.source == "generated":
            return None
        kept = "" if up_to_date else ' To keep it in use, which costs nothing, press "Keep as it is" in its takes.'
        return f"Making it again loses what you changed in it; take {take.number} keeps that.{kept}"

    @property
    def changeable(self) -> bool:
        return True

    def change_prompt(self, ctx, target, content, change):
        location = ctx.project.location(target.asset_ref[1])
        name = location.name if location is not None else target.asset_ref[1]
        return content_change_prompt(f"the set of {name}, a simple 3D model of the place", content, change)

    def changed_content(self, ctx, target, reply):
        return parse_set(reply).model_dump(mode="json")

    def check_take(self, ctx, take: Take):
        try:
            Set.model_validate(take.content)
        except pydantic.ValidationError as error:
            return f"The set isn't valid: {error}"
        return None


def set_prompt(name: str, description: str, style: str, images: list[str]) -> str:
    style_line = f"\nThe film's style: {style}" if style else ""
    shown = "\n".join(images) if images else "There are no reference images: build it from the description."
    return f"""{SET_PROMPT_OPENING}, from its description and reference images, so its shots can be drawn from it. \
Pictures of the model, in plain colours, are turned into photographs of the place by an image model, and people are \
drawn into it where they're placed. So what matters is that the furniture and landmarks are where the reference \
images have them, at their real sizes, in colours like their real ones.

The place: {name}. {description}{style_line}
{shown}

{COORDINATES}

Write:
- room: its inside width, depth and height.
- surfaces: the colours of its walls, ceiling and floor, as #rrggbb.
- shapes: every piece of furniture and fitting someone could stand behind, sit on or lean on, and the landmarks that \
show which way a camera looks (doors, windows, counters, shelves, screens, lamps): boxes, and upright cylinders (their \
size's first two values are the diameter). Name each for what it is, such as "red vinyl booth bench, back", in a muted \
colour like its real one; in grey, a jukebox, a door and a shelf are all boxes. Build furniture from several shapes: a \
booth is two seats, their backs and a table; a table is a top and legs. Mark what's lit from inside (a lamp, a screen, \
a jukebox) with glow.
- signs: the pictures, posters and signs on the walls the reference images show, to be cut out of them: the image's \
ID, where it is on that image (crop: left, top, width and height as fractions of the image's width and height, from \
its top left), the wall it hangs on (left, right, back or front, seen from the entrance), its middle (at, on that \
wall) and its width and height in metres. Mark a lit sign with glow.
- cameras: for each reference image (by ID), where its camera stood, the point it looked at, and its vertical field of \
view in degrees.
- look: what the place looks like in one sentence, for the image model: its materials, wear, colours and light.

Reply with JSON only, like this:
{json.dumps(_EXAMPLE, indent=2)}"""


def content_change_prompt(what: str, content: dict, change: str) -> str:
    """The prompt that changes a set or a staging as described: it as it is, with how its coordinates work."""
    return f"""Here is {what}, as JSON. {COORDINATES}

{json.dumps(content, indent=1)}

Change it as follows, and keep everything else exactly as it is: {change}

Reply with the whole of it, changed, as JSON only, in the same form."""


def parse_set(reply: str) -> Set:
    """A model's reply as a Set, tolerating a surrounding Markdown code fence."""
    try:
        return Set.model_validate(json_reply(reply, "set"))
    except pydantic.ValidationError as error:
        raise invalid_reply("set", error, {"shapes": "shape", "signs": "sign", "cameras": "camera"}) from error
