import type { Point, SetPart, Spot, StagingCamera, StagingParts, WallPicture } from "./api";

/*
 * A plan, on which a staged shot's camera, people and props are moved by hand, and the furniture of a set (set.ts): the
 * floor of a location's set from above, the back wall at the top, with a little past the walls so what stands at one can
 * be taken hold of. Places in the set are in metres, x to the right and y from the entrance to the back wall
 * (server/production/staging.py); on the plan they're in metres too, from its top left, or in pixels of the plan as it's
 * shown.
 */

/** How far past the walls the plan shows. */
export const MARGIN = 0.3;
/** How near a wall, the floor or the ceiling a camera is taken: one in a wall's surface sees nothing on that side. */
export const OFF_WALL = 0.05;
/** How near the point it looks at a camera comes; the API refuses one that's at it. */
const APART = 0.1;
/** What has its underside higher than this hangs over people's heads. */
const OVERHEAD = 2;
/** What has its underside higher than this is passed under, by what isn't as high itself: a lamp or a shelf over a table. */
const OVER_TABLES = 1.2;
/** How far something new is put from the furniture, and from the walls, in metres. */
const FROM_THINGS = 0.25;
const FROM_WALLS = 0.3;
/** What's no higher than this isn't in the way: a rug, a step. */
const LOW = 0.1;
/** How close spots are looked at for room, in metres, and how many of them along a wall at most. */
const EVERY = 0.1;
const MOST = 60;

/** A set's room: its width, depth and height. */
export type Room = StagingParts["room"]["size"];

/** The plan's width and height, in metres. */
export function planSize([width, depth]: Room): [number, number] {
  return [width + 2 * MARGIN, depth + 2 * MARGIN];
}

/** Where a spot on the floor is on the plan. */
export function onPlan([, depth]: Room, [x, y]: readonly number[]): [number, number] {
  return [x + MARGIN, depth + MARGIN - y];
}

/** Which spot on the floor a place on the plan is, in metres. */
export function offPlan([, depth]: Room, [x, y]: readonly number[]): Spot {
  return [x - MARGIN, depth + MARGIN - y];
}

/** How far a drag goes in the set, to the right and to the back, from fractions of the plan's width and height. */
export function dragged(room: Room, across: number, down: number): [number, number] {
  const [width, height] = planSize(room);
  return [across * width, -down * height];
}

/** Something in the set that stands or hangs in it, rather than a picture on a wall. */
export type Shape = Exclude<SetPart, WallPicture>;

/** Something in the set as the plan shows it: its outline on the floor, whether it hangs overhead, and which prop it is. */
export type Footprint = {
  name: string;
  kind: "box" | "cylinder";
  center: Spot;
  // Its width and depth before it's turned; a cylinder's are both its diameter.
  size: [number, number];
  // Degrees clockwise.
  turn: number;
  colour: string;
  hangs: boolean;
  // By ID, for one a staging placed.
  prop: string | null;
};

/** What's in the set itself, without the props a staging placed there. */
export const ofSet = (parts: SetPart[]) => parts.filter((part) => part.kind !== "box" || part.prop === null);

/** The set's shapes and placed props on the plan, the lowest first, so what's on top of something is drawn over it. */
export function footprints(parts: SetPart[]): Footprint[] {
  const shapes = parts.flatMap((part) => (part.kind === "picture" ? [] : [{ footprint: footprintOf(part), top: topOf(part) }]));
  return shapes.sort((one, other) => one.top - other.top).map(({ footprint }) => footprint);
}

/** A shape's outline on the floor. */
export function footprintOf(part: Shape): Footprint {
  const [x, y] = part.center;
  const size: [number, number] = part.kind === "box" ? [part.size[0], part.size[1]] : [part.radius * 2, part.radius * 2];
  const turn = part.kind === "box" ? part.turn : 0;
  const { name, kind, colour } = part;
  const hangs = undersideOf(part) > OVERHEAD;
  return { name, kind, center: [x, y], size, turn, colour, hangs, prop: part.kind === "box" ? part.prop : null };
}

/** How high the top of a shape is. */
export const topOf = (part: Shape) => part.center[2] + heightOf(part) / 2;

