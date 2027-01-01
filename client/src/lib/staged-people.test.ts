import { describe, expect, it } from "vitest";

import { STAGE, STAGING } from "@/test/stage";

import type { PlacedCharacter, Point, SetPart, ShotStaging, Staging, StagingParts } from "./api";
import { sameValue } from "./same-value";
import {
  camerasOn,
  peopleIn,
  personMoved,
  personPosed,
  personTurned,
  placedIn,
  shotAs,
  sittingHeights,
  togetherWith,
  withMove,
  type Move,
  type StagedShot,
} from "./staged-people";

const { parts } = STAGE;
const ROOM: [number, number, number] = [6, 8, 3];

const person = (character: string, position: [number, number], more: Partial<PlacedCharacter> = {}): PlacedCharacter => ({
  character, position, facing: 0, pose: "standing", seat_height: 0, ...more,
});

/** A shot with a camera that looks at this point, from the entrance unless said. */
const shotOf = (look_at: Point, moved: PlacedCharacter[] = [], position: Point = [3, 0.5, 1.6]): ShotStaging => ({
  camera: { position, look_at, vertical_fov: 40 }, moved, doing: {}, extras: "", add: "",
});

/** A bar's scene: Sal at 2 and 5 m, seen by the first shot's camera, with Ada and Ben, in that order, to her right. */
const BAR: Staging = {
  location: "bar",
  cast: [person("ada", [4, 5], { facing: 270 }), person("sal", [2, 5], { facing: 90 }), person("ben", [5, 3])],
  extras: [],
  props: [],
  shots: {
    shot_01: shotOf([2.1, 5.2, 1.3]),
    shot_02: shotOf([4, 7, 1.2], [person("ben", [5, 4])]),
    shot_03: shotOf([4.1, 5, 1.2]),
    shot_04: shotOf([5, 7, 1]),
  },
};
// Nobody she's with is in the third shot.
const SHOTS: StagedShot[] = [
  { id: "shot_01", characters: ["sal", "ada"] },
  { id: "shot_02", characters: ["ada", "sal", "ben"] },
  { id: "shot_03", characters: ["ada"] },
  { id: "shot_04", characters: ["sal"] },
];

/** An empty room, with these seats. */
const withSeats = (...shapes: SetPart[]) =>
  ({ room: { size: ROOM }, parts: shapes, seats: shapes.map((shape, part) => ({ part, height: shape.center[2] * 2 })) }) as unknown as StagingParts;

/** Sal moved to a spot in a shot's plan, with the rest of how she is as it was unless said, and the cameras on her. */
function moved(
  staging: Staging,
  shot: string,
  to: Partial<PlacedCharacter>,
  { alone = false, cameras = false }: { alone?: boolean; cameras?: boolean } = {},
  parts = withSeats(),
): Staging {
  const here = placedIn(staging, shot, "sal")!;
  const into = alone ? [shot] : togetherWith(staging, SHOTS, shot, "sal");
  const along = cameras ? camerasOn(staging, SHOTS, into, "sal", ROOM) : [];
  return withMove(staging, SHOTS, { shot, character: "sal", to: { ...here, ...to }, alone, cameras: along }, parts);
}

const spots = (staging: Staging, character = "sal") =>
  Object.fromEntries(SHOTS.map(({ id }) => [id, placedIn(staging, id, character)!.position]));

/** The staging with a shot's record of who it moves in place of its own. */
const withMoved = (staging: Staging, shot: string, ...people: PlacedCharacter[]): Staging => ({
  ...staging, shots: { ...staging.shots, [shot]: { ...staging.shots[shot], moved: people } },
});

describe("who's in a shot", () => {
  it.each(["shot_01", "shot_02"])("is as the server has it, for the staging it gave: %s", (shot) => {
    expect(peopleIn(STAGING, STAGING.shots[shot].moved, parts, shot)).toEqual(parts.shots[shot]);
  });

  it("is where the staging places them now, on the body for how they are", () => {
    const staging = moved2(STAGING, { position: [2.9, 4.4], facing: 10, pose: "sitting", seat_height: 1 });
    const [mara, visitor] = peopleIn(staging, staging.shots.shot_01.moved, parts, "shot_01");
    expect(mara).toEqual({ ...parts.shots.shot_01[0], position: [2.9, 4.4], facing: 10, body: 2 });
    expect(visitor).toEqual(parts.shots.shot_01[1]);
  });

  it("is drawn as on the nearest seat, on one the set has no more", () => {
    const staging = moved2(STAGING, { pose: "sitting", seat_height: 0.8 });
    expect(parts.bodies[peopleIn(staging, [], parts, "shot_01")[0].body].seat_height).toBe(1);
  });

  /** The shared scene with Mara placed anew in its cast. */
  function moved2(staging: Staging, to: Partial<PlacedCharacter>): Staging {
    return { ...staging, cast: staging.cast.map((each) => ({ ...each, ...to })) };
  }
});

