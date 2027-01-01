import type {
  LocationParts,
  LocationSet,
  Point,
  ProjectRules,
  SetPart,
  SetShape,
  SetSign,
  Spot,
  WallPicture,
} from "./api";
import {
  beyond,
  covers,
  footprintOf,
  inside,
  roomySpot,
  supportAt,
  topOf,
  toTenths,
  undersideOf,
  type Footprint,
  type Outline,
  type Room,
  type Shape,
} from "./staging";

/*
 * A location's set, changed by hand on the plan of its floor (src/lib/staging.ts) and in its room (stage-room.ts): its
 * furniture, the signs on its walls, and the room itself. Of the furniture, the set's record has only boxes and upright
 * cylinders, in a list: that four of them are a table, and a fifth stands on it, is worked out here from where they are.
 * Shapes are told apart by their place in the list, which is kept, since it's in the plans of the pictures drawn of the
 * set.
 */

/** How far apart two shapes can be, in metres, and still stand on or touch each other: models round to centimetres. */
const TOUCH = 0.03;
/** How far a leg can stick out from under what stands on it, in metres. */
const SPILL = 0.01;
/** What's no higher than this counts as the floor, such as a rug: what stands there doesn't go along with it. */
const FLAT = 0.05;
/** The largest foot, such as a bar stool's, in metres: what's wider and as flat is a rug. */
const FOOT = 0.6;
/** The smallest a shape is made, in metres. */
const SMALLEST = 0.01;
/** How far from a thing its copy is put, in metres. */
const BESIDE = 0.1;
/** What's all within this of a wall is part of it, such as a window or a door, in metres. */
const IN_WALL = 0.08;
/** How much two lengths that come to the same can differ as they're worked out. */
const SAME = 1e-6;
/** A length that's been worked out, as it would be written: one that comes back to what it was is the very same number. */
const asWritten = (length: number) => Math.round(length * 1e9) / 1e9;
/** How many points round a cylinder say where it reaches. */
const ROUND = 12;
/** How near a wall, or the ceiling, something is that's at it, in metres: it goes along as the room is made another size. */
const AT_WALL = 0.05;
/** How far from a wall what's under something that reaches it, such as a worktop's leg, is still at its end, in metres. */
const BY_END = 0.5;
/** How far through its wall something at it can be, in metres, as a model may write it. */
const THROUGH = 0.1;
/** How thick a sign's outline is on the plan, in metres. */
const THIN = 0.06;
/**
 * The sides of a set that each wall's signs go by: along is the one the wall runs along, off the one it stands at the end
 * of (0 from left to right, 1 from the entrance to the back), and far whether that's the far end.
 */
const WALLS = {
  left: { along: 1, off: 0, far: false },
  right: { along: 1, off: 0, far: true },
  front: { along: 0, off: 1, far: false },
  back: { along: 0, off: 1, far: true },
} as const;

/** A shape that's changed by hand (lead), and those that go along with it, by their places in the set's list. */
export type Group = { lead: number; with: number[] };
const inGroup = ({ lead, with: along }: Group, index: number) => index === lead || along.includes(index);

/** The room's width, depth and height, as the plan takes them. */
export const roomOf = ({ room }: LocationSet): Room => [room.width, room.depth, room.height];

/** The room as it's drawn. */
export const roomPartOf = (set: LocationSet): LocationParts["room"] => ({ size: roomOf(set), ...set.surfaces });

/**
 * The set as it's drawn: the record's shapes, and its signs, each as the page opened with it (opened) but for what's been
 * changed. One that isn't drawn there, since its image isn't made, isn't here either. brightness: as in the API's rules.
 */
export function partsOf(set: LocationSet, opened: LocationParts, brightness: [number, number]): SetPart[] {
  const pictures = new Map(opened.parts.flatMap((part) => (part.kind === "picture" ? [[part.name, part] as const] : [])));
  const signs = set.signs.flatMap((sign): WallPicture[] => {
    const picture = pictures.get(sign.name);
    if (!picture) return [];
    const { off, far } = WALLS[sign.wall];
    // As far off its wall as it was, wherever that is now.
    const center: Point = [...sign.at];
    center[off] = picture.center[off] + (far ? roomOf(set)[off] - opened.room.size[off] : 0);
    return [{ ...picture, center, size: sign.size, brightness: brightness[sign.glow ? 1 : 0] }];
  });
  return [...set.shapes.map(partOf), ...signs];
}