/** How high the underside of a shape is. */
export const undersideOf = (part: Shape) => part.center[2] - heightOf(part) / 2;

const heightOf = (part: Shape) => (part.kind === "box" ? part.size[2] : part.height);

/** To a tenth of a millimetre, so that halving a height and adding it again says the same. */
export const toTenths = (length: number) => Math.round(length * 1e4) / 1e4;

/** Whether a shape, turned as it is, is over or under a spot on the floor. */
export const covers = (shape: Outline, spot: Spot) => beyond(shape, spot) === 0;

/**
 * What something would stand on at a spot on the floor: of these, the shape with the highest top there that has room over
 * it for that, under the ceiling, or null for the floor. under: how high its underside is now; height: its own. What hangs
 * overhead isn't stood on, nor what it passes under.
 */
export function supportAt(parts: SetPart[], spot: Spot, under: number, height: number, ceiling: number): Shape | null {
  let highest: Shape | null = null;
  for (const part of parts) {
    if (part.kind === "picture") continue;
    const shape = footprintOf(part);
    const over = undersideOf(part) > Math.max(OVER_TABLES, under + height);
    if (shape.hangs || over || !covers(shape, spot) || toTenths(topOf(part) + height) > ceiling) continue;
    if (!highest || topOf(part) > topOf(highest)) highest = part;
  }
  return highest;
}

/**
 * Where something new is put: the spot nearest the middle of the room that's off what stands in it (parts), and free by
 * what else there is to keep clear of. Where there's none, it's the middle.
 */
export function roomySpot([width, depth]: Room, parts: SetPart[], free: (spot: Spot) => boolean = () => true): Spot {
  const things = parts.flatMap((part) => {
    if (part.kind === "picture" || topOf(part) <= LOW) return [];
    const shape = footprintOf(part);
    return shape.hangs ? [] : [shape];
  });
  /** The places along a side of the room. */
  const along = (size: number) => {
    const step = Math.max(EVERY, size / MOST);
    const steps = Math.max(Math.floor((size / 2 - FROM_WALLS) / step), 0);
    return Array.from({ length: 2 * steps + 1 }, (_, place) => inside(size / 2 + (place - steps) * step, size));
  };
  const middle: Spot = [inside(width / 2, width), inside(depth / 2, depth)];
  const away = ([x, y]: Spot) => Math.hypot(x - middle[0], y - middle[1]);
  const spots = along(width).flatMap((x) => along(depth).map((y): Spot => [x, y]));
  const clear = (spot: Spot) => free(spot) && things.every((shape) => beyond(shape, spot) >= FROM_THINGS);
  return spots.sort((one, other) => away(one) - away(other)).find(clear) ?? middle;
}

/** What a shape's outline is, whatever else the plan has of it. */
export type Outline = Pick<Footprint, "kind" | "center" | "size" | "turn">;

/** How far a spot on the floor is from a shape's outline, turned as it is; 0 over or under it. */
export function beyond({ kind, center, size: [across, deep], turn }: Outline, [x, y]: Spot): number {
  const [dx, dy] = [x - center[0], y - center[1]];
  if (kind === "cylinder") return Math.max(Math.hypot(dx, dy) - across / 2, 0);
  // Turned back with the shape, which is turned clockwise.
  const angle = (turn * Math.PI) / 180;
  const [along, ahead] = [dx * Math.cos(angle) - dy * Math.sin(angle), dx * Math.sin(angle) + dy * Math.cos(angle)];
  return Math.hypot(Math.max(Math.abs(along) - across / 2, 0), Math.max(Math.abs(ahead) - deep / 2, 0));
}

// The camera

/**
 * The same camera looking at a point inside the room, for one that looks at a point past a wall: a nearer one on the
 * same line gives the same picture, and it can be taken hold of.
 */
export function settled(camera: StagingCamera, room: Room): StagingCamera {
  const reach = Math.min(
    ...room.map((size, axis) => {
      const [from, to] = [camera.position[axis], camera.look_at[axis]];
      return to > size ? (size - from) / (to - from) : to < 0 ? from / (from - to) : 1;
    }),
  );
  // One that's outside the room itself, by no more than the API lets it, has no such point.
  if (reach >= 1 || reach <= 0) return camera;
  const look_at = camera.position.map((from, axis) => from + reach * (camera.look_at[axis] - from)) as Point;
  return apart({ ...camera, look_at }) ?? camera;
}