describe("the shots someone is moved in", () => {
  it("are all those that show them and have them at the same spot, whoever says so", () => {
    expect(togetherWith(BAR, SHOTS, "shot_01", "sal")).toEqual(["shot_01", "shot_02", "shot_04"]);
    const own = withMoved(BAR, "shot_02", person("sal", [2, 5], { facing: 180 }));
    expect(togetherWith(own, SHOTS, "shot_04", "sal")).toEqual(["shot_01", "shot_02", "shot_04"]);
    const elsewhere = withMoved(BAR, "shot_02", person("sal", [2, 5.01]));
    expect(togetherWith(elsewhere, SHOTS, "shot_01", "sal")).toEqual(["shot_01", "shot_04"]);
    expect(togetherWith(elsewhere, SHOTS, "shot_02", "sal")).toEqual(["shot_02"]);
  });

  it("leaves out a shot the staging has no camera for", () => {
    const { shot_01, shot_02, shot_03 } = BAR.shots;
    expect(togetherWith({ ...BAR, shots: { shot_01, shot_02, shot_03 } }, SHOTS, "shot_01", "sal")).toEqual(["shot_01", "shot_02"]);
  });
});

describe("someone moved in all their shots", () => {
  it("is moved in the cast, where they keep their place, and nobody else is touched", () => {
    const next = moved(BAR, "shot_02", { position: [1, 6] });
    expect(next.cast.map(({ character }) => character)).toEqual(["ada", "sal", "ben"]);
    expect(next.cast[1]).toEqual(person("sal", [1, 6], { facing: 90 }));
    expect([next.cast[0], next.cast[2]]).toEqual([BAR.cast[0], BAR.cast[2]]);
    expect(next.cast[0]).toBe(BAR.cast[0]);
    expect(next.cast[2]).toBe(BAR.cast[2]);
    for (const { id } of SHOTS) expect(next.shots[id]).toBe(BAR.shots[id]);
    // One that shows them later has them there too.
    expect(placedIn(next, "shot_03", "sal")!.position).toEqual([1, 6]);
  });

  it("stays where a shot of its own had them", () => {
    const alone = moved(BAR, "shot_02", { position: [3, 3] }, { alone: true });
    const all = moved(alone, "shot_01", { position: [1, 6] });
    expect(spots(all)).toEqual({ shot_01: [1, 6], shot_02: [3, 3], shot_03: [1, 6], shot_04: [1, 6] });
  });

  it("goes along where a shot says the same spot itself, facing its own way when the others turn", () => {
    const own = withMoved(BAR, "shot_02", person("ben", [5, 4]), person("sal", [2, 5], { facing: 180 }));
    const next = moved(own, "shot_01", { position: [2.5, 5], facing: 0 });
    expect(next.cast[1]).toEqual(person("sal", [2.5, 5], { facing: 0 }));
    // In its place in the shot's own record, after Ben.
    expect(next.shots.shot_02.moved).toEqual([person("ben", [5, 4]), person("sal", [2.5, 5], { facing: 180 })]);
  });

  it("sits down only where they were as they are here", () => {
    const own = withMoved(BAR, "shot_02", person("sal", [2, 5], { facing: 90, pose: "sitting", seat_height: 0.75 }));
    const next = moved(own, "shot_01", { pose: "sitting", seat_height: 0.45 });
    expect([next.cast[1].pose, next.cast[1].seat_height]).toEqual(["sitting", 0.45]);
    expect(next.shots.shot_02.moved[0]).toMatchObject({ pose: "sitting", seat_height: 0.75 });
  });

  it("keeps how high they sit elsewhere, and has them as high as a seat they come onto there", () => {
    const own = withMoved(BAR, "shot_02", person("sal", [2, 5], { pose: "sitting", seat_height: 0.75 }));
    const low = moved(own, "shot_01", { pose: "sitting", seat_height: 0.45 });
    expect(moved(low, "shot_01", { seat_height: 1 }).shots.shot_02.moved[0].seat_height).toBe(0.75);

    const cabinet: SetPart = { kind: "box", name: "cabinet", size: [1, 1, 1], center: [4, 6, 0.5], turn: 0, colour: "#555555", glow: false, prop: null };
    const onto = moved(own, "shot_01", { position: [4, 6] }, {}, withSeats(cabinet));
    expect(onto.cast[1]).toMatchObject({ pose: "standing", seat_height: 0 });
    expect(onto.shots.shot_02.moved[0]).toMatchObject({ position: [4, 6], pose: "sitting", seat_height: 1 });
  });

  it("turns where they faced the same way, told a turn less", () => {
    const own = withMoved(BAR, "shot_02", person("sal", [2, 5], { facing: 90 - 360 }));
    expect(moved(own, "shot_01", { facing: 120 }).shots.shot_02.moved).toEqual([]);
  });

  it("is the cast's own place for the last shot that goes by it, and leaves it once every shot has its own", () => {
    const first = moved(BAR, "shot_01", { position: [1, 1] }, { alone: true });
    const second = moved(first, "shot_02", { position: [2, 2] }, { alone: true });
    expect(second.cast).toBe(BAR.cast);
    // The fourth is the only one left that goes by the cast: alone or not, it's the cast that says where she is.
    const last = moved(second, "shot_04", { position: [3, 3] }, { alone: true });
    expect(last.cast[1].position).toEqual([3, 3]);
    expect(last.shots.shot_04).toBe(BAR.shots.shot_04);

    const apart = ["shot_01", "shot_02", "shot_04"].reduce((staging, shot) => withMoved(staging, shot, person("sal", [1, 1])), BAR);
    const all = moved(apart, "shot_04", { position: [3, 6] });
    expect(all.cast).toBe(BAR.cast);
    expect(spots(all)).toEqual({ shot_01: [3, 6], shot_02: [3, 6], shot_03: [2, 5], shot_04: [3, 6] });
  });

  it("is worked out from where the move began, so a shot whose spot it passes isn't picked up", () => {
    const start = moved(BAR, "shot_02", { position: [3, 5] }, { alone: true });
    const passing = moved(start, "shot_01", { position: [3, 5] });
    expect(togetherWith(passing, SHOTS, "shot_01", "sal")).toEqual(["shot_01", "shot_02", "shot_04"]);
    // The rest of the same drag, from the staging before it.
    const beyond = moved(start, "shot_01", { position: [3.5, 5] });
    expect(spots(beyond)).toMatchObject({ shot_01: [3.5, 5], shot_02: [3, 5], shot_04: [3.5, 5] });
  });
});

