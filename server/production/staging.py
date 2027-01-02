"""Staging in 3D: a location's set, a simple 3D model of the place made once, and a scene's staging, where its people
and props stand in that set and where each shot's camera is. A staged shot's keyframe is drawn from them in layers
(server/production/layers.py): the empty place from the shot's camera first (its plate), then one person at a time in
their spot. See docs/workflows.md and Staging in docs/api.md.

Both are data, not code: a text model writes them as JSON (the set and staging steps), and the user changes them by
hand or by describing the change. They're read and checked here.

Coordinates are in metres. Seen from the entrance, x runs to the right and y from the entrance to the back wall; z is
up, from the floor. Turns and facings are degrees clockwise seen from above, and 0 faces the back wall (+y). A shape's
size is (along x, along y, height) before it's turned.
"""

import math
from collections import Counter
from collections.abc import Sequence
from typing import Annotated, Literal

from pydantic import Field, model_validator

from server.production.models import MAIN_IMAGE, Color, Id, Project, Record, Script

Metres = Annotated[float, Field(ge=-1000, le=1000)]
# How long a side of something in a set, or of its room, can be.
MAX_LENGTH = 1000
Length = Annotated[float, Field(gt=0, le=MAX_LENGTH)]
Degrees = Annotated[float, Field(ge=-360, le=720)]
Point = tuple[Metres, Metres, Metres]
Spot = tuple[Metres, Metres]
Fraction = Annotated[float, Field(ge=0, le=1)]
Wall = Literal["left", "right", "back", "front"]
Pose = Literal["standing", "sitting"]

# A seat lower than this, or higher, isn't one a person sits on: a sitting person needs one.
MIN_SEAT_HEIGHT = 0.2
MAX_SEAT_HEIGHT = 1.2
# Something narrower than this isn't sat on: a booth's back and a table's legs are as high as seats too.
MIN_SEAT_ACROSS = 0.25
# How high someone sits where the set has no seat: an ordinary chair's height.
CHAIR_HEIGHT = 0.45
# How far outside the room a person's spot or a shot's camera can be, for one standing against a wall.
ROOM_MARGIN = 0.1
# How wide a camera can see: its vertical field of view, in degrees.
MIN_FOV = 5.0
MAX_FOV = 120.0
# How many extras a staging can place, and of the rest, how many people or props one changed by hand can (StagingIn in
# server/api/schemas.py).
MAX_PLACED = 60
# How long what a shot says of its extras, or of what's added at the end, can be.
MAX_TEXT = 1000
# How many shapes a set can hold, and how long the name of one can be.
MAX_SHAPES = 400
MAX_SHAPE_NAME = 120
# How long the words for what a place looks like can be.
MAX_LOOK = 1000
# What a shape is as it's put in a set by hand, until it's changed: its size in metres, and its colour.
NEW_SHAPE_SIZE = (0.5, 0.5, 0.75)
NEW_SHAPE_COLOUR = "#9a8f80"
# The look picture of a plate must be taken from a camera at least this far round from the shot's: one from a
# similar angle pulls the plate's furniture towards where it has it (by 40 pixels in a test), while one at least this
# far away gave its look alone.
MIN_LOOK_DEGREES = 45.0


class Room(Record):
    """The inside of the place: its width (along x), depth (along y) and height."""

    width: Length
    depth: Length
    height: Length


class Surfaces(Record):
    """The colours of the room's walls, ceiling and floor."""

    walls: Color = "#8a8178"
    ceiling: Color = "#5c5854"
    floor: Color = "#5a524b"


class Shape(Record):
    """A piece of the place: a box, or an upright cylinder (its size's first value is its diameter), by its centre.
    Its name says what it is, such as "jukebox", which the plate's prompt tells the image model."""

    name: str = Field(min_length=1, max_length=MAX_SHAPE_NAME)
    kind: Literal["box", "cylinder"] = "box"
    size: tuple[Length, Length, Length]
    center: Point
    turn: Degrees = 0
    # Muted, real colours: in grey, a jukebox, a door and a shelf are all boxes, and say nothing of where the camera
    # looks.
    colour: Color
    # Lit from inside, such as a lamp, a screen or a jukebox: drawn in its colour, without shading.
    glow: bool = False


