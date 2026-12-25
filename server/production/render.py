"""Draws views of a set and the people placed in it (server/production/staging.py): what a staged shot's camera sees,
for the image model to turn into a photograph and for the user to check a staging from, and the masks the layered
keyframe is put together with (server/production/layers.py).

It's a ray-caster in numpy, on the CPU: one ray per pixel, each finding the nearest of the set's boxes, cylinders and
signs, the room's walls, and the people's limbs (capsules) and heads (ellipsoids). A shape is only tested against the
rays of the part of the picture it can cover, so a whole bar with a dozen people takes about a second at 1536x864.
Surfaces are shaded by a soft light from above and one from the side (Lambert), and the set's edges are drawn as
thin dark lines, as a simple 3D view draws them: in plain colours, a jukebox and a door are both boxes, and the lines
and colours are what tell the image model which way the camera looks.

    lens = Lens.through(camera, 1536, 864)
    empty = cast(set_parts(set_, signs), lens)      # the empty place
    person = cast(figure_parts(figure), lens)       # one person alone
    picture(nearest(empty, person))                 # the place with them in it
"""

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import count

import numpy as np

from server.production.staging import Camera, Placement, Set, Sign

# The nearest a surface can be along a ray, so a ray doesn't hit the surface it starts on.
NEAR = 1e-4
# A surface whose direction turns more than this from its neighbour's (a box's corner) gets an edge line.
EDGE_DEGREES = 25.0
EDGE_COLOUR = np.array([0x3A, 0x3A, 0x3A], np.float32) / 255
ROOM_EDGE_COLOUR = np.array([0x55, 0x55, 0x55], np.float32) / 255
# How bright a sign's picture is, unless it glows.
SIGN_BRIGHTNESS = 0xDD / 255
# Where the light from the side comes from, and how strong each light is.
LIGHT = np.array([2.0, -3.0, 6.0]) / 7.0
SKY, GROUND, SIDE = 0.70, 0.42, 0.35
# How far a sign stands off its wall.
SIGN_OFFSET = 0.012
# An empty part of a picture (outside the room, or around a person drawn alone).
BACKGROUND = (0, 0, 0)

_ids = count()