describe("someone moved in one shot", () => {
  it("is in that shot's record, and the cast and the other shots stay", () => {
    const next = moved(BAR, "shot_02", { position: [1, 6] }, { alone: true });
    expect(next.cast).toBe(BAR.cast);
    expect(next.shots.shot_02).toEqual({ ...BAR.shots.shot_02, moved: [person("ben", [5, 4]), person("sal", [1, 6], { facing: 90 })] });
    for (const id of ["shot_01", "shot_03", "shot_04"]) expect(next.shots[id]).toBe(BAR.shots[id]);
  });

  it("goes by the cast again once they're back in its place", () => {
    const away = moved(BAR, "shot_02", { position: [1, 6] }, { alone: true });
    expect(moved(away, "shot_02", { position: [2, 5] }, { alone: true })).toEqual(BAR);
  });

  it("changes nothing at all when they're where they were", () => {
    expect(moved(BAR, "shot_01", {})).toBe(BAR);
    expect(moved(BAR, "shot_01", {}, { alone: true })).toBe(BAR);
    // Someone who isn't placed can't be moved.
    const move: Move = { shot: "shot_01", character: "eve", to: BAR.cast[0], alone: false, cameras: [] };
    expect(withMove(BAR, SHOTS, move, withSeats())).toBe(BAR);
  });
});

