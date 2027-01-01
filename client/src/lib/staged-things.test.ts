import { describe, expect, it } from "vitest";

import { PLACED, STAGE, STAGING } from "@/test/stage";

import type { BoxPart, PlacedProp, SetPart, Spot, Staging, StagingParts } from "./api";
import { peopleIn } from "./staged-people";
import {
  extraAdded,
  extraRemoved,
  extraSet,
  freeSpot,
  keysOf,
  propAdded,
  propMoved,
  propRaised,
  propRemoved,
  propSet,
  propSized,
  propsIn,
  propsLeft,
  propTurned,
  underside,
  whichOf,
} from "./staged-things";
import { beyond, footprintOf, footprints } from "./staging";

const box = (name: string, center: BoxPart["center"], size: BoxPart["size"], prop: string | null = null): BoxPart => ({
  kind: "box", name, center, size, turn: 0, colour: "#808080", glow: false, prop,
});

/** The shared scene's parts, for a bible that has a cup too, which isn't placed. */
const CUP = box("Cup", [2, 3, 0.15], [0.3, 0.3, 0.3], "cup");
const PARTS: StagingParts = { ...STAGE.parts, unplaced: [CUP] };
const ROOM = PARTS.room.size;

const withProps = (...props: PlacedProp[]): Staging => ({ ...STAGING, props });
const placed = (prop: string, center: PlacedProp["center"], size: PlacedProp["size"] = [0.2, 0.2, 0.2]): PlacedProp => ({
  prop, center, size, turn: 0, colour: "#123456",
});
const withParts = (...parts: SetPart[]): StagingParts => ({ ...PARTS, parts });

describe("the extras", () => {
  it("are in every shot after its characters, in the colour the parts give them", () => {
    const next = extraAdded(STAGING, { ...PARTS, extra_colour: "#abcdef" });
    for (const shot of ["shot_01", "shot_02"]) {
      const people = peopleIn(next, next.shots[shot].moved, { ...PARTS, extra_colour: "#abcdef" }, shot);
      expect(people.map(({ name }) => name)).toEqual(["Mara", "visitor", "extra 1"]);
      expect(people[2]).toMatchObject({ character: null, colour: "#abcdef", facing: 180, position: next.extras[1].position });
      expect(PARTS.bodies[people[2].body].pose).toBe("standing");
      expect(keysOf(people)).toEqual(["person/mara", "extra/0", "extra/1"]);
    }
    expect(["person/mara", "extra/1", "prop/0", "camera"].map(whichOf)).toEqual([
      null, { of: "extra", index: 1 }, { of: "prop", index: 0 }, null,
    ]);
  });

  it("are added by the first number that's free, each where there's room", () => {
    let staging = STAGING;
    for (let more = 0; more < 4; more++) staging = extraAdded(staging, PARTS);
    expect(staging.extras.map(({ name }) => name)).toEqual(["visitor", "extra 1", "extra 2", "extra 3", "extra 4"]);
    const fewer = extraRemoved(staging, 2);
    expect(fewer.extras.map(({ name }) => name)).toEqual(["visitor", "extra 1", "extra 3", "extra 4"]);
    expect(extraAdded(fewer, PARTS).extras.at(-1)!.name).toBe("extra 2");

    const spots = staging.extras.slice(1).map(({ position }) => position);
    const people = [...staging.cast, ...staging.extras, ...staging.shots.shot_02.moved].map(({ position }) => position);
    const things = footprints(PARTS.parts).filter(({ hangs }) => !hangs);
    for (const spot of spots) {
      const others = people.filter((each) => each !== spot);
      expect(Math.min(...others.map(([x, y]) => Math.hypot(x - spot[0], y - spot[1])))).toBeGreaterThanOrEqual(0.6);
      expect(Math.min(...things.map((thing) => beyond(thing, spot)))).toBeGreaterThanOrEqual(0.25);
    }
  });

  it("are placed anew one at a time", () => {
    const two = extraAdded(STAGING, PARTS);
    const next = extraSet(two, 1, (from) => ({ ...from, facing: 90, position: [1, 1] }));
    expect(next.extras[0]).toBe(two.extras[0]);
    expect(next.extras[1]).toEqual({ ...two.extras[1], facing: 90, position: [1, 1] });
    expect([next.cast, next.props, next.shots]).toEqual([two.cast, two.props, two.shots]);
  });
});

