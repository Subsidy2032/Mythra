"""What of a scene's staging still fits its location's set once the set has changed (server/production/staging.py), so
only the rest is staged again (server/production/steps/staging_step.py).

Everyone, everything placed and every camera is judged against the set it was placed for, not against rules for sets in
general: whoever stood in the counter all along still does, while a chair that's gone from under someone is noticed.
Someone fits while they're in the room, have the seat they had, aren't inside something they weren't in before, and are
still by the thing they were by, on the same side of it. A camera does while it's in the room, isn't inside something,
and nothing that wasn't there stands between it and the people it shows. What isn't noticed is anything they were
farther from: that someone looks at a jukebox, or that it was seen behind them, is only in words.

Lengths are in metres, and "over" and "beside" are as seen from above.
"""

import math
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from server.production.models import Record
from server.production.parts import Ellipsoid, limbs
from server.production.staging import MIN_SEAT_HEIGHT, Camera, PlacedProp, Placement, Set, Shape, Staging, inside

# How much higher or lower than they are what someone sits on, or a prop stands on, can be, and how far to the side of
# them, for it to be under them; and how much nearer a thing they were by can come.
SLIP = 0.05
# How far the seat someone sits on can be from the height the staging says, for one that never quite fit.
ODD_SEAT = 0.3
# The nearest thing within NEARBY is what someone is by, and they still are while it's within STILL_NEARBY.
NEARBY = 0.75
STILL_NEARBY = 1.0
# How far a thing's middle can have moved for it to be the same thing under another name.
SAME_PLACE = 0.1
# How near someone's spot a thing is that their body is in.
BODY = 0.1
# Which heights someone standing takes up, and which things reach high or low enough for someone to be by: not a rug or
# a lamp over the table.
STANDING = (0.15, 1.7)
BESIDE = (0.4, 1.5)
# Which heights someone sitting takes up, over their seat.
SITTING = (0.15, 0.9)

Range = tuple[float, float]


@dataclass(frozen=True)
class Unsettled:
    """What of a staging no longer fits its set, which has changed since, each with why in words that follow its name
    ("has no seat there any more")."""

    # By character: those who don't fit where the scene places them.
    cast: dict[str, str]
    # By shot, then character: those who don't fit where the shot moves them.
    moved: dict[str, dict[str, str]]
    # By shot, following "Shot 2's camera".
    cameras: dict[str, str]
    # By name.
    extras: dict[str, str]
    # By prop, as placed_props tells them apart.
    props: dict[str, str]


def pieces(staging: Staging) -> dict[str, Record]:
    """What a staging is made up of, each by a key of its own: everyone and everything it places, and its shots."""
    return {**{f"cast/{each.character}": each for each in staging.cast},
            **{f"extras/{each.name}": each for each in staging.extras},
            **{f"props/{place}": each for place, each in placed_props(staging).items()},
            **{f"shots/{shot}": each for shot, each in staging.shots.items()}}


def placed_props(staging: Staging) -> dict[str, PlacedProp]:
    """The placed props, each by a key of its own: its ID, and for another of the same prop its place among them too
    ("lantern/2"), which no ID has."""
    times: Counter[str] = Counter()
    found = {}
    for each in staging.props:
        times[each.prop] += 1
        found[each.prop if times[each.prop] == 1 else f"{each.prop}/{times[each.prop]}"] = each
    return found


def unsettled(staging: Staging, before: Set, now: Set, shown: Mapping[str, Sequence[str]],
              earlier: Mapping[str, Set] | None = None) -> Unsettled:
    """What of a staging made for one set (before) no longer fits the set as it is (now). shown: the characters of the
    shots it's asked for, by shot; what the staging has of others isn't looked at. earlier: the sets that some of its
    pieces were made for instead, by their keys, since they were kept when the rest was staged for before."""
    def made_for(piece: str) -> Set:
        return (earlier or {}).get(piece, before)

    shots = {shot: (staging.shots[shot], made_for(f"shots/{shot}")) for shot in shown if shot in staging.shots}
    moved = {shot: _unfit((person.character, _person(person, then, now)) for person in each.moved)
             for shot, (each, then) in shots.items()}
    return Unsettled(
        cast=_unfit((person.character, _person(person, made_for(f"cast/{person.character}"), now))
                    for person in staging.cast),
        moved={shot: people for shot, people in moved.items() if people},
        cameras=_unfit(
            (shot, _camera(each.camera, [placed[one] for one in shown[shot] if one in placed], then, now))
            for shot, (each, then) in shots.items() for placed in [staging.placed(shot)]
        ),
        extras=_unfit((extra.name, _person(extra, made_for(f"extras/{extra.name}"), now)) for extra in staging.extras),
        props=_unfit((place, _prop(prop, made_for(f"props/{place}"), now))
                     for place, prop in placed_props(staging).items()),
    )


