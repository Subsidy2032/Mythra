import type { PlacedCharacter, PlacedExtra, Placement, ShotStaging, Spot, StagedPerson, Staging, StagingParts } from "./api";
import { sameValue } from "./same-value";
import { covers, footprintOf, inside, lookMoved, settled, type Room } from "./staging";

/*
 * Who's where in a staged scene, moved by hand. A staging places everyone once, in its cast, for the whole scene, and a
 * shot has a record of its own (moved) for whoever stands elsewhere in it. So someone moved in one shot is moved in all
 * those that have them at the same spot, and what's changed is the cast or the shots' records, whichever says so.
 *
 * The cast is never reordered, and nobody is taken out of it: someone's place in it is their colour, which every
 * keyframe they're in was drawn by.
 */

/** A staged shot, and who the script says is in it, by ID. */
export type StagedShot = { id: string; characters: string[] };

/** Someone's key among what can be moved on the plan (Thing in src/lib/staging.ts). An ID has no slash. */
export const personKey = (character: string) => `person/${character}`;

/** How far off the walls someone is kept, in metres: about half a person's depth. */
const OFF_WALL = 0.15;
/** Someone turns by so many degrees at a time. */
const TURN = 5;
/** How near someone the point a camera looks at is when it's on them, and how much nearer than to anyone else. */
const ON_THEM = 0.5;
const NEARER = 0.2;

/** Where someone is in a shot: as the shot moves them, or else as the scene places them. */
export function placedIn(staging: Staging, shot: string, character: string): PlacedCharacter | undefined {
  return placed(staging.cast, staging.shots[shot]?.moved ?? [], character);
}

function placed(cast: PlacedCharacter[], moved: PlacedCharacter[], character: string): PlacedCharacter | undefined {
  return recordOf(moved, character) ?? recordOf(cast, character);
}

const recordOf = (people: PlacedCharacter[], character: string) => people.find((each) => each.character === character);

const sameSpot = ([x, y]: Spot, other: Spot) => x === other[0] && y === other[1];

/** A heading in degrees from 0 up to 360: the API takes the same one a turn less or more, too. */
export const heading = (degrees: number) => ((degrees % 360) + 360) % 360;

/** The staged shots that show someone. */
const showing = (staging: Staging, shots: StagedShot[], character: string) =>
  shots.filter(({ id, characters }) => staging.shots[id] && characters.includes(character)).map(({ id }) => id);

/** The shots that show someone and have them at the spot this one does, itself among them, in the script's order. */
export function togetherWith(staging: Staging, shots: StagedShot[], shot: string, character: string): string[] {
  const here = placedIn(staging, shot, character);
  if (!here) return [];
  return showing(staging, shots, character).filter((id) => sameSpot(placedIn(staging, id, character)!.position, here.position));
}

/**
 * Of these shots, those whose camera is on someone: what it looks at is close to them over the floor, and clearly
 * closer than to anyone else in the shot, so one on the person beside them, or on the two of them, isn't.
 */
export function camerasOn(staging: Staging, shots: StagedShot[], of: string[], character: string, room: Room): string[] {
  return shots.flatMap(({ id, characters }) => {
    const there = staging.shots[id] && placedIn(staging, id, character);
    if (!there || !of.includes(id)) return [];
    const [x, y] = settled(staging.shots[id].camera, room).look_at;
    const away = ({ position }: Placement) => Math.hypot(position[0] - x, position[1] - y);
    const others = characters.flatMap((each) => (each === character ? [] : (placedIn(staging, id, each) ?? [])));
    return away(there) <= ON_THEM && others.every((other) => away(other) - away(there) >= NEARER) ? [id] : [];
  });
}

/**
 * Someone placed anew (to) in a shot. alone: only in this one, rather than in all that have them where it does.
 * cameras: the shots, by ID, whose cameras go along, where they're among those it goes for.
 */
export type Move = { shot: string; character: string; to: Placement; alone: boolean; cameras: string[] };

/**
 * The staging with someone placed anew, worked out from the staging before the move, so nobody else is picked up on the
 * way there. The spot changes in every shot it goes for; the way they face, and whether they stand or how high they sit,
 * only where it was the same as here. Who sits elsewise comes to sit as high as the seat they come onto. The cast says it when every shot that shows them and goes by the cast is among those; otherwise each shot
 * has a record of its own, except where it would say what the cast does. The same staging when nothing changes.
 */