@dataclass(frozen=True)
class Lens:
    """A camera's rays for a picture width by height: where each starts and which way it goes (unit vectors), and
    which way the camera looks; and how it projects a point back into the picture."""

    width: int
    height: int
    origins: np.ndarray
    directions: np.ndarray
    forward: np.ndarray
    project: Callable[[np.ndarray], tuple[np.ndarray, np.ndarray]] = field(repr=False)

    @classmethod
    def through(cls, camera: Camera, width: int, height: int) -> "Lens":
        """The view through a camera, with its vertical field of view."""
        position = np.array(camera.position, float)
        forward = _unit(np.array(camera.look_at, float) - position)
        up_hint = np.array([0.0, 0.0, 1.0]) if abs(forward[2]) < 0.999 else np.array([0.0, 1.0, 0.0])
        right = _unit(np.cross(forward, up_hint))
        up = np.cross(right, forward)
        half_height = math.tan(math.radians(camera.vertical_fov) / 2)
        half_width = half_height * width / height
        across = ((np.arange(width) + 0.5) / width * 2 - 1) * half_width
        down = (1 - (np.arange(height) + 0.5) / height * 2) * half_height
        directions = forward + across[None, :, None] * right + down[:, None, None] * up
        directions /= np.linalg.norm(directions, axis=2, keepdims=True)
        origins = np.broadcast_to(position, directions.shape)

        def project(points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
            relative = points - position
            depth = relative @ forward
            ahead = depth > NEAR
            safe = np.where(ahead, depth, 1.0)
            x = ((relative @ right) / safe / half_width + 1) / 2 * width
            y = (1 - (relative @ up) / safe / half_height) / 2 * height
            return np.stack([x, y], axis=-1), ahead

        return cls(width, height, origins, directions, forward, project)

    @classmethod
    def above(cls, set_: Set, width: int, height: int) -> "Lens":
        """The room seen from straight above, whole, with the back wall at the top of the picture: for checking where
        things and people stand. Its rays start over the ceiling, which isn't drawn from outside."""
        room = set_.room
        margin = 0.3
        scale = max((room.width + 2 * margin) / width, (room.depth + 2 * margin) / height)
        middle = np.array([room.width / 2, room.depth / 2])
        x = middle[0] + ((np.arange(width) + 0.5) - width / 2) * scale
        y = middle[1] - ((np.arange(height) + 0.5) - height / 2) * scale
        top = room.height + 50
        origins = np.stack(np.broadcast_arrays(x[None, :], y[:, None], np.full((height, 1), top)), axis=-1)
        forward = np.array([0.0, 0.0, -1.0])
        directions = np.broadcast_to(forward, origins.shape)

        def project(points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
            px = (points[..., 0] - middle[0]) / scale + width / 2
            py = height / 2 - (points[..., 1] - middle[1]) / scale
            return np.stack([px, py], axis=-1), points[..., 2] < top

        return cls(width, height, origins.astype(float), directions, forward, project)

    @property
    def cosines(self) -> np.ndarray:
        """How far along the camera's direction each ray goes per metre, to tell a hit's depth from its distance."""
        return self.directions @ self.forward


@dataclass
class Frame:
    """What each pixel of a picture sees: how far along its ray the nearest surface is (inf for nothing), which part
    it's on (-1 for none), the surface's direction, its colour (RGB, 0 to 1), whether it's lit from inside or a
    picture (not shaded), what it is (the room, the set, or a person by number from 1), and the lens."""

    lens: Lens
    distance: np.ndarray
    part: np.ndarray
    normal: np.ndarray
    albedo: np.ndarray
    flat: np.ndarray
    owner: np.ndarray

    @property
    def hit(self) -> np.ndarray:
        return self.part >= 0

    @property
    def depth(self) -> np.ndarray:
        """How far in front of the camera each pixel's surface is, along the camera's direction."""
        return self.distance * self.lens.cosines


# What a pixel's surface belongs to.
ROOM, SET = -1, 0


@dataclass(frozen=True)
class Part:
    """A surface to draw: what it belongs to (ROOM, SET, or a person by number from 1), its colour, whether it's
    shaded, the corners of a box around it (to find the part of the picture it can cover), and how a ray hits it:
    the distance along the ray (inf for a miss), the surface's direction, and for a picture, its colour there."""

    owner: int
    colour: np.ndarray
    flat: bool
    corners: np.ndarray | None
    intersect: Callable[[np.ndarray, np.ndarray], tuple[np.ndarray, np.ndarray, np.ndarray | None]] = field(repr=False)
    id: int = field(default_factory=lambda: next(_ids))


def cast(parts: Sequence[Part], lens: Lens) -> Frame:
    """The frame the lens sees of the parts: each pixel's nearest surface."""
    height, width = lens.height, lens.width
    frame = Frame(
        lens=lens,
        distance=np.full((height, width), np.inf),
        part=np.full((height, width), -1, np.int64),
        normal=np.zeros((height, width, 3)),
        albedo=np.zeros((height, width, 3), np.float32),
        flat=np.zeros((height, width), bool),
        owner=np.zeros((height, width), np.int64),
    )
    for part in parts:
        box = _covers(part, lens)
        if box is None:
            continue
        top, bottom, left, right = box
        origins = lens.origins[top:bottom, left:right].reshape(-1, 3)
        directions = lens.directions[top:bottom, left:right].reshape(-1, 3)
        distance, normal, colour = part.intersect(origins, directions)
        shape = (bottom - top, right - left)
        distance = distance.reshape(shape)
        nearer = (distance > NEAR) & (distance < frame.distance[top:bottom, left:right])
        if not nearer.any():
            continue
        window = (slice(top, bottom), slice(left, right))
        frame.distance[window][nearer] = distance[nearer]
        frame.part[window][nearer] = part.id
        frame.normal[window][nearer] = normal.reshape(*shape, 3)[nearer]
        albedo = part.colour if colour is None else colour.reshape(*shape, 3)[nearer]
        frame.albedo[window][nearer] = albedo
        frame.flat[window][nearer] = part.flat
        frame.owner[window][nearer] = part.owner
    return frame


def nearest(*frames: Frame) -> Frame:
    """Frames of one lens laid together: each pixel shows the nearest of their surfaces."""
    first, *rest = frames
    out = Frame(first.lens, first.distance.copy(), first.part.copy(), first.normal.copy(), first.albedo.copy(),
                first.flat.copy(), first.owner.copy())
    for frame in rest:
        nearer = frame.distance < out.distance
        for name in ("distance", "part", "normal", "albedo", "flat", "owner"):
            getattr(out, name)[nearer] = getattr(frame, name)[nearer]
    return out


def picture(frame: Frame, background: tuple[int, int, int] = BACKGROUND) -> np.ndarray:
    """The frame as a picture (RGB, height by width by 3, uint8): shaded, with the set's edges drawn."""
    light = GROUND + (SKY - GROUND) * (frame.normal[..., 2] + 1) / 2
    light = light + SIDE * np.clip(frame.normal @ LIGHT, 0, None)
    shade = np.where(frame.flat, 1.0, light)[..., None]
    colour = np.clip(frame.albedo * shade, 0, 1)
    colour = _edges(frame, colour)
    out = np.where(frame.hit[..., None], colour, np.array(background, np.float32) / 255)
    return np.round(out * 255).astype(np.uint8)


def _edges(frame: Frame, colour: np.ndarray) -> np.ndarray:
    """The picture with a line where one of the set's surfaces meets another or turns a corner, on the nearer of the
    two pixels. People get none."""
    colour = colour.copy()
    limit = math.cos(math.radians(EDGE_DEGREES))
    drawn = frame.hit & (frame.owner <= SET)
    for axis in (0, 1):
        here = (slice(None, -1), slice(None)) if axis == 0 else (slice(None), slice(None, -1))
        there = (slice(1, None), slice(None)) if axis == 0 else (slice(None), slice(1, None))
        both = drawn[here] & drawn[there]
        turned = (frame.normal[here] * frame.normal[there]).sum(-1) < limit
        edge = both & ((frame.part[here] != frame.part[there]) | turned)
        near_here = frame.distance[here] <= frame.distance[there]
        room = (frame.owner[here] == ROOM) & (frame.owner[there] == ROOM)
        line = np.where(room[..., None], ROOM_EDGE_COLOUR, EDGE_COLOUR)
        colour[here][edge & near_here] = line[edge & near_here]
        colour[there][edge & ~near_here] = line[edge & ~near_here]
    return colour


def _covers(part: Part, lens: Lens) -> tuple[int, int, int, int] | None:
    """The rows and columns of the picture (top, bottom, left, right) the part can cover; None when none."""
    full = (0, lens.height, 0, lens.width)
    if part.corners is None:
        return full
    points, ahead = lens.project(part.corners)
    if not ahead.all():
        return full if ahead.any() or _around(part.corners, lens) else None
    left, top = np.floor(points.min(axis=0)).astype(int) - 2
    right, bottom = np.ceil(points.max(axis=0)).astype(int) + 2
    left, top = max(left, 0), max(top, 0)
    right, bottom = min(right, lens.width), min(bottom, lens.height)
    if left >= right or top >= bottom:
        return None
    return int(top), int(bottom), int(left), int(right)


def _around(corners: np.ndarray, lens: Lens) -> bool:
    """Whether a box whose corners are all behind the camera holds the camera, so it can still be seen."""
    origin = lens.origins[0, 0]
    return bool(np.all(corners.min(axis=0) <= origin) and np.all(origin <= corners.max(axis=0)))


def in_view(camera: Camera, aspect: float, points: np.ndarray) -> np.ndarray:
    """Which points (N by 3) a camera sees within its frame, at width over height aspect, whatever stands in front:
    cheap, without casting rays."""
    position = np.array(camera.position, float)
    forward = _unit(np.array(camera.look_at, float) - position)
    up_hint = np.array([0.0, 0.0, 1.0]) if abs(forward[2]) < 0.999 else np.array([0.0, 1.0, 0.0])
    right = _unit(np.cross(forward, up_hint))
    up = np.cross(right, forward)
    half_height = math.tan(math.radians(camera.vertical_fov) / 2)
    relative = points - position
    depth = relative @ forward
    safe = np.where(depth > NEAR, depth, 1.0)
    across, down = (relative @ right) / safe, (relative @ up) / safe
    return (depth > NEAR) & (np.abs(across) <= half_height * aspect) & (np.abs(down) <= half_height)


# The set


def set_parts(set_: Set, signs: Mapping[str, np.ndarray] | None = None, props: Sequence = ()) -> list[Part]:
    """The parts of the empty place: the room, its shapes, its signs (with their pictures by name, RGB; one without a
    picture is left out) and placed props (staging.PlacedProp)."""
    parts = [_room(set_)]
    for shape in set_.shapes:
        colour = _colour(shape.colour)
        maker = _box if shape.kind == "box" else _cylinder
        parts.append(maker(shape.center, shape.size, shape.turn, colour, SET, flat=shape.glow))
    for prop in props:
        parts.append(_box(prop.center, prop.size, prop.turn, _colour(prop.colour), SET))
    for sign in set_.signs:
        image = (signs or {}).get(sign.name)
        if image is not None:
            parts.append(_sign(set_, sign, image))
    return parts


def _room(set_: Set) -> Part:
    """The room's inside: walls, floor and ceiling, seen from within. A ray from outside sees the far side, so a
    camera just outside a wall sees through it, and one above sees the floor."""
    room = set_.room
    low, high = np.zeros(3), np.array([room.width, room.depth, room.height])
    floor, ceiling, walls = (_colour(each) for each in (set_.surfaces.floor, set_.surfaces.ceiling,
                                                          set_.surfaces.walls))

    def intersect(origins, directions):
        with np.errstate(divide="ignore", invalid="ignore"):
            safe = np.where(np.abs(directions) < 1e-12, 1e-12, directions)
            far = np.maximum((low - origins) / safe, (high - origins) / safe)
        axis = np.argmin(far, axis=1)
        distance = far[np.arange(len(far)), axis]
        normal = np.zeros_like(origins)
        normal[np.arange(len(far)), axis] = -np.sign(directions[np.arange(len(far)), axis])
        colour = np.where((axis == 2)[:, None], np.where((normal[:, 2] > 0)[:, None], floor, ceiling), walls)
        return distance, normal, colour.astype(np.float32)

    # The room's six faces are told apart by direction, so their corners get edge lines too.
    return Part(ROOM, walls, False, None, intersect)


def _box(center, size, turn, colour, owner, *, flat=False) -> Part:
    """A box by its centre and size (along x, along y, height), turned clockwise seen from above."""
    center = np.array(center, float)
    half = np.array(size, float) / 2
    rotation = _turn(turn)

    def intersect(origins, directions):
        local_origins = (origins - center) @ rotation
        local = directions @ rotation
        with np.errstate(divide="ignore", invalid="ignore"):
            safe = np.where(np.abs(local) < 1e-12, 1e-12, local)
            first, second = (-half - local_origins) / safe, (half - local_origins) / safe
        near, far = np.minimum(first, second), np.maximum(first, second)
        axis = np.argmax(near, axis=1)
        entry = near[np.arange(len(near)), axis]
        leave = far.min(axis=1)
        distance = np.where((leave >= entry) & (entry > NEAR), entry, np.inf)
        normal = np.zeros_like(local)
        normal[np.arange(len(near)), axis] = -np.sign(local[np.arange(len(near)), axis])
        return distance, normal @ rotation.T, None

    return Part(owner, colour, flat, _corners(center, half, rotation), intersect)


def _cylinder(center, size, turn, colour, owner, *, flat=False) -> Part:
    """An upright cylinder by its centre, its diameter (size's first value) and height (its last)."""
    center = np.array(center, float)
    radius, half_height = size[0] / 2, size[2] / 2

    def intersect(origins, directions):
        relative = origins - center
        a = directions[:, 0] ** 2 + directions[:, 1] ** 2
        b = 2 * (relative[:, 0] * directions[:, 0] + relative[:, 1] * directions[:, 1])
        c = relative[:, 0] ** 2 + relative[:, 1] ** 2 - radius**2
        disc = b * b - 4 * a * c
        with np.errstate(divide="ignore", invalid="ignore"):
            side = (-b - np.sqrt(np.where(disc >= 0, disc, 0))) / (2 * np.where(a > 1e-12, a, 1e-12))
            z = relative[:, 2] + side * directions[:, 2]
            side = np.where((disc >= 0) & (a > 1e-12) & (np.abs(z) <= half_height) & (side > NEAR), side, np.inf)
            safe = np.where(np.abs(directions[:, 2]) < 1e-12, 1e-12, directions[:, 2])
            caps = []
            for level in (half_height, -half_height):
                t = (level - relative[:, 2]) / safe
                x, y = relative[:, 0] + t * directions[:, 0], relative[:, 1] + t * directions[:, 1]
                caps.append(np.where((x * x + y * y <= radius**2) & (t > NEAR), t, np.inf))
        distance = np.minimum(side, np.minimum(*caps))
        point = relative + np.where(np.isfinite(distance), distance, 0)[:, None] * directions
        normal = np.where(
            (distance == side)[:, None],
            np.stack([point[:, 0], point[:, 1], np.zeros(len(point))], axis=1) / radius,
            np.stack([np.zeros(len(point)), np.zeros(len(point)), np.sign(point[:, 2])], axis=1),
        )
        return distance, np.nan_to_num(normal), None

    half = np.array([radius, radius, half_height])
    return Part(owner, colour, flat, _corners(center, half, np.eye(3)), intersect)


def _sign(set_: Set, sign: Sign, image: np.ndarray) -> Part:
    """A picture on a wall, facing into the room, the right way round from inside it."""
    room = set_.room
    x, y, z = sign.at
    # Each wall's direction into the room, and the picture's left-to-right direction seen from inside.
    walls = {
        "left": ((SIGN_OFFSET, y, z), (1, 0, 0), (0, 1, 0)),
        "right": ((room.width - SIGN_OFFSET, y, z), (-1, 0, 0), (0, -1, 0)),
        "back": ((x, room.depth - SIGN_OFFSET, z), (0, -1, 0), (1, 0, 0)),
        "front": ((x, SIGN_OFFSET, z), (0, 1, 0), (-1, 0, 0)),
    }
    middle, inward, across = (np.array(each, float) for each in walls[sign.wall])
    up = np.array([0.0, 0.0, 1.0])
    half_width, half_height = sign.size[0] / 2, sign.size[1] / 2
    pixels = image.astype(np.float32) / 255
    rows, columns = pixels.shape[:2]

    def intersect(origins, directions):
        facing = directions @ inward
        with np.errstate(divide="ignore", invalid="ignore"):
            distance = ((middle - origins) @ inward) / np.where(np.abs(facing) < 1e-12, -1e-12, facing)
        point = origins + distance[:, None] * directions - middle
        u, v = point @ across / half_width, point @ up / half_height
        seen = (facing < 0) & (distance > NEAR) & (np.abs(u) <= 1) & (np.abs(v) <= 1)
        column = np.clip(((u + 1) / 2 * columns).astype(int), 0, columns - 1)
        row = np.clip(((1 - v) / 2 * rows).astype(int), 0, rows - 1)
        brightness = 1.0 if sign.glow else SIGN_BRIGHTNESS
        colour = pixels[row, column] * brightness
        normal = np.broadcast_to(inward, origins.shape)
        return np.where(seen, distance, np.inf), normal, colour

    half = np.abs(across) * half_width + up * half_height + np.abs(inward) * 0.01
    return Part(SET, np.zeros(3, np.float32), True, _corners(middle, half, np.eye(3)), intersect)


# People


@dataclass(frozen=True)
class Figure:
    """A person as a plain figure: who it is (a character ID, or an extra's name), where they are, and its colour."""

    key: str
    placement: Placement
    colour: str


def figure_parts(figure: Figure, owner: int = 1) -> list[Part]:
    """A plain adult in its spot, facing its way, standing or sitting on its seat: limbs as capsules, the head as an
    ellipsoid, and a nose and forearms reaching forward to show which way it faces."""
    placement, colour = figure.placement, _colour(figure.colour)
    facing = math.radians(placement.facing)
    forward = np.array([math.sin(facing), math.cos(facing), 0.0])
    right = np.array([math.cos(facing), -math.sin(facing), 0.0])
    up = np.array([0.0, 0.0, 1.0])
    base = np.array([placement.position[0], placement.position[1], 0.0])

    def at(across, ahead, height):
        return base + across * right + ahead * forward + height * up

    sitting = placement.pose == "sitting"
    hip = placement.seat_height + 0.09 if sitting else 0.9
    shoulder = hip + 0.5
    parts = [
        _capsule(at(0, 0, hip + 0.06), at(0, 0, shoulder - 0.08), 0.155, colour, owner),
        _capsule(at(-0.15, 0, shoulder - 0.03), at(0.15, 0, shoulder - 0.03), 0.075, colour, owner),
        _capsule(at(0, 0, shoulder), at(0, 0, shoulder + 0.1), 0.055, colour, owner),
        _ellipsoid(at(0, 0.01, shoulder + 0.23), (right, forward, up), (0.101, 0.115, 0.132), colour, owner),
        _capsule(at(0, 0.11, shoulder + 0.22), at(0, 0.15, shoulder + 0.22), 0.025, colour, owner),
    ]
    for side in (-1, 1):
        elbow = at(side * 0.25, 0.08 if sitting else 0, shoulder - 0.31)
        hand = (at(side * 0.13, 0.33, max(shoulder - 0.27, 0.8)) if sitting
                else at(side * 0.24, 0.06, shoulder - 0.56))
        parts += [
            _capsule(at(side * 0.22, 0, shoulder - 0.05), elbow, 0.045, colour, owner),
            _capsule(elbow, hand, 0.04, colour, owner),
        ]
        if sitting:
            knee = at(side * 0.12, 0.45, hip - 0.01)
            parts += [
                _capsule(at(side * 0.1, 0, hip), knee, 0.07, colour, owner),
                _capsule(knee, at(side * 0.12, 0.42, max(hip - 0.46, 0.05)), 0.055, colour, owner),
            ]
        else:
            parts.append(_capsule(at(side * 0.1, 0, hip), at(side * 0.11, 0, 0.06), 0.075, colour, owner))
    return parts


def figure_middle(placement: Placement) -> np.ndarray:
    """A point in the middle of a person's body, for how far they are from a camera."""
    return np.array([placement.position[0], placement.position[1], 0.7])


def _capsule(start, end, radius, colour, owner) -> Part:
    """A rounded rod from start to end."""
    start, end = np.array(start, float), np.array(end, float)
    axis = end - start
    length2 = float(axis @ axis)

    def intersect(origins, directions):
        oa = origins - start
        bard, baoa, rdoa = directions @ axis, oa @ axis, (directions * oa).sum(1)
        oaoa = (oa * oa).sum(1)
        a = length2 - bard * bard
        b = length2 * rdoa - baoa * bard
        c = length2 * oaoa - baoa * baoa - radius * radius * length2
        h = b * b - a * c
        distance = np.full(len(origins), np.inf)
        with np.errstate(divide="ignore", invalid="ignore"):
            body = (-b - np.sqrt(np.where(h >= 0, h, 0))) / np.where(np.abs(a) > 1e-12, a, 1e-12)
            y = baoa + body * bard
            on_body = (h >= 0) & (np.abs(a) > 1e-12) & (y > 0) & (y < length2)
            distance = np.where(on_body, body, distance)
            # The rounded ends.
            for centre in (start, end):
                oc = origins - centre
                bb = (directions * oc).sum(1)
                cc = (oc * oc).sum(1) - radius * radius
                hh = bb * bb - cc
                cap = -bb - np.sqrt(np.where(hh >= 0, hh, 0))
                distance = np.where((hh >= 0) & (cap > NEAR) & (cap < distance), cap, distance)
        point = origins + np.where(np.isfinite(distance), distance, 0)[:, None] * directions
        along = np.clip(((point - start) @ axis) / max(length2, 1e-12), 0, 1)
        normal = (point - start - along[:, None] * axis) / radius
        return np.where(distance > NEAR, distance, np.inf), normal, None

    low, high = np.minimum(start, end) - radius, np.maximum(start, end) + radius
    return Part(owner, colour, False, _corners((low + high) / 2, (high - low) / 2, np.eye(3)), intersect)


def _ellipsoid(center, axes, radii, colour, owner) -> Part:
    """An ellipsoid by its centre, its three axes (unit vectors) and its radius along each."""
    center = np.array(center, float)
    basis = np.array(axes, float)
    radii = np.array(radii, float)

    def intersect(origins, directions):
        local_origins = ((origins - center) @ basis.T) / radii
        local = (directions @ basis.T) / radii
        a = (local * local).sum(1)
        b = (local_origins * local).sum(1)
        c = (local_origins * local_origins).sum(1) - 1
        h = b * b - a * c
        distance = (-b - np.sqrt(np.where(h >= 0, h, 0))) / a
        distance = np.where((h >= 0) & (distance > NEAR), distance, np.inf)
        point = local_origins + np.where(np.isfinite(distance), distance, 0)[:, None] * local
        normal = (point / radii) @ basis
        normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-12)
        return distance, normal, None

    reach = np.abs(basis.T) @ radii
    return Part(owner, colour, False, _corners(center, reach, np.eye(3)), intersect)


# Helpers


def _turn(degrees: float) -> np.ndarray:
    """The rotation (columns: the turned x, y and z axes) of a turn clockwise seen from above."""
    angle = math.radians(degrees)
    cos, sin = math.cos(angle), math.sin(angle)
    return np.array([[cos, sin, 0.0], [-sin, cos, 0.0], [0.0, 0.0, 1.0]])


def _corners(center: np.ndarray, half: np.ndarray, rotation: np.ndarray) -> np.ndarray:
    signs = np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)], float)
    return center + (signs * half) @ rotation.T


def _unit(vector: np.ndarray) -> np.ndarray:
    return vector / np.linalg.norm(vector)


def _colour(hex_colour: str) -> np.ndarray:
    value = hex_colour.lstrip("#")
    return np.array([int(value[index:index + 2], 16) for index in (0, 2, 4)], np.float32) / 255