class Sign(Record):
    """A picture on a wall, cut out of one of the location's reference images (by image ID, MAIN_IMAGE for its main
    one): its middle (at, on the wall), its width and height, and where it is on that image (left, top, width and
    height as fractions of the image's width and height, from its top left)."""

    name: str = Field(min_length=1, max_length=120)
    wall: Wall
    at: Point
    size: tuple[Length, Length]
    image: Id = MAIN_IMAGE
    crop: tuple[Fraction, Fraction, Fraction, Fraction]
    glow: bool = False

    @model_validator(mode="after")
    def _inside_image(self) -> "Sign":
        left, top, width, height = self.crop
        if width <= 0 or height <= 0 or left + width > 1 + 1e-6 or top + height > 1 + 1e-6:
            raise ValueError(f"The sign {self.name!r} is cut from outside its image")
        return self


class Camera(Record):
    """A camera: where it is, the point it looks at, and its vertical field of view in degrees."""

    position: Point
    look_at: Point
    vertical_fov: Annotated[float, Field(ge=MIN_FOV, le=MAX_FOV)] = 40

    @model_validator(mode="after")
    def _looks_somewhere(self) -> "Camera":
        if math.dist(self.position, self.look_at) < 0.05:
            raise ValueError("A camera has to look at a point away from it")
        return self

    @property
    def heading(self) -> float:
        """Which way it looks seen from above, in degrees clockwise from the back wall."""
        dx, dy = self.look_at[0] - self.position[0], self.look_at[1] - self.position[1]
        return math.degrees(math.atan2(dx, dy)) % 360


class ImageCamera(Camera):
    """Where the camera of one of the location's reference images stood (by image ID), as the set's model thinks."""

    image: Id = MAIN_IMAGE


class Set(Record):
    """A location as a simple 3D model, made once and used by every scene there."""

    room: Room
    surfaces: Surfaces = Surfaces()
    shapes: list[Shape] = Field(default=[], max_length=MAX_SHAPES)
    signs: list[Sign] = Field(default=[], max_length=40)
    cameras: list[ImageCamera] = []
    # What the place looks like, in words, for the plate's prompt: such as "a cramped, worn dive bar at night: cracked
    # red vinyl booths, scarred dark wood, warm amber light from bare bulbs".
    look: str = Field(default="", max_length=MAX_LOOK)

    @model_validator(mode="after")
    def _names(self) -> "Set":
        names = [sign.name for sign in self.signs]
        twice = next((name for place, name in enumerate(names) if name in names[:place]), None)
        if twice is not None:
            raise ValueError(f"Two signs are named {twice!r}")
        return self

    def camera_of(self, image: str) -> ImageCamera | None:
        """Where the camera of one of the location's reference images stood, if the set says."""
        return next((camera for camera in self.cameras if camera.image == image), None)


class Placement(Record):
    """Where someone is in the set and how: their spot on the floor, which way they face, and whether they stand or
    sit (on a seat of seat_height)."""

    position: Spot
    facing: Degrees = 0
    pose: Pose = "standing"
    seat_height: Annotated[float, Field(ge=0, le=MAX_SEAT_HEIGHT)] = 0

    @model_validator(mode="after")
    def _seat(self) -> "Placement":
        if self.pose == "sitting" and self.seat_height < MIN_SEAT_HEIGHT:
            raise ValueError(f"Someone sitting needs a seat at least {MIN_SEAT_HEIGHT} m high")
        return self


class Person(Placement):
    """One of the bible's characters, placed."""

    character: Id