/** A shape as it's drawn: of a record's fields, those that a box has, or a cylinder. */
function partOf({ kind, name, size, center, turn, colour, glow }: SetShape): Shape {
  return kind === "cylinder"
    ? { kind, name, center, radius: size[0] / 2, height: size[2], colour, glow }
    : { kind, name, center, size, turn, colour, glow, prop: null };
}

/** A shape's outline as the plan draws it. */
export const outlineOf = (shape: SetShape): Footprint => footprintOf(partOf(shape));

/** A sign's outline as the plan draws it, at its wall. */
export function signOutline(set: LocationSet, { name, wall, at, size }: SetSign): Footprint {
  const { along, off, far } = WALLS[wall];
  const center: Spot = [at[0], at[1]];
  center[off] = far ? roomOf(set)[off] : 0;
  return { ...{ name, kind: "box", center, size: [size[0], THIN], turn: along === 0 ? 0 : 90 }, colour: "", hangs: false, prop: null };
}

/** Each shape's name, with which one it is where there are more of that name: "bar stool, 3 of 6". */
export function namesOf(shapes: SetShape[]): string[] {
  const all = new Map<string, number>();
  for (const { name } of shapes) all.set(name, (all.get(name) ?? 0) + 1);
  const seen = new Map<string, number>();
  return shapes.map(({ name }) => {
    seen.set(name, (seen.get(name) ?? 0) + 1);
    return all.get(name) === 1 ? name : `${name}, ${seen.get(name)} of ${all.get(name)}`;
  });
}

// What's where

/**
 * What a press on the plan can be on, by place in the list: the shapes over or under the spot, the topmost first, and
 * then those no farther from it than reach (in metres), the nearest first. signs: the outlines of the signs, which come
 * after the shapes in the list, and under what stands before them.
 */
export function shapesAt(shapes: SetShape[], spot: Spot, reach: number, signs: Outline[] = []): number[] {
  return [
    ...shapes.map((shape) => ({ outline: footprintOf(partOf(shape)), top: topOf(partOf(shape)) })),
    ...signs.map((outline) => ({ outline, top: 0 })),
  ]
    .map(({ outline, top }, index) => ({ index, away: beyond(outline, spot), top }))
    .filter(({ away }) => away <= reach)
    .sort((one, other) => one.away - other.away || other.top - one.top || other.index - one.index)
    .map(({ index }) => index);
}

/** A shape with its outline on the floor, and how high it starts and ends. */
type Solid = Outline & { under: number; top: number; hangs: boolean };

function solidOf(shape: SetShape): Solid {
  const part = partOf(shape);
  return { ...footprintOf(part), under: undersideOf(part), top: topOf(part) };
}

/** Whether the underside of one is at the other's top. */
const rests = (one: Solid, other: Solid) => Math.abs(one.under - other.top) <= TOUCH + SAME;
const isFloor = ({ top }: Solid) => top <= FLAT;
/** Whether something lies flat under whatever's on it, unlike the foot of a stool. */
const isRug = (solid: Solid) => isFloor(solid) && Math.max(...solid.size) > FOOT;

/** Whether one stands on the other: with its middle over it. Nothing stands on what hangs overhead. */
const standsOn = (one: Solid, other: Solid) =>
  rests(one, other) && !isFloor(other) && !other.hangs && covers(other, one.center);

/** Whether something is a leg of what stands on it: its outline is within that one's, and smaller, unlike a stack's. */
const isLeg = (leg: Solid, top: Solid) => rests(top, leg) && !isFloor(leg) && within(leg, top) && !within(top, leg);

/** The legs of something, and what those stand on that's under it too, such as the plate a pole stands on. */
function legsOf(solids: Solid[], top: number): number[] {
  const found = new Set(solids.flatMap((each, index) => (index !== top && isLeg(each, solids[top]) ? [index] : [])));
  for (const leg of found) {
    solids.forEach((each, index) => {
      const holds = rests(solids[leg], each) && covers(each, solids[leg].center) && within(each, solids[top]);
      if (index !== top && holds) found.add(index);
    });
  }
  return [...found];
}

/** What's on something, directly or not, by place in the list: a cup on the radio on the table. */
function carriedBy(solids: Solid[], index: number): number[] {
  const found = new Set([index]);
  for (const here of found) {
    solids.forEach((each, other) => {
      // What stands on feet of its own has its middle over none of them.
      if (standsOn(each, solids[here]) || (here !== index && isLeg(solids[here], each))) found.add(other);
    });
  }
  found.delete(index);
  return [...found];
}

