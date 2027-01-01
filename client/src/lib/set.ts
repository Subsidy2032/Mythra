import type { LocationParts, LocationSet, Point, ProjectRules, SetPart, SetShape, Spot } from "./api";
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
 * The furniture of a location's set, changed by hand on the plan of its floor (src/lib/staging.ts). The set's record has
 * only boxes and upright cylinders, in a list: that four of them are a table, and a fifth stands on it, is worked out
 * here from where they are. Shapes are told apart by their place in the list, which is kept, since it's in the plans of
 * the pictures drawn of the set.
 */

/** How far apart two shapes can be, in metres, and still stand on or touch each other: models round to centimetres. */
const TOUCH = 0.03;
/** How far a leg can stick out from under what stands on it, in metres. */
const SPILL = 0.01;
/** What's no higher than this counts as the floor, such as a rug: what stands there doesn't go along with it. */
const FLAT = 0.05;
/** The smallest a shape is made, in metres. */
const SMALLEST = 0.01;
/** How far from a thing its copy is put, in metres. */
const BESIDE = 0.1;
/** What's all within this of a wall is part of it, such as a window or a door, in metres. */
const IN_WALL = 0.08;
/** How much two lengths that come to the same can differ as they're worked out. */
const SAME = 1e-6;
/** How many points round a cylinder say where it reaches. */
const ROUND = 12;

/** A shape that's changed by hand (lead), and those that go along with it, by their places in the set's list. */
export type Group = { lead: number; with: number[] };
const inGroup = ({ lead, with: along }: Group, index: number) => index === lead || along.includes(index);

/** The room's width, depth and height, as the plan takes them. */
export const roomOf = ({ room }: LocationSet): Room => [room.width, room.depth, room.height];

/** The set as the plan draws it: the record's shapes, and the pictures on its walls as the page opened with them. */
export function partsOf(set: LocationSet, opened: LocationParts): SetPart[] {
  return [...set.shapes.map(partOf), ...opened.parts.filter((part) => part.kind === "picture")];
}

/** A shape as it's drawn: of a record's fields, those that a box has, or a cylinder. */
function partOf({ kind, name, size, center, turn, colour, glow }: SetShape): Shape {
  return kind === "cylinder"
    ? { kind, name, center, radius: size[0] / 2, height: size[2], colour, glow }
    : { kind, name, center, size, turn, colour, glow, prop: null };
}

/** A shape's outline as the plan draws it. */
export const outlineOf = (shape: SetShape): Footprint => footprintOf(partOf(shape));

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
 * then those no farther from it than reach (in metres), the nearest first.
 */
export function shapesAt(shapes: SetShape[], spot: Spot, reach: number): number[] {
  return shapes
    .map((shape, index) => ({ index, away: beyond(footprintOf(partOf(shape)), spot), top: topOf(partOf(shape)) }))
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

/**
 * What only touches a shape, or what goes along with it, by place in the list: such as a bench's back, which may belong
 * to it, or the next booth's.
 */
export function touches(shapes: SetShape[], index: number, room: Room): number[] {
  const solids = shapes.map(solidOf);
  const own = [index, ...goesWith(shapes, index, room)];
  const touch = (one: Solid, other: Solid) =>
    Math.max(one.under - other.top, other.under - one.top, apart(one, other)) <= TOUCH + SAME;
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