def another_place(before: Set, now: Set) -> bool:
    """Whether a set is another place altogether: most of the things that were in the one before are gone, each of which
    is one of those there now at most, and most of the kinds of them, by name. So neither a hall that lost its lectern
    and kept forty chairs is, nor a counter cleared of its twenty bottles. Nothing a staging has of that place says
    anything of this one, wherever its people stand."""
    left = _left(before.shapes, now.shapes)
    kinds, kinds_left = ({shape.name for shape in shapes} for shapes in (before.shapes, left))
    return len(left) * 2 < len(before.shapes) and len(kinds_left) * 2 < len(kinds)


def away(shape: Shape, spot: Sequence[float]) -> float:
    """How far a spot on the floor is from a shape, turned as it is: 0 for one over or under it."""
    return math.hypot(*_towards(shape, spot))


def _out_of(shape: Shape, spot: Sequence[float]) -> float:
    """How far a spot on the floor is out of a shape: away from it, or for one over or under it, how deep in it, as less
    than 0: how far its nearest side is."""
    distance = away(shape, spot)
    if distance > 0:
        return distance
    x, y = spot[0] - shape.center[0], spot[1] - shape.center[1]
    if shape.kind == "cylinder":
        return math.hypot(x, y) - shape.size[0] / 2
    x, y = _turned(shape, x, y)
    return max(abs(x) - shape.size[0] / 2, abs(y) - shape.size[1] / 2)


def _unfit(found: Iterable[tuple[str, str | None]]) -> dict[str, str]:
    """Those with something wrong, by name, with the first thing found for each."""
    wrong: dict[str, str] = {}
    for name, why in found:
        if why is not None:
            wrong.setdefault(name, why)
    return wrong


# People, extras and props


def _person(placed: Placement, before: Set, now: Set) -> str | None:
    """Why someone no longer fits where they are, or None."""
    spot = placed.position
    if not inside(now, spot):
        return "is outside the room"
    if before is now:
        return None
    body, sits_on = STANDING, None
    if placed.pose == "sitting":
        sits_on = _seat(placed, before)
        if sits_on is not None and not _under(now, spot, sits_on):
            return "has no seat there any more"
        body = (placed.seat_height + SITTING[0], placed.seat_height + SITTING[1])
    among = _newly_inside(spot, body, BODY, before, now)
    if among is not None:
        return f"is inside the {among.name} now"
    # What they're by isn't what they sit on, nor what that stands on.
    seat = [] if sits_on is None else [shape for shape in before.shapes
                                       if away(shape, spot) <= SLIP and _top(shape) <= sits_on + SLIP]
    return _no_longer_by(spot, BESIDE, seat, before, now)


def _seat(placed: Placement, before: Set) -> float | None:
    """The height of what someone sat on: the one the staging says, or for a seat that never quite had it, that of what
    was under them nearest to it. None for someone who sat on nothing."""
    heights = [(abs(_top(shape) - placed.seat_height), _top(shape)) for shape in before.shapes
               if _top(shape) >= MIN_SEAT_HEIGHT and away(shape, placed.position) <= SLIP]
    off, top = min(heights, default=(math.inf, 0.0))
    if off > ODD_SEAT:
        return None
    return placed.seat_height if off <= SLIP else top