/** Whether something is in one of the room's walls. */
function isInWall(solid: Solid, [width, depth]: Room): boolean {
  const points = pointsOf(solid);
  const near = (from: (point: Spot) => number) => points.every((point) => from(point) <= IN_WALL + SAME);
  return near(([x]) => x) || near(([x]) => width - x) || near(([, y]) => y) || near(([, y]) => depth - y);
}

/**
 * What goes along when a shape is moved, by place in the list: what stands on it, and its legs, and what stands on or
 * under those in turn. So a cup and the legs go with a table's top, and the radio with the counter, but not the counter
 * with the radio, nor anything with a rug, nor a window in the wall behind with the counter under it.
 */
export function goesWith(shapes: SetShape[], index: number, room: Room): number[] {
  const solids = shapes.map(solidOf);
  const found = new Set([index]);
  for (const here of found) {
    for (const each of [...legsOf(solids, here), ...carriedBy(solids, here)]) {
      if (!isInWall(solids[each], room)) found.add(each);
    }
  }
  found.delete(index);
  return [...found].sort((one, other) => one - other);
}

function touch(one: Solid, other: Solid): boolean {
  if (Math.max(one.under - other.top, other.under - one.top) > TOUCH + SAME) return false;
  // Most are too far from each other whichever way they're turned, which is found at once.
  const [x, y] = [one.center[0] - other.center[0], one.center[1] - other.center[1]];
  const reach = (Math.hypot(...one.size) + Math.hypot(...other.size)) / 2;
  return Math.hypot(x, y) <= reach + TOUCH + SAME && apart(one, other) <= TOUCH + SAME;
}

/**
 * What only touches a shape, or what goes along with it, by place in the list: such as a bench's back, which may belong
 * to it, or the next booth's.
 */
export function touches(shapes: SetShape[], index: number, room: Room): number[] {
  const solids = shapes.map(solidOf);
  const own = [index, ...goesWith(shapes, index, room)];
  const touched = (each: Solid, other: number) => !own.includes(other) && own.some((here) => touch(solids[here], each));
  return solids.flatMap((each, other) => (touched(each, other) ? [other] : []));
}

/** The two ways a shape's outline runs, as it's turned: along its width, and along its depth. */
function waysOf({ turn }: Outline): [Spot, Spot] {
  const angle = (turn * Math.PI) / 180;
  const [cos, sin] = [Math.cos(angle), Math.sin(angle)];
  return [[cos, -sin], [sin, cos]];
}

/** Points round a shape's outline: a box's corners, and as many round a cylinder. */
function pointsOf(outline: Outline): Spot[] {
  const { kind, center: [x, y], size: [across, deep] } = outline;
  if (kind === "cylinder") {
    const angles = Array.from({ length: ROUND }, (_, place) => (place * 2 * Math.PI) / ROUND);
    return angles.map((angle) => [x + (across / 2) * Math.cos(angle), y + (across / 2) * Math.sin(angle)]);
  }
  const [along, ahead] = waysOf(outline);
  return [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([right, back]) => [
    x + (right * across * along[0] + back * deep * ahead[0]) / 2,
    y + (right * across * along[1] + back * deep * ahead[1]) / 2,
  ]);
}

/** Whether the outline of one lies within the other's. */
const within = (one: Outline, other: Outline) => pointsOf(one).every((point) => beyond(other, point) <= SPILL);

/** How far apart two outlines are on the floor, or a little less from corner to corner; 0 where they meet. */
function apart(one: Outline, other: Outline): number {
  if (one.kind === "cylinder") return Math.max(beyond(other, one.center) - one.size[0] / 2, 0);
  if (other.kind === "cylinder") return apart(other, one);
  const between: Spot = [other.center[0] - one.center[0], other.center[1] - one.center[1]];
  const on = (way: Spot, point: readonly number[]) => way[0] * point[0] + way[1] * point[1];
  const half = (outline: Outline, way: Spot) =>
    waysOf(outline).reduce((sum, own, side) => sum + (Math.abs(on(way, own)) * outline.size[side]) / 2, 0);
  const gaps = [...waysOf(one), ...waysOf(other)].map(
    (way) => Math.abs(on(way, between)) - half(one, way) - half(other, way),
  );
  return Math.max(0, ...gaps);
}

// Changes

const withShapes = (set: LocationSet, to: (shape: SetShape, index: number) => SetShape): LocationSet => ({
  ...set,
  shapes: set.shapes.map(to),
});

