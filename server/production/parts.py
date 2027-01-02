"""What there is to draw of a set and of a staging in it (server/production/staging.py), and how it looks: the one
place that says so. Everything that draws a staged scene draws these parts: the server's renderer
(server/production/render.py), and the browser, which gets a staging's as they are here (of_staging, GET
.../staging/parts in docs/api.md) and a set's alone (of_location, GET .../set/parts). Neither has a colour, a size, a
light or a limb of its own, so a change here changes what both draw. The parts are plain: numbers, colours as #rrggbb,
and names; how one is drawn is each renderer's own.

What a change here does to outputs already made: a character's colour (COLOURS) is part of a staged keyframe's plan, so
changing one puts every keyframe drawn with it out of date. The extras' (EXTRA_COLOUR) is also told to the image model
in words ("plain light grey dummies", extras_prompt in server/production/steps/layered_keyframe.py), which have to be
changed with it, and are part of the plan of every staged keyframe with extras. The rest is in no plan: nothing made
before is out of date, but plates and keyframes made from then on are drawn from the new look. The scene that both
renderers are held to in the tests is worked out again then (see server/tests/stage_scene.py).

Coordinates are the staging's: metres, x to the right and y from the entrance to the back wall, z up; turns and facings
are degrees clockwise seen from above.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Literal

from server.production.models import MAIN_IMAGE, Project
from server.production.staging import CHAIR_HEIGHT, Person, PlacedProp, Placement, Pose, Set, Sign, Staging, seats

Vector = tuple[float, float, float]

# The colours a shot's characters are drawn in, by their place in the scene's cast, so each keeps theirs from shot to
# shot: bright ones that nothing in a room has, each with its name for the prompt. Extras are all light grey.
COLOURS = (
    ("blue", "#1f62ff"),
    ("pink", "#ff3fb4"),
    ("green", "#22d34a"),
    ("purple", "#8f45ff"),
    ("cyan", "#00d8d8"),
    ("orange", "#ff8a1c"),
    ("yellow", "#ffe11a"),
    ("red", "#ff2626"),
)
EXTRA_COLOUR = ("light grey", "#a6a6a6")
# How large a prop is as it's first placed, in metres: its real size isn't known, since the bible has it in words alone.
NEW_PROP_SIZE = (0.3, 0.3, 0.3)
# How bright a sign's picture is, and that of one that glows.
SIGN_BRIGHTNESS = (0xDD / 255, 1.0)
# How far a sign stands off its wall.
SIGN_OFFSET = 0.012


# The set


@dataclass(frozen=True)
class RoomPart:
    """The room, from one corner of its floor (0, 0, 0) to the far one of its ceiling (size), seen from inside: one
    seen from outside shows its far sides, so a camera just outside a wall sees through it."""

    size: Vector
    walls: str
    ceiling: str
    floor: str


@dataclass(frozen=True)
class Box:
    """A box by its centre and size (along x, along y, height), turned clockwise seen from above. One that glows is
    drawn in its colour, without shading. prop: which of the bible's props it is, by ID, for one a staging placed; None
    for a shape of the set."""

    name: str
    center: Vector
    size: Vector
    turn: float
    colour: str
    glow: bool = False
    prop: str | None = None
    kind: Literal["box"] = "box"


@dataclass(frozen=True)
class Cylinder:
    """An upright cylinder by its centre; one that glows is drawn in its colour, without shading."""

    name: str
    center: Vector
    radius: float
    height: float
    colour: str
    glow: bool = False
    kind: Literal["cylinder"] = "cylinder"


@dataclass(frozen=True)
class WallPicture:
    """A sign: a picture on a wall, seen only from the side it faces (inward, into the room), upright, with its width
    along across, from its left to its right. It's cut out of one of the location's reference images (image: its ID,
    None for the main one; take: the one in use, where it's known) at crop, which is left, top, width and height as
    fractions of the image from its top left. It isn't shaded: its image's colours are shown times brightness."""

    name: str
    center: Vector
    inward: Vector
    across: Vector
    size: tuple[float, float]
    image: str | None
    crop: tuple[float, float, float, float]
    brightness: float
    take: int | None = None
    kind: Literal["picture"] = "picture"


SetPart = Box | Cylinder | WallPicture


def of_set(set_: Set, props: Sequence[PlacedProp] = (),
           prop_names: Mapping[str, str] | None = None) -> tuple[RoomPart, tuple[SetPart, ...]]:
    """The empty place: its room, then its shapes, the placed props (named by prop_names, by ID, or else by their ID)
    and its signs. In that order, since of two surfaces in the same spot, the renderer shows the first."""
    room = set_.room
    parts: list[SetPart] = []
    for shape in set_.shapes:
        if shape.kind == "box":
            parts.append(Box(shape.name, shape.center, shape.size, shape.turn, shape.colour, shape.glow))
        else:
            parts.append(Cylinder(shape.name, shape.center, shape.size[0] / 2, shape.size[2], shape.colour, shape.glow))
    parts += [_placed_prop(prop, prop_names or {}) for prop in props]
    parts += [_wall_picture(set_, sign) for sign in set_.signs]
    surfaces = set_.surfaces
    return (RoomPart((room.width, room.depth, room.height), surfaces.walls, surfaces.ceiling, surfaces.floor),
            tuple(parts))


def _placed_prop(prop: PlacedProp, names: Mapping[str, str]) -> Box:
    return Box(names.get(prop.prop, prop.prop), prop.center, prop.size, prop.turn, prop.colour, prop=prop.prop)


def _wall_picture(set_: Set, sign: Sign) -> WallPicture:
    room = set_.room
    x, y, z = sign.at
    # Just off each wall, its direction into the room, and the picture's left-to-right direction seen from inside.
    walls: dict[str, tuple[Vector, Vector, Vector]] = {
        "left": ((SIGN_OFFSET, y, z), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
        "right": ((room.width - SIGN_OFFSET, y, z), (-1.0, 0.0, 0.0), (0.0, -1.0, 0.0)),
        "back": ((x, room.depth - SIGN_OFFSET, z), (0.0, -1.0, 0.0), (1.0, 0.0, 0.0)),
        "front": ((x, SIGN_OFFSET, z), (0.0, 1.0, 0.0), (-1.0, 0.0, 0.0)),
    }
    center, inward, across = walls[sign.wall]
    return WallPicture(sign.name, center, inward, across, sign.size, None if sign.image == MAIN_IMAGE else sign.image,
                       sign.crop, SIGN_BRIGHTNESS[sign.glow])


# People


@dataclass(frozen=True)
class Capsule:
    """A rounded rod from start to end: every point within radius of the line between them."""

    start: Vector
    end: Vector
    radius: float
    kind: Literal["capsule"] = "capsule"


@dataclass(frozen=True)
class Ellipsoid:
    """An ellipsoid by its centre and its radius along x, y and z."""

    center: Vector
    radii: Vector
    kind: Literal["ellipsoid"] = "ellipsoid"


Limb = Capsule | Ellipsoid


def limbs(pose: Pose, seat_height: float) -> tuple[Limb, ...]:
    """A plain adult around their own spot, facing the back wall (x to their right, y ahead, z up), standing or sitting
    on a seat of seat_height: limbs as capsules, the head as an ellipsoid, and a nose and forearms reaching forward to
    show which way it faces."""
    sitting = pose == "sitting"
    hip = seat_height + 0.09 if sitting else 0.9
    shoulder = hip + 0.5
    parts: list[Limb] = [
        Capsule((0, 0, hip + 0.06), (0, 0, shoulder - 0.08), 0.155),
        Capsule((-0.15, 0, shoulder - 0.03), (0.15, 0, shoulder - 0.03), 0.075),
        Capsule((0, 0, shoulder), (0, 0, shoulder + 0.1), 0.055),
        Ellipsoid((0, 0.01, shoulder + 0.23), (0.101, 0.115, 0.132)),
        Capsule((0, 0.11, shoulder + 0.22), (0, 0.15, shoulder + 0.22), 0.025),
    ]
    for side in (-1, 1):
        elbow = (side * 0.25, 0.08 if sitting else 0, shoulder - 0.31)
        hand = (side * 0.13, 0.33, max(shoulder - 0.27, 0.8)) if sitting else (side * 0.24, 0.06, shoulder - 0.56)
        parts += [Capsule((side * 0.22, 0, shoulder - 0.05), elbow, 0.045), Capsule(elbow, hand, 0.04)]
        if sitting:
            knee = (side * 0.12, 0.45, hip - 0.01)
            parts += [Capsule((side * 0.1, 0, hip), knee, 0.07),
                      Capsule(knee, (side * 0.12, 0.42, max(hip - 0.46, 0.05)), 0.055)]
        else:
            parts.append(Capsule((side * 0.1, 0, hip), (side * 0.11, 0, 0.06), 0.075))
    return tuple(parts)


def colour_of(staging: Staging, character: str) -> tuple[str, str]:
    """A character's figure's colour (its name, and as #rrggbb), by their place in the cast."""
    order = [person.character for person in staging.cast]
    place = order.index(character) if character in order else len(order)
    return COLOURS[place % len(COLOURS)]


def characters_in(staging: Staging, shot_id: str, characters: Sequence[str]) -> dict[str, Person]:
    """Of a shot's characters (by ID, as the script lists them), those the staging places, each once, where it places
    them in that shot."""
    placed = staging.placed(shot_id)
    return {key: placed[key] for key in dict.fromkeys(characters) if key in placed}


# How it all looks


@dataclass(frozen=True)
class Light:
    """How bright a surface is, as a share of its colour: from ground for one facing down, evenly up to sky for one
    facing up, and up to side more the straighter it faces direction (a unit vector towards where that light comes
    from)."""

    sky: float = 0.70
    ground: float = 0.42
    side: float = 0.35
    direction: Vector = (2 / 7, -3 / 7, 6 / 7)


@dataclass(frozen=True)
class Edges:
    """The thin lines where one of the set's surfaces meets another or turns by more than degrees (a box's corner), in
    colour, or room_colour where both are the room's. People get none."""

    degrees: float = 25.0
    colour: str = "#3a3a3a"
    room_colour: str = "#555555"


@dataclass(frozen=True)
class Look:
    """How parts are drawn: the colour where there's nothing (outside the room), the light and the edge lines."""

    background: str = "#000000"
    light: Light = Light()
    edges: Edges = Edges()


LOOK = Look()


# A location's set alone


@dataclass(frozen=True)
class LocationParts:
    """What there is to draw of a location's set: which of its takes this is, the room and what's in it, and how it
    all looks."""

    take: int
    room: RoomPart
    parts: tuple[SetPart, ...]
    look: Look = LOOK


def of_location(set_: Set, images: Mapping[str, int], take: int) -> LocationParts:
    """What there is to draw of a location's set (its take), with nothing and no one put in it. images: as in
    of_staging."""
    room, parts = of_set(set_)
    return LocationParts(take, room, _with_images(parts, images))


def _with_images(parts: Sequence[SetPart], images: Mapping[str, int]) -> tuple[SetPart, ...]:
    """The parts, each picture on a wall with the take in use of the image it's cut out of (images, by image ID), and
    without those whose image has none."""
    found: list[SetPart] = []
    for part in parts:
        if isinstance(part, WallPicture):
            shown = images.get(part.image or MAIN_IMAGE)
            if shown is not None:
                found.append(replace(part, take=shown))
        else:
            found.append(part)
    return tuple(found)


# A staging


@dataclass(frozen=True)
class Body:
    """A figure in a pose (see limbs), which everyone in that pose is drawn as, in their spot and colour."""

    pose: Pose
    seat_height: float
    parts: tuple[Limb, ...]


@dataclass(frozen=True)
class Seat:
    """Something of the set someone can sit on: which of the parts it is, by its place in them, and how high its top
    is. Its name and where it stands are the part's."""

    part: int
    height: float


@dataclass(frozen=True)
class StagedPerson:
    """Someone in a shot: a character (by ID; None for an extra) and their name, their colour, their spot on the floor
    and which way they face, and their body, by its place in StagingParts.bodies."""

    character: str | None
    name: str
    colour: str
    position: tuple[float, float]
    facing: float
    body: int


@dataclass(frozen=True)
class StagingParts:
    """What there is to draw of a scene's staging: which of its takes this is, the room and what's in it, the bodies,
    who's in each staged shot (by ID), and how it all looks. There's a body for every pose someone can be put in, in use
    or not, so a client can have them sit down without asking again: standing, sitting at each height the set has a seat
    of (seats), and at an ordinary chair's where it has none (chair_height). For one that changes the extras and the
    placed props too, there's the colour every extra is drawn in, and unplaced: the bible's props the staging doesn't
    place, each as the box it is when it's first placed, in the middle of the floor."""

    take: int
    room: RoomPart
    parts: tuple[SetPart, ...]
    bodies: tuple[Body, ...]
    shots: dict[str, tuple[StagedPerson, ...]]
    seats: tuple[Seat, ...] = ()
    chair_height: float = CHAIR_HEIGHT
    extra_colour: str = EXTRA_COLOUR[1]
    unplaced: tuple[Box, ...] = ()
    look: Look = LOOK


def of_staging(project: Project, set_: Set, staging: Staging, characters: Mapping[str, Sequence[str]],
               images: Mapping[str, int], take: int) -> StagingParts:
    """What there is to draw of a staging (its take) in its location's set. characters: each shot's of the script, by
    shot ID, in the script's order; a shot the staging has and the script no longer does is left out. images: the takes
    in use of the location's reference images, by image ID (MAIN_IMAGE for the main one); a sign cut out of another is
    left out, as it is from the renderer's views."""
    prop_names = {prop.id: prop.name for prop in project.props}
    room, set_parts = of_set(set_, staging.props, prop_names)
    # A set's shapes are the first of its parts, in its order (of_set).
    sat_on = tuple(Seat(place, height) for place, height in seats(set_))
    bodies: list[Body] = []

    def body(pose: Pose, seat_height: float = 0.0) -> int:
        """The place among the bodies of the one for a pose, which is added when it's the first in it."""
        found = next((place for place, each in enumerate(bodies)
                      if (each.pose, each.seat_height) == (pose, seat_height)), None)
        if found is not None:
            return found
        bodies.append(Body(pose, seat_height, limbs(pose, seat_height)))
        return len(bodies) - 1

    def body_of(placement: Placement) -> int:
        return body(placement.pose, placement.seat_height if placement.pose == "sitting" else 0.0)

    body("standing")
    for height in (CHAIR_HEIGHT, *sorted(seat.height for seat in sat_on)):
        body("sitting", height)

    def name_of(character: str) -> str:
        entry = project.character(character)
        return entry.name if entry is not None else character

    shots = {}
    for shot_id in staging.shots:
        if shot_id not in characters:
            continue
        people = [
            StagedPerson(key, name_of(key), colour_of(staging, key)[1], person.position, person.facing, body_of(person))
            for key, person in characters_in(staging, shot_id, characters[shot_id]).items()
        ]
        people += [StagedPerson(None, extra.name, EXTRA_COLOUR[1], extra.position, extra.facing, body_of(extra))
                   for extra in staging.extras]
        shots[shot_id] = tuple(people)
    middle = (set_.room.width / 2, set_.room.depth / 2, NEW_PROP_SIZE[2] / 2)
    placed = {prop.prop for prop in staging.props}
    unplaced = tuple(_placed_prop(PlacedProp(prop=prop, size=NEW_PROP_SIZE, center=middle), prop_names)
                     for prop in prop_names if prop not in placed)
    return StagingParts(take, room, _with_images(set_parts, images), tuple(bodies), shots, sat_on, unplaced=unplaced)