describe("the cameras on someone", () => {
  const all = SHOTS.map(({ id }) => id);

  it("go along as far as they're moved, at the height they look at", () => {
    expect(camerasOn(BAR, SHOTS, ["shot_01", "shot_02", "shot_04"], "sal", ROOM)).toEqual(["shot_01"]);
    expect(camerasOn(BAR, SHOTS, ["shot_02", "shot_04"], "sal", ROOM)).toEqual([]);
    const next = moved(BAR, "shot_04", { position: [1.5, 6] }, { cameras: true });
    expect(next.shots.shot_01.camera).toEqual({ ...BAR.shots.shot_01.camera, look_at: [1.6, 6.2, 1.3] });
    for (const id of ["shot_02", "shot_03", "shot_04"]) expect(next.shots[id]).toBe(BAR.shots[id]);
  });

  it("stay with someone beside them, or on the two of them", () => {
    const beside = { ...BAR, cast: [person("ada", [2.45, 5]), ...BAR.cast.slice(1)] };
    const looking = (across: number) => ({ ...beside, shots: { ...beside.shots, shot_01: shotOf([across, 5, 1.2]) } });
    expect(camerasOn(looking(2.4), SHOTS, all, "sal", ROOM)).toEqual([]);
    expect(camerasOn(looking(2.4), SHOTS, all, "ada", ROOM)).toEqual(["shot_01"]);
    expect(camerasOn(looking(2.22), SHOTS, all, "sal", ROOM)).toEqual([]);
    expect(camerasOn(looking(2.05), SHOTS, all, "sal", ROOM)).toEqual(["shot_01"]);
    // Someone who isn't in the shot isn't who it looks at.
    const without = [{ id: "shot_01", characters: ["sal"] }];
    expect(camerasOn(looking(2.4), without, all, "sal", ROOM)).toEqual(["shot_01"]);
  });

  it("stay in the shots they aren't moved in, and when they only turn or sit", () => {
    const own = moved(BAR, "shot_02", { position: [3, 5] }, { alone: true, cameras: true });
    expect(own.shots.shot_01).toBe(BAR.shots.shot_01);
    const turned = moved(BAR, "shot_01", { facing: 180, pose: "sitting", seat_height: 0.45 }, { cameras: true });
    expect(turned.shots).toEqual(BAR.shots);
  });

  it("look at the point inside the room that they looked past, as the plan shows it", () => {
    const past = { ...BAR, shots: { ...BAR.shots, shot_01: shotOf([2, 9.5, 1.6], [], [2, 0.5, 1.6]) } };
    const back = moved(past, "shot_01", { position: [2, 7.8] });
    expect(camerasOn(back, SHOTS, ["shot_01"], "sal", ROOM)).toEqual(["shot_01"]);
    expect(moved(back, "shot_01", { position: [2, 6.8] }, { cameras: true }).shots.shot_01.camera.look_at).toEqual([2, 7, 1.6]);
  });

  it("stay as they are rather than come onto the point they look at, and the person is still moved", () => {
    const near = { ...BAR, shots: { ...BAR.shots, shot_01: shotOf([2, 5, 1.6], [], [2, 4, 1.6]) } };
    const next = moved(near, "shot_01", { position: [2, 4] }, { cameras: true });
    expect(next.shots.shot_01).toBe(near.shots.shot_01);
    expect(next.cast[1].position).toEqual([2, 4]);
  });
});

/** The shared scene's parts with a table over one end of its bench, and a cylinder of a stool. */
const SEATS: StagingParts = (() => {
  const table: SetPart = {
    ...{ kind: "box", name: "table", center: [3.3, 3.2, 0.7], size: [0.8, 0.8, 0.1], turn: 0, colour: "#000000", glow: false, prop: null },
  };
  const stool: SetPart = { kind: "cylinder", name: "stool", center: [1, 1, 0.375], radius: 0.2, height: 0.75, colour: "#000000", glow: false };
  const body = (seat_height: number) => ({ ...parts.bodies[1], seat_height });
  const [first, second] = [parts.parts.length, parts.parts.length + 1];
  return {
    ...parts,
    parts: [...parts.parts, table, stool],
    bodies: [...parts.bodies, body(0.75), body(0.46)],
    seats: [...parts.seats, { part: first, height: 0.75 }, { part: second, height: 0.75 }],
  };
})();