export function withMove(staging: Staging, shots: StagedShot[], move: Move, parts: StagingParts): Staging {
  const { shot, character, to, alone, cameras } = move;
  const here = placedIn(staging, shot, character);
  if (!here) return staging;
  const into = alone ? [shot] : togetherWith(staging, shots, shot, character);
  const by: Spot = [to.position[0] - here.position[0], to.position[1] - here.position[1]];
  const anew = (was: PlacedCharacter): PlacedCharacter => {
    const same = was.pose === here.pose && was.seat_height === here.seat_height;
    const { pose, seat_height } = same ? to : personMoved(was, by, parts);
    const facing = heading(was.facing) === heading(here.facing) ? to.facing : was.facing;
    return { ...was, position: to.position, facing, pose, seat_height };
  };

  const byCast = showing(staging, shots, character).filter((id) => !recordOf(staging.shots[id].moved, character));
  const all = byCast.length > 0 && byCast.every((id) => into.includes(id));
  const cast = all ? staging.cast.map((each) => (each.character === character ? anew(each) : each)) : staging.cast;
  const start = recordOf(cast, character);

  const along = sameSpot(to.position, here.position) ? [] : cameras;
  const changed = into.map((id): [string, ShotStaging] => {
    const was = staging.shots[id];
    const now = anew(placedIn(staging, id, character)!);
    const own = recordOf(was.moved, character);
    let moved = was.moved;
    if (sameValue(now, start)) moved = own ? moved.filter((each) => each !== own) : moved;
    else moved = own ? moved.map((each) => (each === own ? now : each)) : [...moved, now];
    // One that would come onto the point it looks at stays as it is.
    const camera = (along.includes(id) && lookMoved(settled(was.camera, parts.room.size), by, parts.room.size)) || was.camera;
    return [id, moved === was.moved && camera === was.camera ? was : { ...was, moved, camera }];
  });
  const next = { ...staging, cast, shots: { ...staging.shots, ...Object.fromEntries(changed) } };
  return sameValue(next, staging) ? staging : next;
}

// One person

/**
 * Someone moved over the floor, off the walls. Someone sitting who comes onto another seat sits as high as it is; on
 * the same one, or on none, as high as they did. Someone standing goes on standing.
 */
export function personMoved(from: Placement, [dx, dy]: [number, number], parts: StagingParts): Placement {
  const [width, depth] = parts.room.size;
  const position: Spot = [inside(from.position[0] + dx, width, OFF_WALL), inside(from.position[1] + dy, depth, OFF_WALL)];
  if (from.pose !== "sitting") return { ...from, position };
  const seat = seatAt(parts, position);
  const other = seat && seat.part !== seatAt(parts, from.position)?.part;
  return { ...from, position, seat_height: other ? seat.height : from.seat_height };
}

/** Someone facing another way, in degrees clockwise from the back wall, to the nearest five. */
export function personTurned(from: Placement, degrees: number): Placement {
  return { ...from, facing: byFives(degrees) };
}

/** Degrees to the nearest five, once round. */
export const byFives = (degrees: number) => heading(Math.round(degrees / TURN) * TURN);

/** Someone standing, or sitting on the seat that's where they are, or as on an ordinary chair where there's none. */
export function personPosed(from: Placement, pose: Placement["pose"], parts: StagingParts): Placement {
  const seat_height = pose === "standing" ? 0 : (seatAt(parts, from.position)?.height ?? parts.chair_height);
  return { ...from, pose, seat_height };
}

/** What can be sat on at a spot: the highest there, as a table over the end of its bench. */
function seatAt(parts: StagingParts, spot: Spot): StagingParts["seats"][number] | undefined {
  const there = parts.seats.filter(({ part }) => {
    const shape = parts.parts[part];
    return shape.kind !== "picture" && covers(footprintOf(shape), spot);
  });
  return there.sort((one, other) => other.height - one.height)[0];
}

/** Every height someone can sit at, the lowest first: those there's a body for, each with the names of what's that high. */
export function sittingHeights(parts: StagingParts): { height: number; seats: string[] }[] {
  const heights = parts.bodies.flatMap((body) => (body.pose === "sitting" ? [body.seat_height] : []));
  return heights.sort((one, other) => one - other).map((height) => {
    const names = parts.seats.filter((seat) => seat.height === height).map((seat) => parts.parts[seat.part].name);
    return { height, seats: [...new Set(names)] };
  });
}

// A shot

/**
 * Who's in a shot, where the staging that's being changed places them: its characters as the parts have them, by the
 * cast and the shot's own record (moved), and then the staging's extras, in its order.
 */
export function peopleIn(
  { cast, extras }: { cast: PlacedCharacter[]; extras: PlacedExtra[] },
  moved: PlacedCharacter[],
  parts: StagingParts,
  shot: string,
): StagedPerson[] {
  const where = (now: Placement) => ({ position: now.position, facing: now.facing, body: bodyOf(now, parts.bodies) });
  const characters = (parts.shots[shot] ?? []).flatMap((person) => {
    if (person.character === null) return [];
    const now = placed(cast, moved, person.character);
    return [now ? { ...person, ...where(now) } : person];
  });
  const background = extras.map((extra) => ({ character: null, name: extra.name, colour: parts.extra_colour, ...where(extra) }));
  return [...characters, ...background];
}

/**
 * The place of someone's body among the bodies. There's one for every pose the set had as the staging was opened; when
 * the set is changed meanwhile, someone on a seat it no longer has is drawn on the one nearest in height.
 */
function bodyOf({ pose, seat_height }: Placement, bodies: StagingParts["bodies"]): number {
  const off = (body: StagingParts["bodies"][number]) => {
    if (body.pose !== pose) return Infinity;
    return pose === "standing" ? 0 : Math.abs(body.seat_height - seat_height);
  };
  return bodies.reduce((nearest, body, place) => (off(body) < off(bodies[nearest]) ? place : nearest), 0);
}

/**
 * What a shot's pictures are drawn from, to tell whether it has changed: its record, with each of its characters where
 * it has them in place of whom it moves, since the cast can say that too; and the extras and placed props, which are in
 * every shot.
 */
export function shotAs(staging: Staging, { id, characters }: StagedShot): unknown {
  const moved = characters.map((character) => placedIn(staging, id, character));
  return [{ ...staging.shots[id], moved }, staging.extras, staging.props];
}