const shifted = (shape: SetShape, [dx, dy, dz]: Point): SetShape => {
  const [x, y, z] = shape.center;
  // What isn't moved along a side stays exactly where it was.
  const moved = (from: number, by: number) => (by === 0 ? from : toTenths(from + by));
  return { ...shape, center: [moved(x, dx), moved(y, dy), moved(z, dz)] };
};

/** A shape so much higher or lower, but not below the floor for that. */
const lifted = (shape: SetShape, [dx, dy, up]: Point): SetShape =>
  shifted(shape, [dx, dy, Math.max(up, Math.min(-solidOf(shape).under, 0))]);

/** What a group stands on: the lowest of its lead and the legs that go along with it. */
function footOf(solids: Solid[], { lead, with: along }: Group): Solid {
  const feet = legsOf(solids, lead).filter((each) => along.includes(each));
  return feet.reduce((one, other) => (solids[other].under < one.under ? solids[other] : one), solids[lead]);
}

/**
 * The set with a shape moved to a spot on the floor, and what goes along as far. Each one's middle stays in the room.
 * What stood on something stands on what's under it there too, or on the floor; what stood on the floor stays on it, so a
 * stool can go under a table, and so does what stays on the same platform; and what hung, or was fixed to a wall, keeps
 * its height.
 */
export function shapesMoved(set: LocationSet, { lead, with: along }: Group, to: Spot): LocationSet {
  const room = roomOf(set);
  const group = [lead, ...along];
  const { center } = set.shapes[lead];
  const [dx, dy] = [0, 1].map((axis) => {
    if (to[axis] === center[axis]) return 0;
    let by = inside(to[axis], room[axis]) - center[axis];
    for (const index of along) {
      const at = set.shapes[index].center[axis];
      // One that's outside the room already goes no farther out.
      by = Math.min(Math.max(by, Math.min(-at, 0)), Math.max(room[axis] - at, 0));
    }
    return by;
  });
  const by: Point = [dx, dy, settling(set, { lead, with: along }, [center[0] + dx, center[1] + dy])];
  return withShapes(set, (shape, index) => (group.includes(index) ? lifted(shape, by) : shape));
}

/** How far up or down a group goes as its lead comes over another spot (see shapesMoved). */
function settling(set: LocationSet, group: Group, spot: Spot): number {
  const solids = set.shapes.map(solidOf);
  const foot = footOf(solids, group);
  const others = set.shapes.filter((_, index) => !inGroup(group, index));
  const stands = (at: Spot) => others.some((each) => standsOn({ ...foot, center: at }, solidOf(each)));
  // On nothing, or on something as high there too, as on the floor: what's in the way is gone under, or into.
  if (!stands(foot.center) || stands(spot)) return 0;
  const next = supportAt(others.map(partOf), spot, foot.under, solids[group.lead].top - foot.under, set.room.height);
  return (next ? topOf(next) : 0) - foot.under;
}

/** The set with a shape turned, in degrees clockwise, and what goes along turned round its middle as far. */
export function shapesTurned(set: LocationSet, { lead, with: along }: Group, degrees: number): LocationSet {
  const { center, turn } = set.shapes[lead];
  const by = degrees - turn;
  if (by % 360 === 0) return set;
  const [[cos, minusSin], [sin]] = waysOf({ turn: by } as Outline);
  return withShapes(set, (shape, index) => {
    if (index !== lead && !along.includes(index)) return shape;
    const [dx, dy] = [shape.center[0] - center[0], shape.center[1] - center[1]];
    const at = shifted(shape, [dx * cos + dy * sin - dx, dx * minusSin + dy * cos - dy, 0]);
    return { ...at, turn: toTenths((((shape.turn + by) % 360) + 360) % 360) };
  });
}

/**
 * The set with a shape made another size, no larger than the room where it's changed. Its underside stays as high as it
 * is, and what goes along and stands on it goes up or down with its top.
 */
