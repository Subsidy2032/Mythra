import type { BoxPart, PlacedExtra, PlacedProp, Placement, Point, Spot, StagedPerson, Staging, StagingParts } from "./api";
import { byFives, personKey } from "./staged-people";
import { covers, footprintOf, inside, ofSet, roomySpot, supportAt, topOf, toTenths } from "./staging";

/*
 * A staged scene's extras and placed props, changed by hand. They're the scene's, not a shot's: each is in every staged
 * shot, wherever its camera looks. What they look like is said by the server, in the parts: the colour of an extra, and
 * what a prop is when it's first placed.
 */

/** The keys of the extras and the placed props, by their place in the staging, among what can be moved on the plan. */
export const extraKey = (index: number) => `extra/${index}`;
export const propKey = (index: number) => `prop/${index}`;

/** The keys of who's in a shot, as peopleIn has them: its characters, then every extra. */
export function keysOf(people: StagedPerson[]): string[] {
  let extras = 0;
  return people.map(({ character }) => (character === null ? extraKey(extras++) : personKey(character)));
}

/** Which extra or placed prop a key is of, by its place in the staging; null for a character's, or the camera's. */
export function whichOf(key: string): { of: "extra" | "prop"; index: number } | null {
  const [kind, index] = key.split("/");
  return kind === "extra" || kind === "prop" ? { of: kind, index: Number(index) } : null;
}

/** Which way someone faces who's new: the entrance, where most cameras are. */
const TO_ENTRANCE = 180;
/** How far what's new is put from everyone, in metres. */
const FROM_PEOPLE = 0.6;
/** How far a prop can be off the top of what it stands on, in metres. */
const RESTS = 0.02;
/** The smallest a prop is made, in metres. */
const SMALLEST = 0.01;

const without = <T>(list: T[], index: number) => list.filter((_, place) => place !== index);
const withChanged = <T>(list: T[], index: number, to: (one: T) => T) =>
  list.map((one, place) => (place === index ? to(one) : one));

// Extras

/** The staging with another extra, standing where there's room. Their name is a label: the first number that's free. */
export function extraAdded(staging: Staging, parts: StagingParts): Staging {
  const names = new Set(staging.extras.map(({ name }) => name));
  let number = 1;
  while (names.has(`extra ${number}`)) number++;
  const extra: PlacedExtra = {
    ...{ name: `extra ${number}`, position: freeSpot(staging, parts), facing: TO_ENTRANCE },
    ...{ pose: "standing", seat_height: 0 },
  };
  return { ...staging, extras: [...staging.extras, extra] };
}

/** The staging with an extra placed anew, as to makes of where they were. */
export function extraSet(staging: Staging, index: number, to: (from: Placement) => Placement): Staging {
  return { ...staging, extras: withChanged(staging.extras, index, (extra) => ({ ...extra, ...to(extra) })) };
}

export function extraRemoved(staging: Staging, index: number): Staging {
  return { ...staging, extras: without(staging.extras, index) };
}

// Props

/** The placed props as they're drawn: what the parts say each is, where the staging has it, in its size and colour. */
export function propsIn(props: PlacedProp[], parts: StagingParts): BoxPart[] {
  const known = new Map(boxes(parts).map((box) => [box.prop, box]));
  return props.map(({ prop, ...placed }) => {
    // One the bible has lost since goes by its ID, as the server has it.
    const box = known.get(prop) ?? { kind: "box", name: prop, glow: false, prop };
    return { ...box, ...placed };
  });
}

/** Every prop the parts know, placed as the page opened or not. */
const boxes = (parts: StagingParts) => [
  ...parts.parts.flatMap((part) => (part.kind === "box" && part.prop !== null ? [part] : [])),
  ...parts.unplaced,
];

/** The bible's props the staging doesn't place, which can be added. */
export function propsLeft(props: PlacedProp[], parts: StagingParts): BoxPart[] {
  const placed = new Set<string | null>(props.map(({ prop }) => prop));
  return boxes(parts).filter(({ prop }, index, all) => !placed.has(prop) && all.findIndex((each) => each.prop === prop) === index);
}

/**
 * The staging with a prop of the bible's put in it: on the floor where there's room, as the server first places it. One
 * that was there as the page opened comes back as it was, at its place in the list, which the pictures' plans have as it
 * is: they'd be out of date for another order.
 */