describe("where something new is put", () => {
  const empty: Staging = { ...STAGING, cast: [], extras: [], props: [], shots: {} };

  it("is the middle of the room, or as close to it as there's room", () => {
    expect(freeSpot(empty, withParts())).toEqual([2, 3]);
    const table = withParts(box("table", [2, 3, 0.4], [1, 2, 0.8]));
    const [x, y] = freeSpot(empty, table);
    expect(y).toBe(3);
    expect(Math.abs(x - 2)).toBeCloseTo(0.8, 6);
  });

  it("isn't kept away by a rug, nor by what hangs overhead", () => {
    const parts = withParts(box("rug", [2, 3, 0.01], [3, 3, 0.02]), box("lamp", [2, 3, 2.6], [1, 1, 0.3]));
    expect(freeSpot(empty, parts)).toEqual([2, 3]);
  });

  it("is the middle of a full room, and on top of what's there for a prop", () => {
    const parts = { ...withParts(box("stage", [2, 3, 0.25], [4, 6, 0.5])), unplaced: [CUP] };
    expect(freeSpot(empty, parts)).toEqual([2, 3]);
    expect(propAdded(empty, "cup", parts).props[0].center).toEqual([2, 3, 0.65]);
  });
});

describe("the placed props", () => {
  it("are drawn as the parts have them, for the staging they gave", () => {
    expect(propsIn(STAGING.props, PARTS)).toEqual(PLACED);
  });

  it("are drawn where the staging has them now, in its size and colour", () => {
    const props = [placed("cup", [1, 1, 0.1]), placed("gone", [1, 2, 0.1])];
    expect(propsIn(props, PARTS)).toEqual([
      { ...CUP, center: [1, 1, 0.1], size: [0.2, 0.2, 0.2], colour: "#123456" },
      // One the bible doesn't have any more goes by its ID.
      { ...CUP, name: "gone", prop: "gone", center: [1, 2, 0.1], size: [0.2, 0.2, 0.2], colour: "#123456" },
    ]);
  });

  it("are added as the server first places them, where there's room", () => {
    expect(propsLeft(STAGING.props, PARTS)).toEqual([CUP]);
    const next = propAdded(STAGING, "cup", PARTS);
    const { center, ...rest } = next.props[1];
    expect(rest).toEqual({ prop: "cup", size: CUP.size, turn: CUP.turn, colour: CUP.colour });
    expect(center[2]).toBe(0.15);
    expect(center.slice(0, 2)).toEqual(freeSpot(STAGING, PARTS));
    expect(propsLeft(next.props, PARTS)).toEqual([]);
  });

  it("come back as the page opened with them, once removed", () => {
    const moved = propMoved(STAGING, 0, [-1, 0], PARTS);
    const without = propRemoved(moved, 0);
    expect(without.props).toEqual([]);
    expect(propsLeft(without.props, PARTS).map(({ prop }) => prop)).toEqual(["radio", "cup"]);
    expect(propAdded(without, "radio", PARTS).props).toEqual(STAGING.props);
  });

  it("come back at their place in the list, before what was added since", () => {
    const names = ["cup", "radio", "book"];
    const small = (prop: string, x: number) => box(prop, [x, 1, 0.1], [0.2, 0.2, 0.2], prop);
    const parts = { ...withParts(...names.map((prop, x) => small(prop, 1 + x))), unplaced: [small("hat", 2)] };
    const opened = withProps(...names.map((prop, x) => placed(prop, [1 + x, 1, 0.1])));
    const order = (staging: Staging) => staging.props.map(({ prop }) => prop);
    for (const [index, prop] of names.entries()) expect(order(propAdded(propRemoved(opened, index), prop, parts))).toEqual(names);
    const two = propAdded(propRemoved(propRemoved(opened, 2), 1), "hat", parts);
    expect(order(propAdded(two, "book", parts))).toEqual(["cup", "book", "hat"]);
    expect(order(propAdded(propAdded(two, "book", parts), "radio", parts))).toEqual(["cup", "radio", "book", "hat"]);
  });
});