export function shapeSized(set: LocationSet, { lead, with: along }: Group, size: Point): LocationSet {
  const room = roomOf(set);
  const solids = set.shapes.map(solidOf);
  const { kind, size: before, center: [x, y] } = set.shapes[lead];
  const { under, top } = solids[lead];
  const carried = carriedBy(solids, lead).filter((each) => along.includes(each));
  const wide = Math.max(room[0], room[1]);
  // As high as leaves room for it, and for what stands on it, under the ceiling.
  const high = top - under + headroom([lead, ...carried].map((each) => solids[each]), room);
  const held = [wide, wide, high].map((most, axis) =>
    size[axis] === before[axis] ? before[axis] : toTenths(Math.min(Math.max(size[axis], SMALLEST), most)),
  ) as Point;
  // A cylinder is as deep as wide, and shown by its width: one that's as wide as it was stays as it was.
  if (kind === "cylinder") held[1] = held[0] === before[0] ? before[1] : held[0];
  const up = held[2] - before[2];
  const center: Point = up === 0 ? set.shapes[lead].center : [x, y, toTenths(under + held[2] / 2)];
  return withShapes(set, (shape, index) => {
    if (index === lead) return { ...shape, size: held, center };
    return carried.includes(index) && up !== 0 ? shifted(shape, [0, 0, up]) : shape;
  });
}

/**
 * The set with a shape so high over the floor by its underside, under the ceiling, and what goes along as much higher or
 * lower. Its legs that stand on something reach to it from there instead.
 */
export function shapesRaised(set: LocationSet, { lead, with: along }: Group, height: number): LocationSet {
  const room = roomOf(set);
  const solids = set.shapes.map(solidOf);
  const { under } = solids[lead];
  const legs = legsOf(solids, lead).filter((each) => along.includes(each));
  const stands = (leg: number) =>
    solids[leg].under <= FLAT || solids.some((each, index) => index !== leg && standsOn(solids[leg], each));
  // Legs that reach, and what those stand on, stay where they are.
  const reach = legs.filter((each) => isLeg(solids[each], solids[lead]) && stands(each));
  const stay = reach.length ? legs : [];
  const moved = [lead, ...along.filter((each) => !stay.includes(each))];
  const lowest = Math.max(-under, ...reach.map((each) => SMALLEST - (solids[each].top - solids[each].under)));
  const by = Math.min(Math.max(height - under, lowest), headroom(moved.map((each) => solids[each]), room));
  // As it was, rather than its legs worked out again to what may be a hair off.
  if (by === 0) return set;
  return withShapes(set, (shape, index) => {
    if (reach.includes(index)) {
      const { size: [across, deep, high], center: [x, y, z] } = shape;
      return { ...shape, size: [across, deep, toTenths(high + by)], center: [x, y, toTenths(z + by / 2)] };
    }
    if (!moved.includes(index)) return shape;
    return lifted(shape, [0, 0, by]);
  });
}

/** How much higher all of these can go before one is at the ceiling. */
const headroom = (solids: Solid[], room: Room) => Math.max(Math.min(...solids.map(({ top }) => room[2] - top)), 0);

/**
 * What a shape could be put on where it is, by its feet: what's under its middle, when they don't stand as high already,
 * with how high its top is; null for nothing but the floor.
 */
export function supportUnder(set: LocationSet, group: Group): { name: string; height: number } | null {
  const solids = set.shapes.map(solidOf);
  const [{ center, top }, { under }] = [solids[group.lead], footOf(solids, group)];
  const others = set.shapes.filter((_, index) => !inGroup(group, index)).map(partOf);
  const on = supportAt(others, center, under, top - under, set.room.height);
  if (!on || topOf(on) <= FLAT || Math.abs(topOf(on) - under) <= TOUCH + SAME) return null;
  return { name: on.name, height: toTenths(topOf(on)) };
}

/** The set with a shape and what goes along put so high, by its feet: a table whole, rather than on longer legs. */
export function shapesPut(set: LocationSet, group: Group, height: number): LocationSet {
  const up = height - footOf(set.shapes.map(solidOf), group).under;
  return withShapes(set, (shape, index) => (inGroup(group, index) ? lifted(shape, [0, 0, up]) : shape));
}

/** The set with a new shape at the end of its list, standing where there's room. */
export function shapeAdded(
  set: LocationSet,
  kind: SetShape["kind"],
  { size, colour }: ProjectRules["staging"]["new_shape"],
): LocationSet {
  const [x, y] = roomySpot(roomOf(set), set.shapes.map(partOf));
  const shape: SetShape = { name: kind, kind, size, center: [x, y, toTenths(size[2] / 2)], turn: 0, colour, glow: false };
  return { ...set, shapes: [...set.shapes, shape] };
}

/**
 * The set with a copy of a shape and of what goes along, at the end of its list, and which those are. They're as high as
 * what they're copied from, and beside it: on its right, or where they don't fit there, on its left, behind it or before
 * it.
 */