/** The camera moved over the floor, looking at the same point, just inside the walls; null where it can't be. */
export function cameraMoved(camera: StagingCamera, [dx, dy]: [number, number], room: Room): StagingCamera | null {
  const [x, y, z] = camera.position;
  return apart({ ...camera, position: [inside(x + dx, room[0], OFF_WALL), inside(y + dy, room[1], OFF_WALL), z] });
}

/** The point the camera looks at moved over the floor, inside the walls; null where it can't be. */
export function lookMoved(camera: StagingCamera, [dx, dy]: [number, number], room: Room): StagingCamera | null {
  const [x, y, z] = camera.look_at;
  return apart({ ...camera, look_at: [inside(x + dx, room[0]), inside(y + dy, room[1]), z] });
}

/** The camera with its own height, or that of the point it looks at, set; null where it can't be. */
export function heightSet(camera: StagingCamera, end: "position" | "look_at", height: number): StagingCamera | null {
  const [x, y] = camera[end];
  return apart({ ...camera, [end]: [x, y, height] });
}

/** A place along one side of the room, off its walls by so much, to the centimetre. */
export function inside(place: number, size: number, off = 0): number {
  return Math.round(Math.min(Math.max(place, off), Math.max(size - off, off)) * 100) / 100;
}

function apart(camera: StagingCamera): StagingCamera | null {
  const [from, to] = [camera.position, camera.look_at];
  return Math.hypot(...from.map((each, axis) => to[axis] - each)) < APART ? null : camera;
}

/**
 * What a camera sees on the plan, as a triangle from it that reaches so many metres ahead: its sides go through the
 * middle of the picture's left and right edges. aspect: the picture's width over its height. null for one that looks
 * straight up or down, as Lens.through in server/production/render.py tells them.
 */
export function sight(camera: StagingCamera, aspect: number, reach: number): [Spot, Spot, Spot] | null {
  const [x, y, z] = camera.position;
  const [dx, dy] = [camera.look_at[0] - x, camera.look_at[1] - y];
  const level = Math.hypot(dx, dy);
  const distance = Math.hypot(level, camera.look_at[2] - z);
  if (Math.abs(camera.look_at[2] - z) >= 0.999 * distance) return null;
  const ahead = [dx / level, dy / level];
  // How far to each side it sees for each metre ahead over the floor: looking up or down, that metre is a shorter way
  // ahead than along where it looks.
  const side = (Math.tan((camera.vertical_fov * Math.PI) / 360) * aspect * distance) / level;
  const edge = (to: number): Spot => [
    x + reach * (ahead[0] + to * side * ahead[1]),
    y + reach * (ahead[1] - to * side * ahead[0]),
  ];
  return [[x, y], edge(-1), edge(1)];
}

// What lies over each other on the plan, in its pixels

/** The size of a handle, which a finger can take hold of. */
export const HANDLE = 44;

/**
 * What's moved on the plan besides the camera: a character in the shot, an extra or a placed prop. key tells it from the
 * others ("person/mara", "extra/0", "prop/0"); at is its spot on the floor, and turn the way it faces, in degrees
 * clockwise from the back wall, or null for what's the same whichever way. size is a prop's width and depth before it's
 * turned, or those of a piece of a set, and null for someone.
 */
export type Thing = { key: string; name: string; at: Spot; turn: number | null; colour: string; size: [number, number] | null };

/** Where a handle is shown on a plan of this size: at its place, or as near as leaves all of it on the plan. */
export function handleAt(place: readonly number[], size: [number, number]): [number, number] {
  const kept = (axis: number) => Math.min(Math.max(place[axis], HANDLE / 2), Math.max(size[axis] - HANDLE / 2, HANDLE / 2));
  return [kept(0), kept(1)];
}

/**
 * Where a pair of handles is shown on a plan of this size, such as a camera's and that of the point it looks at: at
 * their two places, unless that puts one over the other. Then they're moved apart along the line between them, so both
 * can be taken hold of. They stay on the plan whole.
 */