class Extra(Placement):
    """Someone in the background the script doesn't name, such as a patron: drawn as a plain grey figure, and
    drawn in by the image model all at once, since who is who among them doesn't matter."""

    name: str = Field(min_length=1, max_length=60)


class PlacedProp(Record):
    """One of the bible's props, placed as a box."""

    prop: Id
    size: tuple[Length, Length, Length]
    center: Point
    turn: Degrees = 0
    colour: Color = "#9a8f80"


class ShotStaging(Record):
    """A shot of the staging: its camera, the characters who stand elsewhere than the scene places them (by
    character), what each is doing in words, what the extras are like and doing, and what a finishing pass adds over
    the whole picture (empty for none: a finishing pass with nothing to add does harm, such as taking a character's
    glasses off)."""

    camera: Camera
    moved: list[Person] = []
    doing: dict[Id, str] = {}
    extras: str = Field(default="", max_length=MAX_TEXT)
    add: str = Field(default="", max_length=MAX_TEXT)


class Staging(Record):
    """Where a scene happens in its location's set: who is where at its start, the extras and placed props, and each
    staged shot's camera, by shot ID. The scene's shots at another location aren't staged, and are drawn as
    without staging."""

    location: Id
    cast: list[Person] = []
    extras: list[Extra] = Field(default=[], max_length=MAX_PLACED)
    props: list[PlacedProp] = []
    shots: dict[Id, ShotStaging] = {}

    def placed(self, shot_id: str) -> dict[str, Person]:
        """Where each of the cast is in a shot, by character: as the scene places them, or as the shot moves them."""
        people = {person.character: person for person in self.cast}
        shot = self.shots.get(shot_id)
        if shot is not None:
            people |= {person.character: person for person in shot.moved}
        return people


def check_staging(staging: Staging, project: Project, script: Script, set_: Set | None) -> list[str]:
    """What's wrong with a scene's staging for the scene's script and its location's set (None while it has none),
    for the user or the text model to fix: characters, props and shots it names that aren't there, someone placed
    twice or outside the room, a staged shot whose characters aren't all placed, and a camera outside the room or
    missing for a shot at the location."""
    problems = []
    if project.location(staging.location) is None:
        problems.append(f"The location {staging.location!r} isn't in the bible")
    names = [person.character for person in staging.cast]
    for place, character in enumerate(names):
        if project.character(character) is None:
            problems.append(f"The character {character!r} isn't in the bible")
        elif character in names[:place]:
            problems.append(f"{_name(project, character)} is placed twice")
    extras = [extra.name for extra in staging.extras]
    problems += [f"Two extras are named {name!r}" for place, name in enumerate(extras) if name in extras[:place]]
    problems += [f"The prop {each.prop!r} isn't in the bible" for each in staging.props
                 if project.prop(each.prop) is None]
    shots = {shot.assigned_id: shot for shot in script.shots}
    for shot_id, shot_staging in staging.shots.items():
        shot = shots.get(shot_id)
        if shot is None:
            problems.append(f"There's no shot {shot_id!r} in the script")
            continue
        label = f"Shot {list(shots).index(shot_id) + 1}"
        if shot.location != staging.location:
            problems.append(f"{label} isn't at {_location_name(project, staging.location)}")
        moved = [person.character for person in shot_staging.moved]
        for place, character in enumerate(moved):
            if character not in names:
                problems.append(f"{label} moves {_name(project, character)}, who isn't in the cast")
            elif character in moved[:place]:
                problems.append(f"{label} moves {_name(project, character)} twice")
        placed = staging.placed(shot_id)
        problems += [f"{label} shows {_name(project, each)}, who isn't placed" for each in shot.characters
                     if each not in placed and project.character(each) is not None]
        problems += [f"{label} says what {_name(project, each)} is doing, who isn't in it"
                     for each in shot_staging.doing if each not in shot.characters]
        if set_ is not None and not inside(set_, shot_staging.camera.position, height=True):
            problems.append(f"{label}'s camera is outside the room")
        if set_ is not None:
            problems += [f"{label} moves {_name(project, person.character)} outside the room"
                         for person in shot_staging.moved if not inside(set_, person.position)]
    missing = [place for place, shot in enumerate(script.shots, start=1)
               if shot.location == staging.location and shot.keyframe and not shot.crop
               and shot.assigned_id not in staging.shots]
    if missing:
        listed = ", ".join(str(place) for place in missing)
        problems.append(f"{'Shot' if len(missing) == 1 else 'Shots'} {listed} {'has' if len(missing) == 1 else 'have'} "
                        "no camera")
    if set_ is not None:
        problems += [f"{_name(project, person.character)} is outside the room" for person in staging.cast
                     if not inside(set_, person.position)]
        problems += [f"{extra.name} is outside the room" for extra in staging.extras
                     if not inside(set_, extra.position)]
    return problems