export function shapesCopied(set: LocationSet, { lead, with: along }: Group): { set: LocationSet; group: Group } {
  const room = roomOf(set);
  const copied = [lead, ...along].sort((one, other) => one - other);
  const points = copied.flatMap((index) => pointsOf(footprintOf(partOf(set.shapes[index]))));
  const reach = [0, 1].map((axis) => points.map((point) => point[axis]));
  const [across, deep] = reach.map((each) => toTenths(Math.max(...each) - Math.min(...each) + BESIDE));
  const ways: Spot[] = [[across, 0], [-across, 0], [0, deep], [0, -deep]];
  const fit = (spots: readonly (readonly number[])[]) => (way: Spot) =>
    spots.every((spot) => way.every((by, axis) => spot[axis] + by >= 0 && spot[axis] + by <= room[axis]));
  const middles = copied.map((index) => set.shapes[index].center);
  const [dx, dy] = ways.find(fit(points)) ?? ways.find(fit(middles)) ?? [0, 0];
  const copies = copied.map((index) => shifted(set.shapes[index], [dx, dy, 0]));
  const places = copied.map((_, place) => set.shapes.length + place);
  const own = places[copied.indexOf(lead)];
  return {
    set: { ...set, shapes: [...set.shapes, ...copies] },
    group: { lead: own, with: places.filter((each) => each !== own) },
  };
}

/** The set without a shape and what goes along, the rest in the order it was. */
export function shapesRemoved(set: LocationSet, { lead, with: along }: Group): LocationSet {
  return { ...set, shapes: set.shapes.filter((_, index) => index !== lead && !along.includes(index)) };
}

// The signs

/** Which sides of the room a sign's wall goes by. */
export const wallOf = ({ wall }: SetSign) => WALLS[wall];

/** The set with one of its signs changed. */
export const signChanged = (set: LocationSet, index: number, changes: Partial<SetSign>): LocationSet => ({
  ...set,
  signs: set.signs.map((sign, place) => (place === index ? { ...sign, ...changes } : sign)),
});

/** A middle so far along a side of a wall that what's so long stays between its ends, or in the middle of one it's too long for. */
const between = (middle: number, length: number, most: number) =>
  asWritten(length >= most ? most / 2 : Math.min(Math.max(middle, length / 2), most - length / 2));

/** The set with a sign's middle moved along its wall, to the centimetre, and up it, as far as the wall goes. */
export function signMoved(set: LocationSet, index: number, along: number, up: number): LocationSet {
  const { wall, at, size } = set.signs[index];
  const room = roomOf(set);
  const to: Point = [...at];
  ([[WALLS[wall].along, along, size[0]], [2, up, size[1]]] as const).forEach(([axis, middle, length]) => {
    // A side it isn't moved along stays exactly as it was.
    if (middle !== at[axis]) to[axis] = between(axis === 2 ? middle : Math.round(middle * 100) / 100, length, room[axis]);
  });
  return signChanged(set, index, { at: to });
}

/** The set without a sign. */
export const signRemoved = (set: LocationSet, index: number): LocationSet => ({ ...set, signs: set.signs.toSpliced(index, 1) });

// The room

/**
 * The set in a room of another size, measured from the corner at the left wall and the entrance, and from the floor. Pieces
 * that touch are one thing, and a thing moves whole: one at a wall that moves, or hanging from the ceiling, goes with it, and
 * any other stays, or comes in as far as it has to for a smaller room. What reaches from one wall to the other, or from the
 * floor to the ceiling, still does. most: the longest a side can be.
 */
export function roomSized(set: LocationSet, size: Point, most: number): LocationSet {
  return ([0, 1, 2] as const).reduce((now, axis) => sideSized(now, axis, size[axis], most), set);
}