export function handlesAt(
  one: [number, number],
  other: [number, number],
  size: [number, number],
): [[number, number], [number, number]] {
  const [from, to] = [handleAt(one, size), handleAt(other, size)];
  const between = Math.hypot(to[0] - from[0], to[1] - from[1]);
  if (between >= HANDLE) return [from, to];
  // The first right over the other, as a camera over the point it looks at, is shown below it.
  const way = Math.hypot(other[0] - one[0], other[1] - one[1]);
  const [ux, uy] = way < 0.5 ? [0, -1] : [(other[0] - one[0]) / way, (other[1] - one[1]) / way];
  const middle = [(from[0] + to[0]) / 2, (from[1] + to[1]) / 2];
  // Moved together, so the pair stays apart at an edge.
  const reach = [Math.abs(ux), Math.abs(uy)].map((each) => (each * HANDLE) / 2 + HANDLE / 2);
  const [x, y] = middle.map((each, axis) => Math.min(Math.max(each, reach[axis]), Math.max(size[axis] - reach[axis], reach[axis])));
  const half = HANDLE / 2;
  return [[x - ux * half, y - uy * half], [x + ux * half, y + uy * half]];
}

/** Which way one place on the plan is from another, in degrees clockwise from the back wall, which is up. */
export function headingTo(from: readonly number[], to: readonly number[]): number {
  return ((Math.atan2(to[0] - from[0], from[1] - to[1]) * 180) / Math.PI + 360) % 360;
}

/**
 * How far, at most, a press on something drawn is taken to be from its place, in pixels: what's beside it is farther, yet
 * someone who stands on a large prop is nearer, and can still be meant.
 */
const ON_IT = 12;

/**
 * What a press on the plan is on: the nearest of these places a finger can mean, or null. beyond is how far the press
 * is from the outline of what's drawn there, which can be larger than a finger; without it, only the place counts. When
 * that's of what's chosen already, it's the next nearest of something else, if there's one: so of two that lie over
 * each other, pressing again gets to the other.
 */
export function pressedAt<T extends { key: string; at: readonly number[]; beyond?: number }>(
  press: readonly number[],
  places: T[],
  chosen: string,
): T | null {
  const away = ({ at, beyond = Infinity }: T) => Math.min(Math.hypot(at[0] - press[0], at[1] - press[1]), ON_IT + beyond);
  const near = places.filter((each) => away(each) <= HANDLE / 2).sort((one, other) => away(one) - away(other));
  if (!near.length) return null;
  return (near[0].key === chosen && near.find((each) => each.key !== chosen)) || near[0];
}

/** A rectangle on the plan by its middle: x, y, width and height. */
export type Area = [number, number, number, number];

/** A name to show on the plan: at the first of these places it fits (its middle), or not at all. */
export type Name = { key: string; text: string; at: [number, number][] };

/** About how large a name is shown (.name in staging.module.css), with some room around it. */
const LETTER = 6.4;
const NAME_HEIGHT = 18;
const LONGEST_NAME = 120;

export function nameWidth(text: string): number {
  return Math.min(text.length * LETTER + 10, LONGEST_NAME);
}

/**
 * Where names are shown on a plan of this size, by key: those that come first have the first choice, and none goes over
 * another or over what's taken already.
 */
export function namesAt(names: Name[], taken: Area[], [width, height]: [number, number]): Map<string, [number, number]> {
  const areas = [...taken];
  const shown = new Map<string, [number, number]>();
  for (const { key, text, at } of names) {
    const wide = nameWidth(text);
    for (const [x, y] of at) {
      // Along the plan's side rather than past it.
      const spot: [number, number] = [Math.min(Math.max(x, wide / 2), Math.max(width - wide / 2, wide / 2)), y];
      const area: Area = [...spot, wide, NAME_HEIGHT];
      if (y < NAME_HEIGHT / 2 || y > height - NAME_HEIGHT / 2 || areas.some((each) => overlap(each, area))) continue;
      areas.push(area);
      shown.set(key, spot);
      break;
    }
  }
  return shown;
}

function overlap(one: Area, other: Area): boolean {
  return Math.abs(one[0] - other[0]) * 2 < one[2] + other[2] && Math.abs(one[1] - other[1]) * 2 < one[3] + other[3];
}