def inside(set_: Set, point: Sequence[float], *, height: bool = False) -> bool:
    """Whether a spot on the floor (or with height, a point) is in the room, give or take ROOM_MARGIN."""
    room = set_.room
    sizes = (room.width, room.depth, room.height) if height else (room.width, room.depth)
    return all(-ROOM_MARGIN <= value <= size + ROOM_MARGIN for value, size in zip(point, sizes, strict=False))


def _name(project: Project, character: str) -> str:
    entry = project.character(character)
    return entry.name if entry is not None else repr(character)


def _location_name(project: Project, location: str) -> str:
    entry = project.location(location)
    return entry.name if entry is not None else repr(location)


def seats(set_: Set) -> list[tuple[int, float]]:
    """What someone can sit on in a set: of its shapes, by their place in it, those as high as a seat can be and wide
    enough, each with how high its top is (to the millimetre). A table and a counter are among them, as high as a bar
    stool."""
    found = []
    for place, shape in enumerate(set_.shapes):
        top = round(shape.center[2] + shape.size[2] / 2, 3)
        across = shape.size[0] if shape.kind == "cylinder" else min(shape.size[:2])
        if MIN_SEAT_HEIGHT <= top <= MAX_SEAT_HEIGHT and across >= MIN_SEAT_ACROSS:
            found.append((place, top))
    return found


# What's where in a set, in words


def describe_set(set_: Set) -> list[str]:
    """What's where in a set, a line each, in words a script is written in: the room's size, then each of its shapes
    and signs, seen from the entrance (on the left, at the back). Shapes of the same name are told together, with how
    many are where, so a set's dozen stools take a line."""
    room = set_.room
    lines = [f"{room.width:g} m wide, {room.depth:g} m deep and {room.height:g} m high"]
    placed: dict[str, Counter[str]] = {}
    for shape in set_.shapes:
        half_x, half_y = _footprint(shape)
        across = _zones(shape.center[0] - half_x, shape.center[0] + half_x, shape.center[0], room.width, _ACROSS)
        back = _zones(shape.center[1] - half_y, shape.center[1] + half_y, shape.center[1], room.depth, _BACK)
        placed.setdefault(shape.name, Counter())[f"{across}, {back}"] += 1
    for name, where in placed.items():
        if len(where) == 1:
            [(words, count)] = where.items()
            lines.append(f"{name}{f' ({count})' if count > 1 else ''}: {words}")
        else:
            lines.append(f"{name}: " + "; ".join(f"{count} {words}" for words, count in where.items()))
    for sign in set_.signs:
        if sign.wall in ("left", "right"):
            along = _zones(sign.at[1] - sign.size[0] / 2, sign.at[1] + sign.size[0] / 2, sign.at[1], room.depth, _BACK)
        else:
            along = _zones(sign.at[0] - sign.size[0] / 2, sign.at[0] + sign.size[0] / 2, sign.at[0], room.width,
                           _ACROSS)
        wall = "entrance" if sign.wall == "front" else sign.wall
        lines.append(f"{sign.name} (a sign): on the {wall} wall, {along}")
    return lines