describe("someone moved over the floor", () => {
  const sitting = person("mara", [3.3, 2.2], { pose: "sitting", seat_height: 0.45, facing: 270 });

  it("stops at the walls, to the centimetre", () => {
    expect(personMoved(person("mara", [1.2, 3]), [-9, 9], SEATS).position).toEqual([0.15, 5.85]);
    expect(personMoved(person("mara", [1.2, 3]), [0.1111, -9], SEATS).position).toEqual([1.31, 0.15]);
  });

  it("takes the height of another seat, the topmost there", () => {
    // Onto the table over the bench's end, onto the turned cabinet, and onto the stool.
    expect(personMoved(sitting, [0, 0.8], SEATS)).toEqual({ ...sitting, position: [3.3, 3], seat_height: 0.75 });
    expect(personMoved(sitting, [0, 2], SEATS).seat_height).toBe(1);
    expect(personMoved(sitting, [-2.2, -1.2], SEATS).seat_height).toBe(0.75);
  });

  it("keeps their own height on the same seat, and off any", () => {
    // As in a booth that's one box as high as its back.
    const inside = { ...sitting, seat_height: 0.46 };
    expect(personMoved(inside, [0, 0.2], SEATS).seat_height).toBe(0.46);
    expect(personMoved(inside, [-1.3, 0], SEATS).seat_height).toBe(0.46);
  });

  it("goes on standing, in the middle of a bench too", () => {
    const standing = person("mara", [1.2, 3]);
    expect(personMoved(standing, [2.1, -0.4], SEATS)).toEqual({ ...standing, position: [3.3, 2.6] });
  });
});

describe("someone turned, or put in another pose", () => {
  it("turns by fives, once round", () => {
    const turned = [2, 357, 358, 363, -5, 37, 720].map((degrees) => personTurned(person("mara", [1, 1]), degrees).facing);
    expect(turned).toEqual([0, 355, 0, 5, 355, 35, 0]);
    expect(turned.some((each) => Object.is(each, -0))).toBe(false);
  });

  it("sits on what's there, or as on a chair, and stands on the floor", () => {
    expect(personPosed(person("mara", [2.9, 4.4]), "sitting", SEATS)).toMatchObject({ pose: "sitting", seat_height: 1 });
    expect(personPosed(person("mara", [1.2, 3]), "sitting", { ...SEATS, chair_height: 0.4 })).toMatchObject({ pose: "sitting", seat_height: 0.4 });
    const sitting = person("mara", [2.9, 4.4], { pose: "sitting", seat_height: 1 });
    expect(personPosed(sitting, "standing", SEATS)).toEqual(person("mara", [2.9, 4.4]));
  });

  it("can sit at every height there's a body for, by what's that high", () => {
    expect(sittingHeights(SEATS)).toEqual([
      { height: 0.45, seats: ["bench"] },
      { height: 0.46, seats: [] },
      { height: 0.75, seats: ["table", "stool"] },
      { height: 1, seats: ["cabinet"] },
    ]);
  });
});

describe("what a shot's pictures are drawn from", () => {
  const as = (staging: Staging, index: number) => shotAs(staging, SHOTS[index]);

  it("is other when the cast is moved, in the shots that show them alone", () => {
    const next = moved(BAR, "shot_01", { position: [1, 6] });
    expect(SHOTS.map((_, index) => sameValue(as(next, index), as(BAR, index)))).toEqual([false, false, true, false]);
  });

  it("is the same whether the shot or the cast says it", () => {
    expect(as(withMoved(BAR, "shot_01", BAR.cast[1]), 0)).toEqual(as(BAR, 0));
    // Someone moved in a shot that doesn't show them isn't in its picture.
    expect(as(withMoved(BAR, "shot_04", person("ben", [1, 1])), 3)).toEqual(as(BAR, 3));
  });

  it("has the rest of the shot's record", () => {
    const said = { ...BAR, shots: { ...BAR.shots, shot_01: { ...BAR.shots.shot_01, doing: { sal: "Waits" } } } };
    expect(as(said, 0)).not.toEqual(as(BAR, 0));
  });

  it("is other in every shot with another extra, or another prop", () => {
    const extras = { ...BAR, extras: STAGING.extras };
    const props = { ...BAR, props: STAGING.props };
    for (const next of [extras, props]) {
      expect(SHOTS.some((_, index) => sameValue(as(next, index), as(BAR, index)))).toBe(false);
    }
  });
});