/** The set with one side of its room (its width, depth or height) made another length (see roomSized). */
function sideSized(set: LocationSet, axis: 0 | 1 | 2, to: number, most: number): LocationSet {
  const before = roomOf(set)[axis];
  const length = to === before ? before : toTenths(Math.min(Math.max(to, SMALLEST), most));
  const by = length - before;
  if (by === 0) return set;
  const solids = set.shapes.map(solidOf);
  const ends = solids.map((solid): [number, number] => {
    if (axis === 2) return [solid.under, solid.top];
    const reach = pointsOf(solid).map((point) => point[axis]);
    return [Math.min(...reach), Math.max(...reach)];
  });
  // Whether each is at the wall that stays, or the floor; and at the one that moves, or the ceiling: up to it, a little
  // through it, or all in it, such as a door.
  const near = ends.map(([from]) => from <= AT_WALL + SAME);
  const inWall = ends.map(([from]) => from >= before - IN_WALL - SAME);
  const out = ends.map(([, end], index) => !inWall[index] && end > before + THROUGH + SAME);
  const far = ends.map(([, end], index) => inWall[index] || (!out[index] && end >= before - AT_WALL - SAME));
  // Which measure of a shape goes with the room's, for one that reaches from the one to the other. It holds nothing
  // together, and what's under it by one of its ends, as a worktop's leg, is at that wall.
  const sides = set.shapes.map((shape, index) => (near[index] && far[index] ? sideAlong(shape, axis) : null));
  solids.forEach((solid, index) => {
    if (!solids.some((each, top) => sides[top] !== null && rests(each, solid) && touch(each, solid))) return;
    const [from, end] = ends[index];
    near[index] ||= from <= BY_END;
    far[index] ||= before - end <= BY_END;
  });
  const links = linksOf(solids, (index) => sides[index] !== null || isRug(solids[index]), axis === 2);

  const shift = solids.map(() => 0);
  const seen = new Set<number>();
  solids.forEach((_, first) => {
    if (seen.has(first)) return;
    const thing = [...stepsFrom([first], links).keys()];
    thing.forEach((each) => seen.add(each));
    // One that sticks out through the wall isn't at it. Of one that's at both, each piece goes by what holds it the nearest.
    const [kept, taken] = [near, thing.some((each) => out[each]) ? [] : far].map((at) =>
      stepsFrom(thing.filter((each) => at[each]), links),
    );
    const goes = (each: number) => (taken.get(each) ?? Infinity) < (kept.get(each) ?? Infinity);
    for (const own of [thing.filter(goes), thing.filter((each) => !goes(each))]) {
      // How far each can go before its middle is outside, or farther out than it was.
      const spare = (each: number) => Math.max(length - set.shapes[each].center[axis], by);
      const wanted = goes(own[0]) ? by : Math.min(...own.map(spare), 0);
      // No farther than the other wall, or the floor; and then each piece that's outside all the same, by itself.
      const whole = Math.max(wanted, Math.min(-Math.min(...own.map((each) => ends[each][0])), 0));
      for (const each of own) {
        const least = axis === 2 ? Math.min(-ends[each][0] - whole, 0) : -Infinity;
        shift[each] = whole + Math.max(Math.min(spare(each) - whole, 0), least);
      }
    }
  });

  const shapes = set.shapes.map((shape, index) => {
    const side = sides[index];
    const [measures, center]: [Point, Point] = [[...shape.size], [...shape.center]];
    if (side !== null) {
      measures[side] = Math.max(asWritten(measures[side] + by), SMALLEST);
      shift[index] = (measures[side] - shape.size[side]) / 2;
    }
    center[axis] = asWritten(center[axis] + shift[index]);
    return shift[index] === 0 ? shape : { ...shape, size: measures, center };
  });
  const signs = signsSized(set.signs, axis, before, length);
  return { ...set, room: { ...set.room, [(["width", "depth", "height"] as const)[axis]]: length }, shapes, signs };
}

/** What's in touch with what, by its place, and how far that is: another step, or none for what holds or stands on another. */
type Links = [other: number, step: 0 | 1][][];

/** What's in touch with what, without what holds nothing together (loose). standing: whether what stands on a thing is held. */
function linksOf(solids: Solid[], loose: (index: number) => boolean, standing: boolean): Links {
  const links: Links = solids.map(() => []);
  solids.forEach((one, index) => {
    solids.slice(0, index).forEach((other, place) => {
      if (loose(index) || loose(place) || !touch(one, other)) return;
      const held = [[one, other], [other, one]].some(([a, b]) => isLeg(a, b) || (standing && standsOn(a, b)));
      links[index].push([place, held ? 0 : 1]);
      links[place].push([index, held ? 0 : 1]);
    });
  });
  return links;
}

/** How many steps everything that's in touch with any of these, directly or not, is from the nearest of them. */
function stepsFrom(from: number[], links: Links): Map<number, number> {
  const steps = new Map(from.map((each) => [each, 0]));
  for (const [here, far] of steps) {
    for (const [other, step] of links[here]) {
      if (far + step >= (steps.get(other) ?? Infinity)) continue;
      // Looked at again, after the others.
      steps.delete(other);
      steps.set(other, far + step);
    }
  }
  return steps;
}

/**
 * The signs once a side of the room has another length: those on the wall that moves, and those at it on the others, go with
 * it, and the rest stay, but for what would be past it. One that comes in over another pushes that along, as far as there's
 * room.
 */