# The words for where a shape is across the room (along x) and how far back (along y), by the thirds of the room it
# takes up: the first, the second, the last, the first two, the last two, or all three.
_ACROSS = {(0,): "on the left", (1,): "in the middle", (2,): "on the right", (0, 1): "from the left to the middle",
           (1, 2): "from the middle to the right", (0, 1, 2): "across the room"}
_BACK = {(0,): "near the entrance", (1,): "halfway back", (2,): "at the back", (0, 1): "from the entrance halfway back",
         (1, 2): "from halfway back to the back wall", (0, 1, 2): "from the entrance to the back wall"}


def _footprint(shape: Shape) -> tuple[float, float]:
    """Half how far a shape reaches along x and along y, turned as it is."""
    if shape.kind == "cylinder":
        return shape.size[0] / 2, shape.size[0] / 2
    turn = math.radians(shape.turn)
    width, depth = shape.size[0] / 2, shape.size[1] / 2
    return (abs(width * math.cos(turn)) + abs(depth * math.sin(turn)),
            abs(width * math.sin(turn)) + abs(depth * math.cos(turn)))


def _zones(low: float, high: float, middle: float, size: float, words: dict[tuple[int, ...], str]) -> str:
    """Where something reaching from low to high (its middle at middle) is in a room of size, in words: the third its
    middle is in, and every third it takes up more than a tenth of the room of."""
    thirds = {min(2, max(0, int(middle / size * 3)))}
    for third in range(3):
        start, end = third * size / 3, (third + 1) * size / 3
        if min(high, end) - max(low, start) > size / 10:
            thirds.add(third)
    # A long counter that takes up the first and the last third takes up the middle too.
    return words[tuple(range(min(thirds), max(thirds) + 1))]


# How someone is seen from a camera


def seen_from(camera: Camera, placement: Placement) -> str:
    """How a person is seen from the camera, in words for the image model, from the angle between where they face
    and where the camera is: from the front, at three quarters, from the side, or from behind, turned towards the
    left or right of the picture."""
    facing = math.radians(placement.facing)
    forward = (math.sin(facing), math.cos(facing))
    to_camera = (camera.position[0] - placement.position[0], camera.position[1] - placement.position[1])
    distance = math.hypot(*to_camera)
    if distance < 1e-6:
        return "from the front"
    cosine = (forward[0] * to_camera[0] + forward[1] * to_camera[1]) / distance
    angle = math.degrees(math.acos(max(-1.0, min(1.0, cosine))))
    look = (camera.look_at[0] - camera.position[0], camera.look_at[1] - camera.position[1])
    # Facing the right of the picture: where they face crosses the camera's view from its left to its right.
    side = "right" if forward[0] * look[1] - forward[1] * look[0] > 0 else "left"
    if angle < 25:
        return "from the front"
    if angle < 70:
        return f"at three quarters from the front, turned towards the {side} of the picture"
    if angle < 115:
        return f"from the side, facing the {side} of the picture"
    if angle < 155:
        return (f"at three quarters from behind, turned away towards the {side} of the picture, so mostly the back of "
                "the head and the shoulder show, and little or nothing of the face")
    return "from behind, so the back of the head shows and no face"


def turned_from(camera: Camera, other: Camera) -> float:
    """How far round, in degrees seen from above (0 to 180), one camera looks from another."""
    difference = abs(camera.heading - other.heading) % 360
    return min(difference, 360 - difference)


def look_picture[T](camera: Camera, candidates: Sequence[tuple[T, Camera]]) -> T | None:
    """The picture to take a plate's look from: the first of the candidates (each with where its camera stood) taken
    from a camera at least MIN_LOOK_DEGREES round from the shot's; None when none is."""
    return next((each for each, other in candidates if turned_from(camera, other) >= MIN_LOOK_DEGREES), None)