def _prop(prop: PlacedProp, before: Set, now: Set) -> str | None:
    """Why a placed prop no longer fits where it is, or None."""
    spot, reach = prop.center[:2], (prop.center[2] - prop.size[2] / 2, prop.center[2] + prop.size[2] / 2)
    if before is now:
        return None
    if inside(before, spot) and not inside(now, spot):
        return "is outside the room"
    # What stands on the floor has that under it, whatever becomes of a rug.
    stood = reach[0] > SLIP and _under(before, spot, reach[0])
    if stood and not _under(now, spot, reach[0]):
        return "has nothing under it any more"
    among = _newly_inside(spot, (reach[0] + SLIP, reach[1]), 0, before, now)
    if among is not None:
        return f"is inside the {among.name} now"
    # One that stood on nothing hangs, or is held, or stands on the floor: by what was beside it.
    return None if stood else _no_longer_by(spot, reach, [], before, now)


def _under(set_: Set, spot: Sequence[float], height: float) -> bool:
    """Whether something's top is at a height under a spot, give or take SLIP."""
    return any(abs(_top(shape) - height) <= SLIP and away(shape, spot) <= SLIP for shape in set_.shapes)


def _newly_inside(spot: Sequence[float], body: Range, within: float, before: Set, now: Set) -> Shape | None:
    """What now stands where someone's body, or a prop, is that didn't before: over the spot, or within this far of
    it, at the heights the body takes up. Whoever was by a thing already was so only as far as they were: one that comes
    over them is such a thing too. Whoever was in one is in it however large it's made: they stand on a stage, or sit in
    a booth that's one box."""
    def around(set_: Set) -> list[tuple[Shape, float]]:
        return [(shape, out) for shape in set_.shapes
                if _reaches(shape, body) and (out := _out_of(shape, spot)) <= within]

    already = around(before)
    for shape, out in around(now):
        was = min((was for each, was in already if _same(shape, each)), default=math.inf)
        if was > 0 and out < was - SLIP:
            return shape
    return None


def _no_longer_by(spot: Sequence[float], heights: Range, but: Sequence[Shape], before: Set, now: Set) -> str | None:
    """Why someone, or a prop, is no longer by the nearest thing they were by (but for some), or None: it's gone from
    beside them, or is on another side of them. A wall counts, so whoever stood by the back wall is noticed when the
    room gets deeper."""
    near = [(distance, place, shape) for place, shape in enumerate([*before.shapes, *_walls(before)])
            if _reaches(shape, heights) and shape not in but and (distance := away(shape, spot)) <= NEARBY]
    if not near:
        return None
    _, _, was = min(near)
    still = [shape for shape in [*now.shapes, *_walls(now)]
             if _reaches(shape, heights) and _same(was, shape) and away(shape, spot) <= STILL_NEARBY]
    if not still:
        return f"isn't by the {was.name} any more"
    towards = _towards(was, spot)
    if any(towards) and all(any(there := _towards(shape, spot)) and _dot(towards, there) <= 0 for shape in still):
        return f"is on another side of the {was.name} now"
    return None


def _walls(set_: Set) -> list[Shape]:
    """The room's walls, as shapes."""
    room, thin = set_.room, 0.001
    along, across, half = (thin, room.depth, room.height), (room.width, thin, room.height), room.height / 2
    return [Shape(name=name, size=size, center=center, colour="#000000") for name, size, center in (
        ("left wall", along, (0, room.depth / 2, half)), ("right wall", along, (room.width, room.depth / 2, half)),
        ("entrance's wall", across, (room.width / 2, 0, half)),
        ("back wall", across, (room.width / 2, room.depth, half)),
    )]


# Cameras


def _camera(camera: Camera, people: Sequence[Placement], before: Set, now: Set) -> str | None:
    """Why a shot's camera no longer fits where it is, or None. people: those the shot shows, where it has them."""
    at = camera.position
    if not inside(now, at, height=True):
        return "is outside the room"
    if before is now:
        return None
    among = _newly_inside(at, (at[2], at[2]), 0, before, now)
    if among is not None:
        return f"is inside the {among.name} now"
    # Each face it sees, or without anyone, half the way to what it looks at, since that can be the thing itself.
    seen = [_face(each) for each in people] or [
        tuple((one + other) / 2 for one, other in zip(at, camera.look_at, strict=True))]
    there, here = ({_solid(shape) for shape in set_.shapes} for set_ in (before, now))
    moved = [shape for shape in now.shapes if _solid(shape) not in there]
    gone = [shape for shape in before.shapes if _solid(shape) not in here]
    for face in seen if moved else ():
        # Each thing by itself: one that was in the way and still is, moved or not, isn't held against the camera.
        across, was = ([shape for shape in shapes if _crosses(shape, at, face)] for shapes in (moved, gone))
        left = _left(across, was)
        new = next((shape for shape in across if not any(shape is each for each in left)), None)
        if new is not None:
            return f"has the {new.name} in its way now"
    return None