describe("a prop moved over the floor", () => {
  /** How high the staging's first prop stands once it's moved to a spot. */
  const stands = (staging: Staging, [x, y]: Spot, parts = PARTS) => {
    const [from] = staging.props;
    return underside(propMoved(staging, 0, [x - from.center[0], y - from.center[1]], parts).props[0]);
  };

  it("stands on what's there: from the cabinet onto the bench, and onto the floor beside it", () => {
    expect(underside(STAGING.props[0])).toBe(1);
    expect(stands(STAGING, [3.3, 2.6])).toBe(0.45);
    expect(stands(STAGING, [2, 2.6])).toBe(0);
    // Back from there onto the cabinet, and onto another prop on it.
    const floor = withProps(placed("cup", [2, 2.6, 0.1]), STAGING.props[0]);
    expect(stands(floor, [2.5, 4.6])).toBe(1);
    expect(stands(floor, [2.9, 4.4])).toBe(1.3);
  });

  it("doesn't get onto what hangs, nor onto what has no room over it", () => {
    const floor = withProps(placed("cup", [1, 1, 0.1]));
    // Under the lamp, and where the post is, for one that fits on it and one that doesn't.
    expect(stands(floor, [2, 3.4])).toBe(0);
    expect(stands(floor, [0.7, 3.6])).toBe(2.2);
    expect(stands(withProps(placed("cup", [1, 1, 0.5], [0.2, 0.2, 1])), [0.7, 3.6])).toBe(0);
  });

  it("keeps its height under a table, and wherever it's held over the floor", () => {
    const parts = withParts(box("table top", [2, 3, 0.7], [2, 1, 0.1]), box("bench", [2, 5, 0.2], [2, 0.5, 0.4]));
    const bag = withProps(placed("cup", [2, 3, 0.1]));
    expect(stands(bag, [2.5, 3.1], parts)).toBe(0);
    expect(stands(bag, [2, 1], parts)).toBe(0);
    expect(stands(withProps(placed("cup", [1, 1, 1.2])), [2, 5], parts)).toBe(1.1);
  });

  it("stays under what stands on it, which it doesn't get onto", () => {
    const table = placed("table", [2, 3, 0.375], [1.2, 0.8, 0.75]);
    const vase = placed("vase", [2.3, 3, 0.9], [0.1, 0.1, 0.3]);
    for (const by of [0.1, 0.3, 0.5]) {
      const next = propMoved(withProps(table, vase), 0, [by, 0], withParts());
      expect([underside(next.props[0]), next.props[1]]).toEqual([0, vase]);
    }
  });

  it("passes under a lamp or a shelf that's over a table, and moves along one it's on", () => {
    const [lamp, shelf] = [box("lamp", [2.5, 3, 1.75], [0.4, 0.4, 0.3]), box("shelf", [1, 3, 1.5], [1, 0.4, 0.04])];
    const parts = withParts(box("table", [2, 3, 0.36], [3, 1, 0.72]), lamp, shelf);
    const cup = withProps(placed("cup", [1.8, 3, 0.77], [0.1, 0.1, 0.1]));
    expect(stands(cup, [2.5, 3], parts)).toBe(0.72);
    expect(stands(cup, [1, 3], parts)).toBe(0.72);
    expect(stands(withProps(placed("cup", [0.8, 3, 1.57], [0.1, 0.1, 0.1])), [1.2, 3], parts)).toBe(1.52);
  });

  it("stays as far into the floor as it is", () => {
    const sunk = withProps(placed("rock", [2, 3, 0.1], [0.8, 0.8, 0.8]));
    expect(stands(sunk, [1, 3], withParts())).toBe(-0.3);
    expect(underside(propSized(sunk.props[0], [1, 0.8, 0.8], ROOM))).toBe(-0.3);
  });

  it("stays off the walls by half its shorter side", () => {
    const wide = withProps(placed("cup", [2, 3, 0.1], [0.4, 0.2, 0.2]));
    expect(propMoved(wide, 0, [-9, 9], PARTS).props[0].center.slice(0, 2)).toEqual([0.1, 5.9]);
    const huge = withProps(placed("cup", [2, 3, 0.1], [9, 9, 0.2]));
    expect(propMoved(huge, 0, [1, 1], PARTS).props[0].center.slice(0, 2)).toEqual([2, 3]);
  });
});

describe("a prop changed by its fields", () => {
  const [radio] = STAGING.props;

  it("keeps its underside where it is as it's made higher, and stays under the ceiling", () => {
    expect(propSized(radio, [0.4, 0.3, 0.8], ROOM)).toEqual({ ...radio, size: [0.4, 0.3, 0.8], center: [2.9, 4.4, 1.4] });
    const high = propSized(radio, [0.4, 0.3, 2.5], ROOM);
    expect([underside(high), high.center[2]]).toEqual([0.5, 1.75]);
    // Only what's changed is held to what there can be: a letter stays as thin as it is.
    const letter = placed("letter", [1, 1, 0.0015], [0.2, 0.1, 0.003]);
    expect(propSized(letter, [0.3, 0.1, 0.003], ROOM).size).toEqual([0.3, 0.1, 0.003]);
    // No larger than the room, and never nothing.
    expect(propSized(radio, [99, 0.001, 99], ROOM).size).toEqual([6, 0.01, 3]);
  });

  it("is raised as high as there's room, and turned by fives", () => {
    expect(propRaised(radio, 0.5, ROOM).center).toEqual([2.9, 4.4, 0.65]);
    expect(underside(propRaised(radio, 9, ROOM))).toBe(2.7);
    expect(underside(propRaised(radio, -1, ROOM))).toBe(0);
    expect(propTurned(radio, 363)).toEqual({ ...radio, turn: 5 });
  });

  it("leaves the others as they are", () => {
    const staging = withProps(radio, placed("cup", [1, 1, 0.1]));
    const next = propSet(staging, 1, (from) => ({ ...from, colour: "#ffffff" }));
    expect(next.props[0]).toBe(radio);
    expect(next.props[1]).toEqual({ ...staging.props[1], colour: "#ffffff" });
    expect(beyond(footprintOf(propsIn(next.props, PARTS)[1]), [1, 1])).toBe(0);
  });
});