export function propAdded(staging: Staging, prop: string, parts: StagingParts): Staging {
  const box = boxes(parts).find((each) => each.prop === prop);
  if (!box) return staging;
  const { size, center, turn, colour } = box;
  const placed: PlacedProp = { prop, size, center, turn, colour };
  const at = (spot: Spot) => stoodAt(placed, spot, topAt(staging.props, spot, placed, parts), parts.room.size);
  if (parts.unplaced.includes(box)) return { ...staging, props: [...staging.props, at(freeSpot(staging, parts))] };
  const opened = parts.parts.flatMap((part) => (part.kind === "box" && part.prop !== null ? [part.prop] : []));
  const before = new Set(opened.slice(0, opened.indexOf(prop)));
  const place = staging.props.findIndex((each) => !before.has(each.prop));
  return { ...staging, props: place < 0 ? [...staging.props, placed] : staging.props.toSpliced(place, 0, placed) };
}

/** The staging with a prop changed, as to makes of it. */
export function propSet(staging: Staging, index: number, to: (from: PlacedProp) => PlacedProp): Staging {
  return { ...staging, props: withChanged(staging.props, index, to) };
}

export function propRemoved(staging: Staging, index: number): Staging {
  return { ...staging, props: without(staging.props, index) };
}

/**
 * The staging with a prop moved over the floor, off the walls by half its shorter side. One that stands on something, a
 * table or the floor, stands on what's under it there too, but not on what stands on it, which stays where it is; any
 * other keeps its height, as a bag under a table does.
 */
export function propMoved(staging: Staging, index: number, [dx, dy]: [number, number], parts: StagingParts): Staging {
  const { size: room } = parts.room;
  return propSet(staging, index, (prop) => {
    const { size, center } = prop;
    const [x, y] = center;
    const off = Math.min(size[0], size[1]) / 2;
    const spot = [x + dx, y + dy].map((each, axis) => inside(each, room[axis], Math.min(off, room[axis] / 2))) as Spot;
    const own = footprintOf(propsIn([prop], parts)[0]);
    const others = without(staging.props, index).filter(
      (other) => underside(other) < underside(prop) + size[2] - RESTS || !covers(own, [other.center[0], other.center[1]]),
    );
    const top = (at: Spot) => topAt(others, at, prop, parts);
    const rests = Math.abs(underside(prop) - top([x, y])) <= RESTS;
    return stoodAt(prop, spot, rests ? top(spot) : underside(prop), room, Math.min(underside(prop), 0));
  });
}

/** A prop turned another way, in degrees clockwise, to the nearest five. */
export const propTurned = (prop: PlacedProp, degrees: number): PlacedProp => ({ ...prop, turn: byFives(degrees) });

/**
 * A prop made another size, no larger than the room where it's changed: its underside stays as high as it is, while
 * there's room over it.
 */
export function propSized(prop: PlacedProp, size: Point, room: Point): PlacedProp {
  const across = Math.max(room[0], room[1]);
  const held = [across, across, room[2]].map((most, axis) =>
    size[axis] === prop.size[axis] ? size[axis] : Math.min(Math.max(size[axis], SMALLEST), most),
  ) as Point;
  const [x, y] = prop.center;
  return stoodAt({ ...prop, size: held }, [x, y], underside(prop), room, Math.min(underside(prop), 0));
}

/** A prop so high over the floor, by its underside. */
export function propRaised(prop: PlacedProp, height: number, room: Point): PlacedProp {
  const [x, y] = prop.center;
  return stoodAt(prop, [x, y], height, room);
}

/** How high a prop stands over the floor. */
export const underside = ({ center, size }: PlacedProp) => toTenths(center[2] - size[2] / 2);

/** A prop at a spot, so high over the floor by its underside, under the ceiling; least: how low at most. */
function stoodAt(prop: PlacedProp, [x, y]: Spot, height: number, room: Point, least = 0): PlacedProp {
  const under = Math.max(Math.min(height, room[2] - prop.size[2]), least);
  return { ...prop, center: [x, y, toTenths(under + prop.size[2] / 2)] };
}

/**
 * How high what a prop would stand on at a spot is: the highest top there of the set's shapes and of the others, of
 * those with room over them for it, or the floor. What hangs overhead isn't stood on, nor what it passes under.
 */
function topAt(others: PlacedProp[], spot: Spot, prop: PlacedProp, parts: StagingParts): number {
  const around = [...ofSet(parts.parts), ...propsIn(others, parts)];
  const on = supportAt(around, spot, underside(prop), prop.size[2], parts.room.size[2]);
  return on ? toTenths(Math.max(topOf(on), 0)) : 0;
}

/** Where something new is put: where there's room in the set (roomySpot), not too close to anyone in any of the shots. */
export function freeSpot(staging: Staging, parts: StagingParts): Spot {
  const people = [...staging.cast, ...staging.extras, ...Object.values(staging.shots).flatMap(({ moved }) => moved)];
  return roomySpot(parts.room.size, [...ofSet(parts.parts), ...propsIn(staging.props, parts)], (spot) =>
    people.every(({ position: [x, y] }) => Math.hypot(x - spot[0], y - spot[1]) >= FROM_PEOPLE),
  );
}