def _face(placed: Placement) -> tuple[float, ...]:
    """The middle of someone's head, over their spot, as their figure has it."""
    return *placed.position, next(each.center[2] for each in limbs(placed.pose, placed.seat_height)
                                  if isinstance(each, Ellipsoid))


def _crosses(shape: Shape, start: Sequence[float], end: Sequence[float]) -> bool:
    """Whether the straight way from one point to another goes through a shape (for a cylinder, the box around it)."""
    x, y = _turned(shape, start[0] - shape.center[0], start[1] - shape.center[1])
    along, across = _turned(shape, end[0] - start[0], end[1] - start[1])
    enter, leave = 0.0, 1.0
    for at, way, size in ((x, along, shape.size[0]), (y, across, shape.size[1]),
                          (start[2] - shape.center[2], end[2] - start[2], shape.size[2])):
        if abs(way) < 1e-9:
            if abs(at) > size / 2:
                return False
            continue
        first, second = sorted(((-size / 2 - at) / way, (size / 2 - at) / way))
        enter, leave = max(enter, first), min(leave, second)
    return enter <= leave


# Shapes


def _same(one: Shape, other: Shape) -> bool:
    """Whether two sets' shapes are the same thing: of the same name, or in the same place under another."""
    return one.name == other.name or math.dist(one.center, other.center) <= SAME_PLACE


def _left(shapes: Sequence[Shape], others: Sequence[Shape]) -> list[Shape]:
    """Those of some shapes that are among others too, each of which is one of them at most: first those of the same
    name in the same place, then those in the same place under another name, and then of the same name elsewhere."""
    def near(one: Shape, other: Shape) -> bool:
        return math.dist(one.center, other.center) <= SAME_PLACE

    left, free, rest = [], list(others), list(shapes)
    for alike in (lambda one, other: one.name == other.name and near(one, other), near,
                  lambda one, other: one.name == other.name):
        still = []
        for shape in rest:
            place = next((place for place, other in enumerate(free) if alike(shape, other)), None)
            if place is None:
                still.append(shape)
            else:
                left.append(shape)
                del free[place]
        rest = still
    return left


def _solid(shape: Shape) -> tuple:
    """What of a shape can be in the way: not its name or its colour."""
    return shape.kind, shape.size, shape.center, shape.turn


def _top(shape: Shape) -> float:
    return shape.center[2] + shape.size[2] / 2


def _reaches(shape: Shape, heights: Range) -> bool:
    """Whether a shape takes up any of the heights from one to another."""
    return _top(shape) >= heights[0] and shape.center[2] - shape.size[2] / 2 <= heights[1]


def _towards(shape: Shape, spot: Sequence[float]) -> tuple[float, float]:
    """The way from a spot to the nearest of a shape, seen from above: (0, 0) for one over or under it."""
    x, y = spot[0] - shape.center[0], spot[1] - shape.center[1]
    if shape.kind == "cylinder":
        distance = math.hypot(x, y)
        share = max(0.0, 1 - shape.size[0] / 2 / distance) if distance else 0.0
        return -x * share, -y * share
    x, y = _turned(shape, x, y)
    x = min(max(x, -shape.size[0] / 2), shape.size[0] / 2) - x
    y = min(max(y, -shape.size[1] / 2), shape.size[1] / 2) - y
    angle = math.radians(shape.turn)
    return x * math.cos(angle) + y * math.sin(angle), y * math.cos(angle) - x * math.sin(angle)


def _turned(shape: Shape, x: float, y: float) -> tuple[float, float]:
    """A direction in the room as the shape has it before it's turned; a cylinder's turn makes no difference."""
    angle = 0.0 if shape.kind == "cylinder" else math.radians(shape.turn)
    return x * math.cos(angle) - y * math.sin(angle), x * math.sin(angle) + y * math.cos(angle)


def _dot(one: tuple[float, float], other: tuple[float, float]) -> float:
    return one[0] * other[0] + one[1] * other[1]