function signsSized(signs: SetSign[], axis: 0 | 1 | 2, before: number, length: number): SetSign[] {
  /** How long a sign is along this side, or null for one that hangs across it. */
  const longOf = ({ wall, size }: SetSign) => (axis === 2 ? size[1] : axis === WALLS[wall].along ? size[0] : null);
  const put = (sign: SetSign, to: number): SetSign => {
    if (to === sign.at[axis]) return sign;
    const at: Point = [...sign.at];
    at[axis] = asWritten(to);
    return { ...sign, at };
  };
  const now = signs.map((sign) => {
    const long = longOf(sign);
    if (long === null) return WALLS[sign.wall].far ? put(sign, length) : sign;
    const at = sign.at[axis];
    const goes = at + long / 2 >= before - AT_WALL - SAME && at - long / 2 > AT_WALL + SAME;
    const to = goes ? at + length - before : Math.min(at, length - long / 2);
    return to < at && to < long / 2 ? put(sign, between(to, long, length)) : put(sign, to);
  });
  // From the wall that came in on, each off those it wasn't over before.
  const order = signs.map((_, index) => index).sort((one, other) => signs[other].at[axis] - signs[one].at[axis]);
  order.forEach((index, nth) => {
    for (const other of order.slice(0, nth)) {
      const [own, its] = [longOf(now[index]), longOf(now[other])];
      if (own === null || its === null || !isOver(now[index], now[other]) || isOver(signs[index], signs[other])) continue;
      now[index] = put(now[index], between(now[other].at[axis] - (own + its) / 2, own, length));
    }
  });
  return now;
}

/** Whether two signs lie over each other on one wall. */
function isOver(one: SetSign, other: SetSign): boolean {
  const off = (axis: number) => Math.abs(one.at[axis] - other.at[axis]);
  const [wide, high] = [0, 1].map((side) => (one.size[side] + other.size[side]) / 2 - 2 * SAME);
  return one.wall === other.wall && off(WALLS[one.wall].along) < wide && off(2) < high;
}

/** Which of a shape's measures runs along a side of the room, or null where it's turned, or round. */
function sideAlong({ kind, turn }: SetShape, axis: 0 | 1 | 2): 0 | 1 | 2 | null {
  if (axis === 2) return 2;
  if (kind === "cylinder" || turn % 90 !== 0) return null;
  return turn % 180 === 0 ? axis : ((1 - axis) as 0 | 1);
}

// What has been done to one thing

/** Something done to a shape and what goes along: each says how it is then, rather than how much it changed. */
export type Change =
  | { at: Spot }
  | { turn: number }
  | { size: Point }
  | { height: number }
  | { onto: number }
  | { looks: Partial<Pick<SetShape, "name" | "colour" | "glow">> };

const kindOf = (change: Change) => Object.keys(change)[0];
/**
 * The kinds of change that matter to each other: how high something stands as it's moved goes by where it was and by how
 * large it is, and how large it can be by how high it stands.
 */
const STANDING = ["at", "size", "height", "onto"];

/**
 * What has been done to one thing, with one more change. It takes the place of an earlier one of its kind, unless
 * something that matters to it came in between: so a radio moved off its counter, and then farther onto a table, stands on
 * that as if it had been moved there at once, rather than on the floor it was over on the way.
 */
export function doneWith(done: Change[], next: Change): Change[] {
  const kind = kindOf(next);
  const last = done.findLastIndex((each) => kindOf(each) === kind);
  const between = done.slice(last + 1).map(kindOf);
  if (last < 0 || between.some((each) => STANDING.includes(each))) return [...done, next];
  const before = done[last];
  const both = "looks" in next && "looks" in before ? { looks: { ...before.looks, ...next.looks } } : next;
  return [...done.toSpliced(last, 1), both];
}

/** The set with all of this done to a shape and what goes along. */
export function setWith(set: LocationSet, group: Group, done: Change[]): LocationSet {
  return done.reduce((now, change) => {
    if ("at" in change) return shapesMoved(now, group, change.at);
    if ("turn" in change) return shapesTurned(now, group, change.turn);
    if ("size" in change) return shapeSized(now, group, change.size);
    if ("height" in change) return shapesRaised(now, group, change.height);
    if ("onto" in change) return shapesPut(now, group, change.onto);
    return withShapes(now, (shape, index) => (index === group.lead ? { ...shape, ...change.looks } : shape));
  }, set);
}
