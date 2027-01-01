import { describe, expect, it } from "vitest";

import { RULES } from "@/test/rules";
import { SET, STAGE } from "@/test/stage";

import type { LocationSet, Point, SetShape, SetSign } from "./api";
import {
  doneWith,
  goesWith,
  namesOf,
  partsOf,
  roomOf,
  roomPartOf,
  roomSized,
  setWith,
  shapeAdded,
  shapesAt,
  shapesCopied,
  shapeSized,
  shapesMoved,
  shapesRaised,
  shapesRemoved,
  shapesTurned,
  signChanged,
  signMoved,
  signOutline,
  signRemoved,
  supportUnder,
  touches,
  type Change,
} from "./set";

const box = (name: string, center: Point, size: Point, turn = 0): SetShape => ({
  ...{ name, kind: "box", center, size, turn, colour: "#6b4528", glow: false },
});
const cylinder = (name: string, center: Point, across: number, height: number): SetShape => ({
  ...box(name, center, [across, across, height]),
  kind: "cylinder",
});

/** A bar, 5 m wide, 8 m deep and 3 m high. */
const NAMES = ["rug", "leg", "table", "lamp", "cup", "counter", "radio", "stool", "stool", "bench", "back", "shelf"] as const;
const BAR: LocationSet = {
  room: { width: 5, depth: 8, height: 3 },
  surfaces: { walls: "#8a8178", ceiling: "#5c5854", floor: "#5a524b" },
  shapes: [
    box("rug", [2.5, 4, 0.005], [2.4, 2, 0.01]),
    cylinder("leg", [2.5, 4, 0.355], 0.12, 0.69),
    // Its top is 0.75 m high, and its middle over its leg, which ends 5 mm under it.
    box("table", [2.5, 4, 0.73], [0.8, 1.4, 0.04]),
    cylinder("lamp", [2.5, 4, 2.5], 0.4, 0.3),
    cylinder("cup", [2.5, 4.5, 0.8], 0.08, 0.1),
    box("counter", [0.5, 3, 0.525], [0.6, 4, 1.05]),
    box("radio", [0.5, 2, 1.2], [0.4, 0.3, 0.3]),
    cylinder("stool", [1.2, 2, 0.39], 0.38, 0.78),
    cylinder("stool", [1.2, 3, 0.39], 0.38, 0.78),
    box("bench", [4.6, 6, 0.225], [0.5, 1.4, 0.45]),
    box("back", [4.9, 6, 0.55], [0.1, 1.4, 1.1]),
    box("shelf", [4.9, 2, 1.6], [0.2, 1.2, 0.03]),
  ],
  signs: [],
  cameras: [],
  look: "",
};
const named = (name: (typeof NAMES)[number], nth = 0) =>
  BAR.shapes.flatMap((shape, index) => (shape.name === name ? [index] : []))[nth];
const TABLE = named("table");
const ROOM = roomOf(BAR);
const namesAt = (places: number[], set = BAR) => places.map((index) => set.shapes[index].name);
/** A shape with what goes along with it by itself. */
const whole = (name: (typeof NAMES)[number], set = BAR) => {
  const lead = named(name);
  return { lead, with: goesWith(set.shapes, lead, ROOM) };
};
const alone = (name: (typeof NAMES)[number]) => ({ lead: named(name), with: [] });
const centerOf = (set: LocationSet, name: (typeof NAMES)[number]) => set.shapes[named(name)].center;

describe("shapesAt", () => {
  it("has what's over a spot, the topmost first, and then what's under it", () => {
    expect(namesAt(shapesAt(BAR.shapes, [2.5, 4], 0))).toEqual(["lamp", "table", "leg", "rug"]);
  });

  it("goes by how a box is turned", () => {
    const turned = [box("plank", [2, 2, 0.5], [2, 0.2, 0.1], 45)];
    // Turned clockwise, its right end is nearer the entrance.
    expect(shapesAt(turned, [2.5, 1.5], 0)).toEqual([0]);
    expect(shapesAt(turned, [2.5, 2.5], 0)).toEqual([]);
  });

  it("reaches what's beside a spot, the nearest first, after what's there", () => {
    expect(namesAt(shapesAt(BAR.shapes, [1.45, 2.05], 0.3))).toEqual(["stool"]);
    expect(namesAt(shapesAt(BAR.shapes, [0.75, 2], 0.3))).toEqual(["counter", "radio", "stool"]);
  });
});

describe("goesWith", () => {
  it("takes along what stands on a thing, and its legs", () => {
    expect(namesAt(goesWith(BAR.shapes, TABLE, ROOM))).toEqual(["leg", "cup"]);
    expect(namesAt(goesWith(BAR.shapes, named("counter"), ROOM))).toEqual(["radio"]);
  });

  it("takes nothing along with what hangs overhead", () => {
    expect(goesWith([box("beam", [2, 2, 2.3], [3, 0.3, 0.2]), box("flag", [2, 2, 2.5], [0.2, 0.2, 0.2])], 0, ROOM)).toEqual([]);
  });

  it("takes nothing along with what stands on another, nor with a rug", () => {
    for (const name of ["radio", "cup", "rug", "stool"] as const) expect(goesWith(BAR.shapes, named(name), ROOM)).toEqual([]);
    // Nor what's only a little wider than what stands on it.
    expect(goesWith([box("stand", [2, 2, 0.25], [0.5, 0.5, 0.5]), box("vase", [2, 2, 0.6], [0.4, 0.4, 0.2])], 1, ROOM)).toEqual([]);
  });

  it("takes no mat along from under what stands on it", () => {
    expect(goesWith([box("mat", [2, 2, 0.01], [0.25, 0.25, 0.02]), cylinder("stool", [2, 2, 0.4], 0.4, 0.76)], 1, ROOM)).toEqual([]);
  });

  it("takes along four legs at the corners, and something on feet of its own", () => {
    const corners: Point[] = [[2.15, 3.35, 0.35], [2.85, 3.35, 0.35], [2.15, 4.65, 0.35], [2.85, 4.65, 0.35]];
    const shapes = [
      ...corners.map((at) => box("leg", at, [0.05, 0.05, 0.7])),
      box("top", [2.5, 4, 0.72], [0.8, 1.4, 0.04]),
      box("foot", [2.4, 4, 0.76], [0.04, 0.1, 0.04]),
      box("foot", [2.6, 4, 0.76], [0.04, 0.1, 0.04]),
      box("screen", [2.5, 4, 1], [0.6, 0.1, 0.44]),
    ];
    expect(goesWith(shapes, 4, ROOM)).toEqual([0, 1, 2, 3, 5, 6, 7]);
    // A leg by itself is only that.
    expect(goesWith(shapes, 0, ROOM)).toEqual([]);
  });

  it("takes along the plate that a table's pole stands on", () => {
    const shapes = [cylinder("plate", [2, 2, 0.015], 0.4, 0.03), cylinder("pole", [2, 2, 0.365], 0.06, 0.67), cylinder("top", [2, 2, 0.72], 0.7, 0.04)];
    expect(goesWith(shapes, 2, ROOM)).toEqual([0, 1]);
  });
});

describe("goesWith, by default", () => {
  it("leaves a window or a door in the wall where it is, and offers it", () => {
    // Either wall, and the back one; the window's sill is as high as the counter.
    const shapes = [
      box("counter", [0.3, 3, 0.45], [0.6, 2, 0.9]),
      box("window", [0.02, 3, 1.5], [0.04, 1.2, 1.2]),
      box("sink", [0.3, 3, 0.915], [0.4, 0.5, 0.03]),
      box("bar", [4.7, 3, 0.45], [0.6, 2, 0.9]),
      box("hatch", [4.96, 3, 1.5], [0.08, 1.2, 1.2]),
      box("dresser", [2.5, 7.7, 0.45], [2, 0.6, 0.9]),
      box("mirror", [2.5, 7.97, 1.5], [1.2, 0.06, 1.2]),
      box("bench", [2.5, 0.25, 0.225], [2, 0.5, 0.45]),
      box("letterbox", [2.5, 0.03, 0.6], [0.4, 0.06, 0.3]),
    ];
    const both = (name: string) => {
      const index = shapes.findIndex((each) => each.name === name);
      return [goesWith(shapes, index, ROOM), touches(shapes, index, ROOM)].map((places) => places.map((each) => shapes[each].name));
    };
    expect(both("counter")).toEqual([["sink"], ["window"]]);
    expect(both("bar")).toEqual([[], ["hatch"]]);
    expect(both("dresser")).toEqual([[], ["mirror"]]);
    expect(both("bench")).toEqual([[], ["letterbox"]]);
  });

  it("takes the back of a bench along, though it's against the wall", () => {
    const shapes = [box("bench", [4.7, 6, 0.225], [0.6, 1.4, 0.45]), box("back", [4.95, 6, 0.75], [0.1, 1.4, 0.6])];
    expect(goesWith(shapes, 0, ROOM)).toEqual([1]);
  });

  it("takes what's over it in an even stack, and not what's under it", () => {
    const crates = [0, 1, 2].map((each) => box("crate", [2, 2, 0.25 + each * 0.5], [0.5, 0.5, 0.5]));
    expect(crates.map((_, index) => goesWith(crates, index, ROOM))).toEqual([[1, 2], [2], []]);
  });

  it("takes legs that end 3 cm under the top, however that's worked out", () => {
    for (const [leg, top] of [[0.7, 0.73], [0.42, 0.45], [0.72, 0.75], [1.02, 1.05]]) {
      const shapes = [box("leg", [2, 2, leg / 2], [0.1, 0.1, leg]), box("top", [2, 2, top + 0.02], [1, 1, 0.04])];
      expect(goesWith(shapes, 1, ROOM), `${leg} under ${top}`).toEqual([0]);
    }
  });
});

it("offers what only touches a thing, or what goes along with it", () => {
  expect(namesAt(touches(BAR.shapes, named("bench"), ROOM))).toEqual(["back"]);
  expect(namesAt(touches(BAR.shapes, TABLE, ROOM))).toEqual(["rug"]);
  expect(touches(BAR.shapes, named("shelf"), ROOM)).toEqual([]);
  // Turned, the corner of one comes as near as the other's side.
  // 3 cm apart, which the sums don't quite come to.
  expect(touches([box("one", [0.35, 2, 0.5], [0.7, 1, 1]), box("other", [1.23, 2, 0.5], [1, 1, 1])], 0, ROOM)).toEqual([1]);
  const shapes = [box("one", [2, 2, 0.5], [1, 1, 1], 45), box("other", [3.22, 2, 0.5], [1, 1, 1]), box("far", [3.3, 2, 0.5], [1, 1, 1])];
  expect(touches(shapes, 0, ROOM)).toEqual([1]);
});

describe("shapesMoved", () => {
  it("takes what goes along as far, and leaves the rest as it was", () => {
    const moved = shapesMoved(BAR, whole("table"), [3, 4]);
    expect(centerOf(moved, "table")).toEqual([3, 4, 0.73]);
    expect(centerOf(moved, "cup")).toEqual([3, 4.5, 0.8]);
    expect(centerOf(moved, "leg")).toEqual([3, 4, 0.355]);
    const rest = (set: LocationSet) => set.shapes.filter((_, index) => ![TABLE, named("leg"), named("cup")].includes(index));
    expect(rest(moved)).toEqual(rest(BAR));
  });

  it("puts what stood on something on what's under it there, or on the floor", () => {
    expect(centerOf(shapesMoved(BAR, alone("radio"), [2.5, 3.6]), "radio")).toEqual([2.5, 3.6, 0.9]);
    expect(centerOf(shapesMoved(BAR, alone("radio"), [4, 4]), "radio")).toEqual([4, 4, 0.15]);
  });

  it("leaves on the floor what stood on it, so a stool goes under a table", () => {
    expect(centerOf(shapesMoved(BAR, alone("stool"), [2.5, 4.4]), "stool")).toEqual([2.5, 4.4, 0.39]);
  });

  it("keeps the height of what's fixed to a wall", () => {
    expect(centerOf(shapesMoved(BAR, alone("shelf"), [4.9, 6]), "shelf")).toEqual([4.9, 6, 1.6]);
  });

  it("keeps each one's middle in the room", () => {
    expect(centerOf(shapesMoved(BAR, alone("stool"), [-2, 9]), "stool")).toEqual([0, 8, 0.39]);
    const booth = { lead: named("bench"), with: [named("back")] };
    const moved = shapesMoved(BAR, booth, [6, 6]);
    expect([centerOf(moved, "bench")[0], centerOf(moved, "back")[0]]).toEqual([4.7, 5]);
    // One that a model put outside goes no farther out, and isn't pulled in by another.
    const outside = { ...BAR, shapes: BAR.shapes.map((shape) => (shape.name === "back" ? { ...shape, center: [5.1, 6, 0.55] as Point } : shape)) };
    expect(centerOf(shapesMoved(outside, booth, [4.9, 6]), "bench")[0]).toBe(4.6);
  });

  it("leaves the side it isn't moved along exactly as it was", () => {
    const odd = { ...BAR, shapes: [box("crate", [1.2345, 2.3456, 0.25], [0.5, 0.5, 0.5])] };
    expect(shapesMoved(odd, { lead: 0, with: [] }, [1.2345, 3]).shapes[0].center).toEqual([1.2345, 3, 0.25]);
  });
});

describe("a platform", () => {
  const LEGS: Point[] = [[1.65, 5.35, 0.655], [2.35, 5.35, 0.655], [1.65, 6.65, 0.655], [2.35, 6.65, 0.655]];
  /** At the back, 30 cm high, with a table on four legs, a cup on that, and a stool. */
  const STAGE: LocationSet = {
    ...BAR,
    shapes: [
      box("stage", [2.5, 6, 0.15], [5, 4, 0.3]),
      ...LEGS.map((at) => box("leg", at, [0.05, 0.05, 0.71])),
      box("table", [2, 6, 1.03], [0.8, 1.4, 0.04]),
      cylinder("cup", [2, 6.3, 1.1], 0.1, 0.1),
      cylinder("stool", [4, 6, 0.525], 0.38, 0.45),
    ],
  };
  const table = { lead: 5, with: [1, 2, 3, 4, 6] };
  const stool = { lead: 7, with: [] };
  const heights = (set: LocationSet) => set.shapes.map(({ center }) => center[2]);

  it("has what stands on it moved about there as on the floor", () => {
    expect(goesWith(STAGE.shapes, 5, ROOM)).toEqual(table.with);
    // Under the table, and the table over the stool.
    expect(shapesMoved(STAGE, stool, [2, 6]).shapes[7].center).toEqual([2, 6, 0.525]);
    expect(heights(shapesMoved(STAGE, table, [4, 6]))).toEqual(heights(STAGE));
  });

  it("is left for the floor by a table as it stands, on its feet", () => {
    expect(heights(shapesMoved(STAGE, table, [2, 2])).map(toCm)).toEqual([0.15, ...LEGS.map(() => toCm(0.355)), 0.73, 0.8, toCm(0.525)]);
  });

  it("has a table put on it whole, on its legs, and only while it isn't on it", () => {
    const before = shapesMoved(shapesMoved(STAGE, table, [2, 2]), table, [2, 6]);
    expect(before.shapes[5].center[2]).toBe(0.73);
    const on = supportUnder(before, table);
    expect(on).toEqual({ name: "stage", height: 0.3 });
    expect(setWith(before, table, [{ onto: on!.height }])).toEqual(STAGE);
    expect(supportUnder(STAGE, table)).toBeNull();
  });

  it("has the legs there reach from it", () => {
    const raised = shapesRaised(STAGE, table, 1.2);
    expect(raised.shapes[1].size[2]).toBe(0.9);
    expect(toCm(raised.shapes[1].center[2] - 0.45)).toBe(0.3);
  });
});

it("takes what's ticked beside something down with it no lower than the floor", () => {
  const set = { ...BAR, shapes: [box("counter", [2, 2, 0.45], [2, 0.6, 0.9]), box("toaster", [2.85, 2, 1], [0.3, 0.3, 0.2]), box("fridge", [3.3, 2, 0.9], [0.6, 0.6, 1.8])] };
  const both = { lead: 1, with: [2] };
  expect(shapesMoved(set, both, [2.5, 6]).shapes.slice(1).map(({ center }) => center)).toEqual([[2.5, 6, 0.1], [2.95, 6, 0.9]]);
  expect(shapesRaised(set, both, 0).shapes.slice(1).map(({ center }) => center[2])).toEqual([0.1, 0.9]);
});

describe("what something stands on where it's moved to", () => {
  /** A radio on a counter, moved to the middle of the floor, where these are: how high it stands there. */
  const radioOver = (counter: number, ...there: SetShape[]) => {
    const shapes = [...there, box("counter", [0.5, 3, counter / 2], [0.6, 4, counter]), box("radio", [0.5, 2, counter + 0.15], [0.4, 0.3, 0.3])];
    const lead = there.length + 1;
    return toCm(shapesMoved({ ...BAR, shapes }, { lead, with: [] }, [2.5, 4]).shapes[lead].center[2] - 0.15);
  };
  const board = (under: number) => box("board", [2.5, 4, under + 0.02], [1, 1, 0.04]);

  it("is the highest thing there, in whichever order they're listed", () => {
    expect(radioOver(1, board(0.7), board(0.3))).toBe(0.74);
    expect(radioOver(1, board(0.3), board(0.7))).toBe(0.74);
  });

  it("isn't what it fits under as high as it is, nor what hangs overhead", () => {
    expect(radioOver(1.05, board(1.4))).toBe(0);
    expect(radioOver(1.05, board(1.3))).toBe(1.34);
    // A lamp over a table isn't stood on, however low what's moved stands.
    expect(radioOver(0.5, board(1.25))).toBe(0);
    expect(radioOver(2, board(2.1))).toBe(0);
  });

  it("is the floor for a top whose legs stay behind", () => {
    expect(centerOf(shapesMoved(BAR, alone("table"), [4, 6]), "table")).toEqual([4, 6, 0.02]);
  });
});

it("puts something on what's under it, with what's beside it no lower than the floor", () => {
  const shapes = [box("shelf", [2, 2, 1.5], [0.5, 0.3, 0.04]), box("case", [2.4, 2, 0.9], [0.3, 0.3, 1.8]), box("table", [2, 2, 0.375], [0.6, 0.6, 0.75])];
  const set = { ...BAR, shapes };
  const both = { lead: 0, with: [1] };
  const on = supportUnder(set, both);
  expect(on).toEqual({ name: "table", height: 0.75 });
  expect(setWith(set, both, [{ onto: 0.75 }]).shapes.map(({ center }) => toCm(center[2]))).toEqual([0.77, 0.9, toCm(0.375)]);
  // It's on what's 3 cm lower, as nearly as a model puts it.
  expect(supportUnder({ ...BAR, shapes: [box("table", [2, 2, 0.35], [1, 1, 0.7]), box("tray", [2, 2, 0.75], [0.4, 0.4, 0.04])] }, { lead: 1, with: [] })).toBeNull();
  // What doesn't fit under a shelf can be put on it.
  const low = [box("shelf", [2, 2, 1.32], [1, 0.4, 0.04]), box("radio", [2, 2, 1.2], [0.4, 0.3, 0.3])];
  expect(supportUnder({ ...BAR, shapes: low }, { lead: 1, with: [] })).toEqual({ name: "shelf", height: 1.34 });
});

it("turns what goes along round the middle of what's turned, by as much", () => {
  const turned = shapesTurned(BAR, whole("table"), 90);
  expect(turned.shapes[TABLE]).toEqual({ ...BAR.shapes[TABLE], turn: 90 });
  // Half a metre behind its middle before, and on its right after.
  expect(turned.shapes[named("cup")]).toEqual({ ...BAR.shapes[named("cup")], center: [3, 4, 0.8], turn: 90 });
  expect(shapesTurned(turned, whole("table", turned), 0)).toEqual(BAR);
});

describe("shapeSized", () => {
  it("keeps a thing's underside and its other measures, and takes up what stands on it", () => {
    const counter = named("counter");
    const sized = shapeSized(BAR, whole("counter"), [0.6, 4, 1.15]);
    expect(sized.shapes[counter]).toEqual({ ...BAR.shapes[counter], size: [0.6, 4, 1.15], center: [0.5, 3, 0.575] });
    expect(centerOf(sized, "radio")).toEqual([0.5, 2, 1.3]);
    // Without it, it stays.
    expect(centerOf(shapeSized(BAR, alone("counter"), [0.6, 4, 1.15]), "radio")).toEqual([0.5, 2, 1.2]);
  });

  it("holds what's changed to the room, and leaves a measure outside it that isn't", () => {
    const wide = { ...BAR, shapes: [box("wall", [2.5, 4, 1], [12, 0.1, 2])] };
    expect(shapeSized(wide, { lead: 0, with: [] }, [12, 20, 9]).shapes[0].size).toEqual([12, 8, 3]);
    expect(shapeSized(wide, { lead: 0, with: [] }, [12, 0, 2]).shapes[0].size).toEqual([12, 0.01, 2]);
    // The radio comes to the ceiling first.
    const sized = shapeSized(BAR, whole("counter"), [0.6, 4, 2.9]);
    expect([sized.shapes[named("counter")].size[2], centerOf(sized, "radio")[2]]).toEqual([2.7, 2.85]);
  });

  it("leaves the legs of a top that's made thicker as they are", () => {
    const thick = shapeSized(BAR, whole("table"), [0.8, 1.4, 0.1]);
    expect(thick.shapes[named("leg")]).toEqual(BAR.shapes[named("leg")]);
    expect(centerOf(thick, "cup")[2]).toBe(0.86);
  });

  it("leaves a cylinder that was oval as it was, given the width it had", () => {
    const oval = { ...BAR, shapes: [{ ...cylinder("stool", [1, 1, 0.39], 0.4, 0.78), size: [0.4, 0.38, 0.78] as Point }] };
    const alone = { lead: 0, with: [] };
    expect(shapeSized(oval, alone, [0.5, 0.38, 0.78]).shapes[0].size).toEqual([0.5, 0.5, 0.78]);
    // As it's typed: after another width, which had made it round.
    expect(shapeSized(oval, alone, [0.4, 0.5, 0.78])).toEqual(oval);
    expect(shapeSized(oval, alone, [0.4, 0.38, 0.5]).shapes[0].size).toEqual([0.4, 0.38, 0.5]);
  });

  it("makes a cylinder as deep as wide", () => {
    expect(shapeSized(BAR, alone("stool"), [0.5, 0.38, 0.78]).shapes[named("stool")].size).toEqual([0.5, 0.5, 0.78]);
  });
});

describe("shapesRaised", () => {
  it("has the legs of a table reach to it, and takes along what stands on it", () => {
    const raised = shapesRaised(BAR, whole("table"), 0.91);
    expect(centerOf(raised, "table")).toEqual([2.5, 4, 0.93]);
    expect(centerOf(raised, "cup")).toEqual([2.5, 4.5, 1]);
    const { size, center } = raised.shapes[named("leg")];
    // From the floor, where it was.
    expect([size[2], toCm(center[2] - size[2] / 2)]).toEqual([0.89, 0.01]);
  });

  it("goes no higher than the ceiling, nor lower than the floor or than its legs", () => {
    expect(shapesRaised(BAR, alone("radio"), 9).shapes[named("radio")].center[2]).toBe(2.85);
    expect(shapesRaised(BAR, alone("radio"), -1).shapes[named("radio")].center[2]).toBe(0.15);
    // What stands on it stays on it.
    expect(shapesRaised(BAR, whole("counter"), -1)).toEqual(BAR);
    const low = shapesRaised(BAR, whole("table"), 0);
    expect(low.shapes[named("leg")].size[2]).toBe(0.01);
    expect(centerOf(low, "table")[2]).toBeCloseTo(0.05);
  });
});

const toCm = (length: number) => Math.round(length * 100) / 100;

it("has only the legs that stand on something reach", () => {
  // A tray under a shelf, which hangs with it, and one leg of two.
  const set = {
    ...BAR,
    shapes: [box("shelf", [2, 2, 1.02], [1, 0.4, 0.04]), box("drawer", [2, 2, 0.9], [0.4, 0.3, 0.2]), box("post", [2.4, 2, 0.5], [0.05, 0.05, 1])],
  };
  const all = { lead: 0, with: goesWith(set.shapes, 0, ROOM) };
  expect(all.with).toEqual([1, 2]);
  const hung = shapesRaised({ ...set, shapes: set.shapes.slice(0, 2) }, { lead: 0, with: [1] }, 1.2).shapes;
  expect([hung[1].size[2], hung[1].center[2]]).toEqual([0.2, 1.1]);
  // Nor does one so thin that its top is as good as its underside.
  const pad = { ...BAR, shapes: [box("shelf", [2, 2, 1.02], [1, 0.4, 0.04]), box("pad", [2, 2, 0.99], [0.4, 0.3, 0.02])] };
  expect(shapesRaised(pad, { lead: 0, with: [1] }, 1.2).shapes[1].size[2]).toBe(0.02);
});

it("leaves the plate under a table's pole as it is when that reaches, and all of it for the height it has", () => {
  const shapes = [cylinder("plate", [2, 2, 0.015], 0.4, 0.03), cylinder("pole", [2, 2, 0.365], 0.06, 0.67004), cylinder("top", [2, 2, 0.72], 0.7, 0.04)];
  const set = { ...BAR, shapes };
  const group = { lead: 2, with: goesWith(shapes, 2, ROOM) };
  const raised = shapesRaised(set, group, 0.9);
  expect(raised.shapes[0]).toEqual(shapes[0]);
  expect(raised.shapes[1].size[2]).toBeCloseTo(0.87);
  expect(shapesRaised(set, group, 0.7)).toEqual(set);
});

it("says what a thing could be put on, unless it's on it already", () => {
  const under = shapesMoved(BAR, alone("stool"), [2.5, 4.4]);
  expect(supportUnder(under, alone("stool"))).toEqual({ name: "table", height: 0.75 });
  expect(supportUnder(BAR, alone("radio"))).toBeNull();
  expect(supportUnder(BAR, alone("stool"))).toBeNull();
  // Nor a rug, which is as good as the floor, nor what hangs overhead.
  const on = (size: Point, center: Point) => supportUnder({ ...BAR, shapes: [box("mat", center, size), ...BAR.shapes.slice(7, 8)] }, { lead: 1, with: [] });
  expect(on([1, 1, 0.04], [1.2, 2, 0.02])).toBeNull();
  expect(on([1, 1, 0.1], [1.2, 2, 2.1])).toBeNull();
  expect(on([1, 1, 0.06], [1.2, 2, 0.03])).toEqual({ name: "mat", height: 0.06 });
});

describe("shapesCopied", () => {
  it("puts a copy beside what it's of, as high, at the end of the list", () => {
    const { set, group } = shapesCopied(BAR, whole("table"));
    expect(set.shapes.slice(0, BAR.shapes.length)).toEqual(BAR.shapes);
    expect(namesAt([group.lead, ...group.with], set)).toEqual(["table", "leg", "cup"]);
    expect(set.shapes[group.lead]).toEqual({ ...BAR.shapes[TABLE], center: [3.4, 4, 0.73] });
    expect(goesWith(set.shapes, group.lead, ROOM)).toEqual(group.with);
  });

  it("goes behind it where there's no room beside it, and where there's none at all, where its middle stays in", () => {
    const copied = (center: Point, size: Point, room = BAR.room) =>
      shapesCopied({ ...BAR, room, shapes: [box("bar", center, size)] }, { lead: 0, with: [] }).set.shapes[1].center;
    expect(copied([2.5, 2, 0.5], [4, 1, 1])).toEqual([2.5, 3.1, 0.5]);
    expect(copied([2.5, 7, 0.5], [4, 1, 1])).toEqual([2.5, 5.9, 0.5]);
    expect(copied([1.2, 1.5, 0.5], [2.2, 3, 1], { width: 4, depth: 3, height: 3 })).toEqual([3.5, 1.5, 0.5]);
  });

  it("goes the other way at a wall", () => {
    const { set, group } = shapesCopied(BAR, { lead: named("bench"), with: [named("back")] });
    expect(set.shapes[group.lead].center).toEqual([3.9, 6, 0.225]);
    // Also where its middle would still be in the room.
    const wide = { ...BAR, shapes: [box("crate", [3.6, 4, 0.5], [1, 1, 1])] };
    expect(shapesCopied(wide, { lead: 0, with: [] }).set.shapes[1].center).toEqual([2.5, 4, 0.5]);
  });
});

it("puts a new shape where there's room, and takes things out, the rest in the order it was", () => {
  const added = shapeAdded(BAR, "cylinder", RULES.staging.new_shape);
  const { name, kind, center, size } = added.shapes.at(-1)!;
  expect([name, kind, size, center[2]]).toEqual(["cylinder", "cylinder", [0.5, 0.5, 0.75], 0.375]);
  expect(namesAt(shapesAt(BAR.shapes, [center[0], center[1]], 0.2)).filter((each) => each !== "rug")).toEqual([]);
  expect(shapesRemoved(BAR, whole("table")).shapes.map((shape) => shape.name)).toEqual(
    NAMES.filter((each) => !["leg", "table", "cup"].includes(each)),
  );
});

it("tells shapes of the same name apart", () => {
  expect(namesOf(BAR.shapes).filter((name) => /stool|rug/.test(name))).toEqual(["rug", "stool, 1 of 2", "stool, 2 of 2"]);
});

describe("what has been done to one thing", () => {
  const doneTo = (group: { lead: number; with: number[] }, ...changes: Change[]) =>
    setWith(BAR, group, changes.reduce<Change[]>(doneWith, []));

  it("is the same by way of another place", () => {
    const radio = alone("radio");
    const straight = doneTo(radio, { at: [2.5, 3.6] });
    expect(centerOf(straight, "radio")[2]).toBe(0.9);
    // Over the floor, and turned there.
    expect(doneTo(radio, { at: [1.8, 1] }, { turn: 45 }, { at: [2.5, 3.6] })).toEqual(doneTo(radio, { at: [2.5, 3.6] }, { turn: 45 }));
    expect(doneTo(radio, { at: [1.8, 1] }, { at: [0.5, 2] })).toEqual(BAR);
  });

  it("leaves a height set by hand on the way as it is", () => {
    expect(centerOf(doneTo(alone("radio"), { at: [1.8, 1] }, { height: 1.4 }, { at: [2.5, 3.6] }), "radio")).toEqual([2.5, 3.6, 1.55]);
    // As high as the counter it came from, where there's none.
    expect(centerOf(doneTo(alone("radio"), { at: [1.8, 1] }, { height: 1.05 }, { at: [4, 4] }), "radio")).toEqual([4, 4, 1.2]);
  });

  it("comes to what was seen, where how large it is and how high it stands matter to each other", () => {
    const radio = named("radio");
    const changes = (...done: Change[]) => doneTo(alone("radio"), ...done).shapes[radio];
    // Taller than there's room for on the counter, and back there.
    const tall: Change = { size: [0.4, 0.3, 2.5] };
    expect(changes({ at: [4, 4] }, tall, { at: [4, 3] }).size[2]).toBe(2.5);
    // Put on the table, and off it again, it's on the floor.
    expect(changes({ height: 0 }, { at: [2.5, 3.6] }, { onto: 0.75 }, { at: [4, 4] }).center[2]).toBe(0.15);
    // On the shelf it was too tall to go under.
    expect(changes({ size: [0.4, 0.3, 1] }, { at: [4.9, 2] }, { size: [0.4, 0.3, 0.3] }).center[2]).toBe(1.765);
    // Under the ceiling as tall as it was then.
    expect(changes({ size: [0.4, 0.3, 1] }, { height: 2.5 }, { size: [0.4, 0.3, 0.3] }).center[2]).toBe(2.15);
  });

  it("is done again for another group from where it all began", () => {
    const changes: Change[] = [{ at: [3, 4] }, { looks: { name: "desk" } }, { looks: { colour: "#ffffff" } }, { height: 0.91 }];
    const { shapes } = doneTo(alone("table"), ...changes);
    expect(shapes[TABLE]).toMatchObject({ name: "desk", colour: "#ffffff", center: [3, 4, 0.93] });
    expect(shapes.toSpliced(TABLE, 1)).toEqual(BAR.shapes.toSpliced(TABLE, 1));
    expect(centerOf(doneTo(whole("table"), ...changes), "cup")).toEqual([3, 4.5, 1]);
  });
});

it("draws a set as the server does, but for what a staging placed in it", () => {
  expect(partsOf(SET, STAGE.parts, RULES.staging.sign_brightness)).toEqual(STAGE.parts.parts.filter((part) => part.kind !== "box" || part.prop === null));
});

const sign = (name: string, wall: SetSign["wall"], at: Point, size: [number, number]): SetSign => ({
  ...{ name, wall, at, size, image: "main", crop: [0, 0, 1, 1], glow: false },
});
/** The bar with a sign on each of its walls. */
const SIGNED: LocationSet = {
  ...BAR,
  signs: [
    sign("neon", "right", [5, 4, 2], [1.2, 0.6]),
    sign("mirror", "back", [2, 8, 1.6], [1, 0.8]),
    sign("way out", "front", [4.48, 0, 2.7], [1, 0.5]),
    sign("dartboard", "left", [0, 7, 1.7], [0.5, 0.5]),
  ],
};
const [NEON, MIRROR, WAY_OUT] = [0, 1, 2];
const MOST = RULES.staging.max_length;

describe("the signs", () => {
  it("are drawn as the server does, where and as they're now", () => {
    const brightness = RULES.staging.sign_brightness;
    const pictures = (set: LocationSet) => partsOf(set, STAGE.parts, brightness).filter((part) => part.kind === "picture");
    const names = SET.signs.map(({ name }) => name);
    const [poster, clock] = ["poster", "clock"].map((name) => names.indexOf(name));
    const lit = signChanged(signMoved(SET, poster, 2.5, 1.2), poster, { size: [1, 0.8], glow: true });
    const [before, after] = [pictures(SET), pictures(lit)];
    expect(after[poster]).toEqual({ ...before[poster], center: [2.5, before[poster].center[1], 1.2], size: [1, 0.8], brightness: 1 });
    expect(after.toSpliced(poster, 1)).toEqual(before.toSpliced(poster, 1));
    // Each on its own wall, as far off it as before, where a wall is somewhere else.
    const deeper = pictures(roomSized(SET, [5, 7, 3], MOST));
    const moved = ["poster", "neon"].map((name) => deeper[names.indexOf(name)].center.map((each) => Number(each.toFixed(6))));
    expect(moved).toEqual([[1.6, 6.988, 1.7], [4.988, 4.4, 2]]);
    expect(deeper[clock]).toEqual(before[clock]);
    expect(pictures(signRemoved(SET, poster)).map(({ name }) => name)).toEqual(names.filter((name) => name !== "poster"));
    // One whose image isn't made is in the set, and isn't drawn.
    const without = { ...STAGE.parts, parts: STAGE.parts.parts.filter(({ name }) => name !== "clock") };
    expect(partsOf(SET, without, brightness).map(({ name }) => name)).not.toContain("clock");
  });

  it("stop at the ends of their wall, and at the ceiling and the floor", () => {
    expect(signMoved(SIGNED, NEON, 7.9, 2).signs[NEON].at).toEqual([5, 7.4, 2]);
    expect(signMoved(SIGNED, NEON, -3, 9).signs[NEON].at).toEqual([5, 0.6, 2.7]);
    expect(signMoved(SIGNED, MIRROR, 2.456, 0).signs[MIRROR].at).toEqual([2.46, 8, 0.4]);
    // A way it isn't moved stays exactly as it was, past the end of its wall too.
    const odd = signChanged(SIGNED, WAY_OUT, { at: [4.6789, 0, 1.2345] });
    expect(signMoved(odd, WAY_OUT, 4.6789, 1.5).signs[WAY_OUT].at).toEqual([4.6789, 0, 1.5]);
    expect(signMoved(SIGNED, NEON, 7, 1).shapes).toBe(SIGNED.shapes);
  });

  it("are where they were once they're moved off the end of their wall and back", () => {
    for (const long of [0.3, 0.4, 0.55, 0.8, 1.7]) {
      const at = Number((5.1 - long / 2).toFixed(4));
      const set = signChanged(roomSized(SIGNED, [5.1, 8, 3], MOST), MIRROR, { at: [at, 8, 1.6], size: [long, 0.8] });
      expect(signMoved(signMoved(set, MIRROR, 2, 1.6), MIRROR, 9, 1.6).signs[MIRROR].at).toEqual([at, 8, 1.6]);
      const [narrow, wide] = [4.3, 5.1].map((width) => (from: LocationSet) => roomSized(from, [width, 8, 3], MOST));
      expect(wide(narrow(set)).signs[MIRROR].at).toEqual([at, 8, 1.6]);
    }
  });

  it("are as high as they're typed", () => {
    const odd = signChanged(SIGNED, MIRROR, { size: [1, 0.75] });
    expect(signMoved(odd, MIRROR, 2, 1.375).signs[MIRROR].at).toEqual([2, 8, 1.375]);
  });

  it("are pressed on the plan at their wall, after what stands there", () => {
    const outlines = SIGNED.signs.map((each) => signOutline(SIGNED, each));
    const places = (spot: [number, number], reach: number) =>
      shapesAt(BAR.shapes, spot, reach, outlines).map((index) => [...NAMES, ...SIGNED.signs.map(({ name }) => name)][index]);
    expect(places([4.99, 4.5], 0.3)).toEqual(["neon"]);
    expect(places([4.99, 4.7], 0.3)).toEqual(["neon"]);
    expect(places([2, 7.9], 0.2)).toEqual(["mirror"]);
    expect(places([0.3, 1.2], 0.3)).toEqual(["counter"]);
    // Right where both are, what stands before it is first, however low.
    const mat = [box("mat", [2, 7.75, 0.005], [1, 0.5, 0.01])];
    expect(shapesAt(mat, [2, 7.98], 0.2, [signOutline(SIGNED, SIGNED.signs[MIRROR])])).toEqual([0, 1]);
    const behind = signMoved(SIGNED, NEON, 6, 2);
    const over = behind.signs.map((each) => signOutline(behind, each));
    expect(shapesAt(BAR.shapes, [4.94, 6], 0.05, over)).toEqual([named("back"), BAR.shapes.length + NEON]);
  });
});

describe("roomSized", () => {
  const sized = (size: Point, set = SIGNED) => roomSized(set, size, MOST);
  /** What's been moved, by name, and how far. */
  const moves = (set: LocationSet, from = SIGNED) =>
    Object.fromEntries(
      [...from.shapes.map((each, index) => [each.name, each.center, set.shapes[index].center] as const),
        ...from.signs.map((each, index) => [each.name, each.at, set.signs[index].at] as const)]
        .map(([name, was, is]) => [name, is.map((each, axis) => toCm(each - was[axis]))] as const)
        .filter(([, by]) => by.some((each) => each !== 0)),
    );

  it("takes along what's at the wall that moves, and leaves the rest", () => {
    // The bench stands 15 cm off the wall, with its back at it, and the sign's side is at it too.
    expect(moves(sized([6, 8, 3]))).toEqual({ bench: [1, 0, 0], back: [1, 0, 0], shelf: [1, 0, 0], neon: [1, 0, 0], "way out": [1, 0, 0] });
    const withDoor = { ...SIGNED, shapes: [...BAR.shapes, box("back door", [1, 7.98, 1], [0.9, 0.08, 2])] };
    const deeper = sized([5, 9.5, 3], withDoor);
    expect(moves(deeper, withDoor)).toEqual({ "back door": [0, 1.5, 0], mirror: [0, 1.5, 0] });
    expect(deeper.room).toEqual({ width: 5, depth: 9.5, height: 3 });
    expect(deeper.shapes[named("counter")]).toEqual(withDoor.shapes[named("counter")]);
  });

  it("takes along what stands on that, and its legs", () => {
    const [table, leg, cup] = [box("table", [4.5, 1, 0.73], [1, 1, 0.04]), box("leg", [4.2, 1, 0.355], [0.1, 0.1, 0.71]), cylinder("cup", [4.2, 1, 0.8], 0.1, 0.1)];
    const set = { ...BAR, shapes: [leg, table, cup, cylinder("stool", [3.6, 1, 0.3], 0.3, 0.6)] };
    expect(moves(sized([5.5, 8, 3], set), set)).toEqual({ table: [0.5, 0, 0], leg: [0.5, 0, 0], cup: [0.5, 0, 0] });
  });

  it("takes along what's in the wall that moves, a little off it too, and a window with the counter under it", () => {
    // The counter is at the right wall and under the window in the back one, which has a pane 6 cm off it.
    const [counter, window, pane] = [
      box("counter", [4, 7.6, 0.5], [2, 0.8, 1]), box("window", [4, 7.96, 1.5], [1, 0.08, 1]), box("pane", [1, 7.93, 1.5], [1, 0.02, 1]),
    ];
    const set = { ...BAR, shapes: [counter, window, pane] };
    expect(moves(sized([6, 8, 3], set), set)).toEqual({ counter: [1, 0, 0], window: [1, 0, 0] });
    expect(moves(sized([5, 9, 3], set), set)).toEqual({ window: [0, 1, 0], pane: [0, 1, 0], counter: [0, 1, 0] });
    expect(moves(sized([3, 8, 3], set), set)).toEqual({ counter: [-2, 0, 0], window: [-2, 0, 0] });
  });

  it("takes along what hangs from the ceiling, and leaves what stands under it", () => {
    const shapes = [
      cylinder("cord", [2, 2, 2.75], 0.02, 0.5), cylinder("shade", [2, 2, 2.4], 0.4, 0.2), box("fridge", [1, 1, 1.25], [0.6, 0.6, 2.5]),
      box("crate", [1, 1, 2.74], [0.5, 0.5, 0.48]), box("pillar", [4, 4, 1.5], [0.3, 0.3, 3]),
    ];
    const set = { ...SIGNED, shapes };
    const higher = sized([5, 8, 3.6], set);
    // The sign at the ceiling too.
    expect(moves(higher, set)).toEqual({ cord: [0, 0, 0.6], shade: [0, 0, 0.6], pillar: [0, 0, 0.3], "way out": [0, 0, 0.6] });
    // Which still holds it up.
    expect(higher.shapes[4].size).toEqual([0.3, 0.3, 3.6]);
  });

  it("has what reaches from one wall to the other still do so, as it's turned", () => {
    const shapes = [box("step", [2.5, 7, 0.1], [5, 1, 0.2]), box("beam", [2.5, 3, 2.9], [0.2, 5, 0.2], 90), box("plank", [2.5, 5, 0.1], [7, 0.2, 0.2], 45)];
    const set = { ...BAR, shapes };
    const wider = sized([6, 8, 3], set).shapes;
    expect(wider.map(({ size, center }) => [size, center])).toEqual([
      [[6, 1, 0.2], [3, 7, 0.1]], [[0.2, 6, 0.2], [3, 3, 2.9]], [[7, 0.2, 0.2], [2.5, 5, 0.1]],
    ]);
  });

  it("brings in what a smaller room leaves outside, by its middle and with what goes along", () => {
    const smaller = sized([2.6, 8, 3]);
    const along = { bench: [-2.4, 0, 0], back: [-2.4, 0, 0], shelf: [-2.4, 0, 0], neon: [-2.4, 0, 0], "way out": [-2.4, 0, 0] };
    expect(moves(smaller)).toEqual(along);
    // A sign stays on its wall whole, or in the middle of one it's too long for, as does one that has all of it.
    expect([2, 0.6].map((width) => sized([width, 8, 3]).signs[MIRROR].at[0])).toEqual([1.5, 0.3]);
    const across = signChanged(SIGNED, MIRROR, { at: [2.5, 8, 1.6], size: [5, 0.8] });
    expect(sized([6, 8, 3], across).signs[MIRROR].at).toEqual([2.5, 8, 1.6]);
    // What goes with the wall goes no farther than to the other, and then only to have its middle inside.
    const wide = { ...BAR, shapes: [box("sofa", [3.5, 4, 0.4], [3, 1, 0.8])] };
    expect([2, 1].map((width) => sized([width, 8, 3], wide).shapes[0].center[0])).toEqual([1.5, 1]);
    // A table in one piece, by its farthest leg.
    const far = { ...BAR, shapes: [box("top", [3, 4, 0.73], [1, 1, 0.04]), ...[2.6, 3.4].map((x) => box("leg", [x, 4, 0.355], [0.1, 0.1, 0.71]))] };
    expect(sized([3, 8, 3], far).shapes.map(({ center }) => center[0])).toEqual([2.6, 2.2, 3]);
    // Under a lower ceiling nothing goes into the floor.
    const low = sized([5, 8, 0.5]);
    for (const { center, size } of low.shapes) expect(center[2] - size[2] / 2).toBeGreaterThanOrEqual(-0.0001);
  });

  it("leaves what's on something that gets shorter where it is, and pushes in only what has to be", () => {
    const bar = [
      box("bar", [2.52, 7.7, 0.5], [4.96, 0.6, 1]), cylinder("bottle", [0.3, 7.7, 1.15], 0.08, 0.3), box("till", [4.6, 7.7, 1.1], [0.3, 0.3, 0.2]),
    ];
    const set = { ...BAR, shapes: bar };
    const narrower = sized([4, 8, 3], set);
    expect(narrower.shapes[0]).toMatchObject({ size: [3.96, 0.6, 1], center: [2.02, 7.7, 0.5] });
    expect(moves(narrower, set)).toEqual({ bar: [-0.5, 0, 0], till: [-0.6, 0, 0] });
    // Even where the room is less wide than to the bar's middle.
    expect(moves(sized([2, 8, 3], set), set)).toEqual({ bar: [-1.5, 0, 0], till: [-2.6, 0, 0] });
    // Nor does it go along as the bar gets longer.
    expect(moves(sized([6, 8, 3], set), set)).toEqual({ bar: [0.5, 0, 0] });
    // A counter in the corner stays there, and one along the left wall is the same by depth.
    const corner = { ...BAR, shapes: [box("counter", [1.75, 7.7, 0.5], [3.5, 0.6, 1]), box("till", [3.3, 7.7, 1.1], [0.3, 0.3, 0.2])] };
    expect(moves(sized([3, 8, 3], corner), corner)).toEqual({ till: [-0.3, 0, 0] });
    // Nor is it made longer as the room is wider again, since it only sticks out.
    expect(sized([4, 8, 3], sized([3, 8, 3], corner)).shapes[0]).toEqual(corner.shapes[0]);
    const along = [box("counter", [0.3, 4, 0.5], [0.6, 8, 1]), cylinder("lamp", [0.3, 0.4, 1.2], 0.2, 0.4), cylinder("kettle", [0.3, 7.7, 1.1], 0.2, 0.2)];
    const side = { ...BAR, shapes: along };
    expect(moves(sized([5, 7, 3], side), side)).toEqual({ counter: [0, -0.5, 0], kettle: [0, -0.7, 0] });
  });

  it("pushes what's on something at least as far as that, whichever comes first in the list", () => {
    // The table by its far leg, and the cup on it, which is a little too far out by itself.
    const shapes = [box("top", [3, 4, 0.73], [1, 1, 0.04]), box("leg", [3.4, 4, 0.355], [0.1, 0.1, 0.71]), cylinder("cup", [3.1, 4, 0.8], 0.1, 0.1)];
    for (const order of [shapes, shapes.toReversed()]) {
      const set = { ...BAR, shapes: order };
      expect(moves(sized([3, 8, 3], set), set)).toEqual({ top: [-0.4, 0, 0], leg: [-0.4, 0, 0], cup: [-0.4, 0, 0] });
    }
  });

  it("takes nothing along that sticks out through the wall, nor what's on or under that", () => {
    const shapes = [
      box("crate", [5, 2, 0.25], [0.5, 0.5, 0.5]), box("counter", [4, 4, 0.5], [2.4, 0.6, 1]), cylinder("cup", [4.96, 4, 1.05], 0.06, 0.1),
      box("top", [4.9, 6, 0.73], [1, 1, 0.04]), box("leg", [4.95, 6, 0.355], [0.1, 0.1, 0.71]), box("arch", [5.1, 7.3, 1], [0.24, 1, 2]),
    ];
    const set = { ...BAR, shapes };
    // But a doorway that's all in the wall, on the far side of it.
    expect(moves(sized([6, 8, 3], set), set)).toEqual({ arch: [1, 0, 0] });
  });

  it("takes along what's at the wall on something that isn't, from the other one on or not", () => {
    const on = [box("cabinet", [4.75, 4, 0.7], [0.5, 0.6, 1]), box("chair", [2, 4, 0.4], [0.4, 0.4, 0.4])];
    for (const width of [6, 4]) {
      const by = [width - 5, 0, 0];
      // The whole stage with what's on it, or where that starts at the other wall, what's at this one.
      const stage = { ...BAR, shapes: [box("stage", [2.925, 4, 0.1], [3.85, 2, 0.2]), ...on] };
      expect(moves(sized([width, 8, 3], stage), stage)).toEqual({ stage: by, cabinet: by, chair: by });
      const kept = { ...BAR, shapes: [box("stage", [2.425, 4, 0.1], [4.85, 2, 0.2]), ...on] };
      expect(moves(sized([width, 8, 3], kept), kept)).toEqual({ cabinet: by });
    }
  });

  it("has nothing go through the floor for a lower ceiling", () => {
    const shapes = [
      box("top", [2, 4, 0.73], [1, 1, 0.04]), ...[1.6, 2.4].map((x) => box("leg", [x, 4, 0.355], [0.1, 0.9, 0.71])), box("sunk", [4, 4, 1], [0.3, 0.3, 2.2]),
    ];
    const set = { ...BAR, shapes };
    expect(sized([5, 8, 0.8], set).shapes).toEqual(shapes);
    // Under one that's lower than the table, only its top comes down.
    expect(sized([5, 8, 0.5], set).shapes).toEqual([{ ...shapes[0], center: [2, 4, 0.5] }, ...shapes.slice(1)]);
  });

  it("takes along a lamp that hangs low, and what stands on a shelf, however high", () => {
    const shapes = [
      box("table", [2, 3, 0.37], [1, 1, 0.74]), cylinder("cord", [2, 3, 2.45], 0.02, 1.1), cylinder("shade", [2, 3, 1.75], 0.4, 0.3),
      // At the ceiling, and over the edge of something that stands on the floor; and a frame as high, but beside it.
      box("duct", [4, 6, 2.8], [1, 0.4, 0.4]), box("cupboard", [4.7, 6, 1.3], [0.6, 0.6, 2.6]), box("frame", [1, 6, 2.5], [0.4, 0.05, 0.2]),
    ];
    const set = { ...BAR, shapes };
    expect(moves(sized([5, 8, 3.6], set), set)).toEqual({ cord: [0, 0, 0.6], shade: [0, 0, 0.6], duct: [0, 0, 0.6] });
    expect(moves(sized([5, 8, 2.5], set), set)).toEqual({ cord: [0, 0, -0.5], shade: [0, 0, -0.5], duct: [0, 0, -0.5] });
    // With its shade on the floor, the cord comes no lower than it has to.
    const low = sized([5, 8, 0.6], set).shapes;
    expect([1, 2].map((index) => toCm(low[index].center[2]))).toEqual([0.6, 0.15]);

    const shelf = [box("shelf", [4.85, 3, 2.12], [0.3, 2, 0.04]), cylinder("bottle", [4.8, 2.5, 2.29], 0.08, 0.3)];
    const high = { ...BAR, shapes: shelf };
    expect(moves(sized([6, 8, 3], high), high)).toEqual({ shelf: [1, 0, 0], bottle: [1, 0, 0] });
    expect(moves(sized([4, 8, 3], high), high)).toEqual({ shelf: [-1, 0, 0], bottle: [-1, 0, 0] });
  });

  it("has each piece of a thing that's at both walls go with the one it's held by the nearest", () => {
    // A row of cabinets, a jar on each, with a table between the last two: the table's legs stay under it.
    const cabinet = (x: number) => [box("cabinet", [x, 4, 0.45], [1, 0.6, 0.9]), cylinder("jar", [x - 0.3, 4, 1], 0.1, 0.2)];
    const table = [box("top", [3.4, 4, 0.73], [1.1, 0.8, 0.04]), ...[2.88, 3.92].map((x) => box("leg", [x, 4, 0.355], [0.05, 0.7, 0.71]))];
    const set = { ...BAR, shapes: [...cabinet(0.5), ...cabinet(1.5), ...cabinet(2.33), ...table, ...cabinet(4.5)] };
    const by = (size: Point) => sized(size, set).shapes.map(({ center }, index) => toCm(center[0] - set.shapes[index].center[0]));
    for (const width of [6, 4.5]) expect(by([width, 8, 3])).toEqual([0, 0, 0, 0, 0, 0, 0, 0, 0, width - 5, width - 5]);
    // The nearest, by way of whatever it is: a chest against a table's leg, whose other leg is against what's at the wall,
    // and with a bench from that to it too, which is a step more.
    const chest = (name: string, from: number, to: number, y = 4) => box(name, [(from + to) / 2, y, 0.25], [to - from, 0.5, 0.5]);
    const row = [
      box("far", [4.5, 4.2, 0.25], [1, 1.2, 0.5]), chest("bench", 2.06, 3.98, 4.61), ...[3.97, 2.03].map((x) => box("leg", [x, 4, 0.355], [0.05, 0.7, 0.71])),
      box("top", [3, 4, 0.73], [2, 0.8, 0.04]), chest("chest", 1.5, 2), chest("next", 1, 1.5), chest("one", 0.5, 1), chest("near", 0, 0.5),
    ];
    const long = { ...BAR, shapes: row };
    expect(Object.keys(moves(sized([6, 8, 3], long), long))).toEqual(["far", "bench", "leg", "top", "chest"]);
    // A counter under a wall unit that's at the ceiling, and one beside a beam, which goes with that.
    const unit = [box("counter", [1, 2, 0.45], [0.6, 2, 0.9]), box("unit", [0.9, 2, 1.95], [0.36, 2, 2.1])];
    const beam = [box("cupboard", [3, 6, 1.35], [0.6, 0.6, 2.7]), box("beam", [3.6, 6, 2.85], [1, 0.2, 0.3]), cylinder("spot", [3.9, 6, 2.6], 0.1, 0.2)];
    const over = { ...BAR, shapes: [...unit, ...beam] };
    for (const height of [3.5, 2.8]) {
      expect(moves(sized([5, 8, height], over), over)).toEqual({ beam: [0, 0, toCm(height - 3)], spot: [0, 0, toCm(height - 3)] });
    }
  });

  it("holds nothing together by a rug, but a stool by its foot", () => {
    const shapes = [
      box("rug", [3.5, 2, 0.01], [2, 2, 0.02]), box("chair", [3, 2, 0.45], [0.4, 0.4, 0.86]), box("chest", [4.7, 2, 0.27], [0.6, 0.6, 0.5]),
      cylinder("foot", [4.78, 5, 0.015], 0.3, 0.03), cylinder("pole", [4.78, 5, 0.35], 0.05, 0.64), cylinder("seat", [4.78, 5, 0.7], 0.4, 0.06),
    ];
    const set = { ...BAR, shapes };
    expect(moves(sized([6, 8, 3], set), set)).toEqual(Object.fromEntries(["chest", "foot", "pole", "seat"].map((name) => [name, [1, 0, 0]])));
  });

  it("leaves what's in touch with something wall to wall, but by neither of its ends", () => {
    const beam = [box("beam", [2.5, 4, 2.8], [5, 0.2, 0.2]), ...[1, 4].map((x) => cylinder(`lamp ${x}`, [x, 4, 2.4], 0.3, 0.6))];
    const attic = { ...BAR, shapes: [...beam, box("partition", [2.6, 4, 1.35], [0.1, 2, 2.7])] };
    expect(moves(sized([6, 8, 3], attic), attic)).toEqual({ beam: [0.5, 0, 0] });
    expect(moves(sized([4.9, 8, 3], attic), attic)).toEqual({ beam: [-0.05, 0, 0] });
  });

  it("takes along what a model wrote a little into the wall, and leaves a worktop's legs at its ends", () => {
    const cupboard = { ...BAR, shapes: [box("cupboard", [4.77, 3, 1], [0.6, 1, 2]), cylinder("jar", [4.6, 3, 2.1], 0.1, 0.2)] };
    for (const width of [6, 4]) {
      expect(moves(sized([width, 8, 3], cupboard), cupboard)).toEqual({ cupboard: [width - 5, 0, 0], jar: [width - 5, 0, 0] });
    }
    const legs = [0.4, 2.4, 2.6, 4.6].map((x) => box(`leg ${x}`, [x, 5, 0.44], [0.08, 0.5, 0.88]));
    // And what's only as high as those stays, as does what's on it.
    const beside = [box("tray", [4, 5, 0.93], [0.4, 0.3, 0.02]), box("cabinet", [4, 2, 0.44], [0.5, 0.5, 0.88])];
    const worktop = { ...BAR, shapes: [box("top", [2.5, 5, 0.9], [5, 0.6, 0.04]), ...beside, ...legs] };
    expect(moves(sized([6, 8, 3], worktop), worktop)).toEqual({ top: [0.5, 0, 0], "leg 4.6": [1, 0, 0] });
  });

  it("has a pillar still hold up the ceiling, round or turned, and leaves a canopy on its posts", () => {
    const posts = [[1, 1], [2, 1], [1, 2], [2, 2]].map(([x, y]) => box("post", [x, y, 1.45], [0.1, 0.1, 2.9]));
    const shapes = [cylinder("column", [3, 3, 1.5], 0.4, 3), box("pier", [4, 4, 1.5], [0.4, 0.4, 3], 30), ...posts, box("canopy", [1.5, 1.5, 2.95], [1.2, 1.2, 0.1])];
    const set = { ...BAR, shapes };
    const higher = sized([5, 8, 4], set).shapes;
    expect(higher.slice(0, 2).map(({ size, center }) => [size[2], center[2]])).toEqual([[4, 2], [4, 2]]);
    expect(higher.slice(2)).toEqual(shapes.slice(2));
  });

  it("leaves a rug from wall to wall as round as it is, and something of a bar in no room at all", () => {
    const rug = { ...BAR, shapes: [cylinder("rug", [2.5, 4, 0.005], 5, 0.01)] };
    expect(sized([6, 8, 3], rug).shapes).toEqual(rug.shapes);
    const bar = { ...BAR, shapes: [box("bar", [2.5, 4, 0.5], [4.92, 0.6, 1])] };
    expect(sized([0.05, 8, 3], bar).shapes[0].size[0]).toBe(0.01);
    // To a tenth of a millimetre, as everything else.
    expect(sized([5.123456, 8, 3], bar).room.width).toBe(5.1235);
    const counter = { ...BAR, shapes: [box("counter", [2.515, 4, 0.5], [4.97, 0.6, 1])] };
    expect(sized([5.1, 8, 3], counter).shapes[0]).toMatchObject({ size: [5.07, 0.6, 1], center: [2.565, 4, 0.5] });
  });

  it("holds signs off each other as far as there's room, and leaves those it needn't touch exactly as they were", () => {
    const wall = (...signs: [string, number, number, number?][]): LocationSet => ({
      ...BAR,
      signs: signs.map(([name, at, long, high = 1.7]) => sign(name, "back", [at, 8, high], [long, 0.8])),
    });
    const ats = (set: LocationSet, size: Point, axis = 0) => sized(size, set).signs.map(({ at }) => at[axis]);
    expect(ats(wall(["menu", 1.2, 1], ["clock", 4, 0.9]), [2.5, 8, 3])).toEqual([1.1, 2.05]);
    // However they're listed, and the next one too.
    expect(ats(wall(["clock", 4, 0.6], ["menu", 2, 0.6], ["map", 1.3, 0.6]), [2, 8, 3])).toEqual([1.7, 1.1, 0.5]);
    // With no room for both, they end up over each other on the wall.
    expect(ats(wall(["menu", 0.6, 1], ["clock", 4, 0.9]), [1.5, 8, 3])).toEqual([0.5, 1.05]);
    // Over each other all along, or one above the other.
    expect(ats(wall(["menu", 4, 1], ["sticker", 4, 0.2]), [2, 8, 3])).toEqual([1.5, 1.9]);
    expect(ats(wall(["menu", 1, 1, 0.5], ["clock", 4, 0.9, 2]), [1.6, 8, 3])).toEqual([1, 1.15]);
    const stacked = { ...BAR, signs: [sign("low", "left", [0, 2, 0.5], [1, 0.6]), sign("high", "left", [0, 2, 2], [1, 0.6])] };
    expect(ats(stacked, [5, 8, 1.3], 2)).toEqual([0.4, 1]);
    // On other walls they're in nobody's way.
    const apart = { ...BAR, signs: [sign("one", "back", [4, 8, 1.7], [1, 1]), sign("other", "front", [1.5, 0, 1.7], [1, 1])] };
    expect(ats(apart, [2, 8, 3])).toEqual([1.5, 1.5]);
    // One that starts past the corner stays there.
    expect(ats(wall(["banner", 0.4, 1], ["poster", 1.23456, 0.3]), [4, 8, 3])).toEqual([0.4, 1.23456]);
    expect(sized([6, 9, 3], wall(["poster", 4 / 3, 0.3])).signs[0].at).toEqual([4 / 3, 9, 1.7]);
  });

  it("moves a thing whole or not at all, wherever it is, and leaves nothing outside", () => {
    let seed = 7;
    const random = () => (seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648;
    const from = (low: number, high: number) => toCm(low + random() * (high - low));
    const pick = <T,>(of: T[]) => of[Math.floor(random() * of.length)];
    for (let time = 0; time < 4000; time++) {
      const room: Point = [from(2.6, 9), from(2.6, 9), from(2.4, 4)];
      const [width, , height] = room;
      const [wide, deep] = [from(0.6, 2), from(0.5, 1.2)];
      // At either wall, a little off it, or anywhere.
      const [x, y] = [wide, deep].map((long, axis) => {
        const off = long / 2 + pick([0, 0, from(0.01, 0.04), from(0.06, 0.3)]);
        return toCm(pick([off, room[axis] - off, room[axis] - off, from(long / 2, room[axis] - long / 2)]));
      });
      const [thin, high, low] = [pick([0.03, 0.05, 0.1]), from(1, 2.2), from(1.2, height - 0.7)];
      const legs = (tall: number) =>
        [-1, 1].flatMap((a) => [-1, 1].map((b) => box("leg", [x + (a * (wide - thin)) / 2, y + (b * (deep - thin)) / 2, tall / 2], [thin, thin, tall])));
      const stool = [cylinder("foot", [x, y, 0.015], 0.4, 0.03), cylinder("pole", [x, y, 0.35], 0.05, 0.64), cylinder("seat", [x, y, 0.7], 0.36, 0.06)];
      const cord = (into: number) => cylinder("cord", [x, y, (height + low + 0.3 - into) / 2], 0.02, height - low - 0.3 + into);
      const [kind, things] = pick<[string, SetShape[]]>([
        ["table", [box("top", [x, y, 0.73], [wide, deep, 0.04]), ...legs(0.71), box("radio", [x, y, 0.85], [0.4, 0.3, 0.2]), cylinder("vase", [x + 0.1, y, 1.05], 0.08, 0.2)]],
        ["shelves", [...legs(1.8), ...[0.3, 1, 1.7].map((z) => box("board", [x, y, z], [wide, deep, 0.03])), cylinder("bottle", [x, y, 1.865], 0.08, 0.3)]],
        ["shelf", [box("shelf", [x, y, high], [wide, deep, 0.04]), box("books", [x + wide / 5, y, high + 0.12], [0.2, 0.2, 0.2])]],
        ["stack", [0.25, 0.75, 1.25].map((z, nth) => box("crate", [x + nth * 0.02, y, z], [wide, deep, 0.5]))],
        ["stool", stool],
        ["lamp", [cord(pick([0, 0.05, 0.2])), cylinder("shade", [x, y, low + 0.15], 0.4, 0.3), cylinder("bulb", [x, y, low + 0.1], 0.1, 0.15)]],
        ["lamp", [cord(0.1), ...[-1, 1].map((a) => box("blade", [x + a * 0.22, y, low + 0.2], [0.4, 0.1, 0.02]))]],
        ["worktop", [box("top", [width / 2, y, 0.9], [width, deep, 0.04]), ...[thin, width - thin].map((at) => box("leg", [at, y, 0.44], [thin, deep - 0.02, 0.88]))]],
      ]);
      // As a model writes them, and in any order.
      const written = things.map((each) => ({ ...each, center: each.center.map((at) => Number(at.toFixed(4))) as Point }));
      const shapes = random() < 0.5 ? written : written.toReversed();
      const set = { ...BAR, room: { width, depth: room[1], height }, shapes };
      const axis = Math.floor(random() * 3);
      const size = room.with(axis, from(axis === 2 ? 1.5 : 1.2, axis === 2 ? 5 : 11)) as Point;
      const now = sized(size, set);
      const by = size[axis] - room[axis];
      const said = `${time}: ${kind}, ${room} to ${size}: ${shapes.map(({ name, center }, index) => `${name} ${center} to ${now.shapes[index].center}`).join("; ")}`;
      for (const [index, { center }] of now.shapes.entries()) {
        for (const side of [0, 1]) {
          expect(center[side], said).toBeGreaterThanOrEqual(Math.min(shapes[index].center[side], 0));
          expect(center[side], said).toBeLessThanOrEqual(Math.max(size[side], shapes[index].center[side] - room[side]) + 1e-9);
        }
        expect(center[2] - now.shapes[index].size[2] / 2, said).toBeGreaterThan(-1e-9);
      }
      const moved = now.shapes.map(({ center }, index) => Number((center[axis] - shapes[index].center[axis]).toFixed(6)));
      const ends = shapes.map(({ center, size }) => [center[axis] - size[axis] / 2, center[axis] + size[axis] / 2]);
      const [start, end] = [Math.min(...ends.map(([each]) => each)), Math.max(...ends.map(([, each]) => each))];
      if (kind === "worktop" && axis === 0) {
        // Made longer or shorter, its end leg with its end.
        const legsBy = shapes.flatMap(({ name, center }, index) => (name === "leg" ? [[center[0], moved[index]]] : [])).sort(([a], [b]) => a - b);
        expect(legsBy.map(([, each]) => each), said).toEqual([0, Number(by.toFixed(6))]);
        expect(now.shapes.find(({ name }) => name === "top")!.size[0], said).toBeCloseTo(size[0]);
        continue;
      }
      if (end - start > size[axis]) continue;
      const [first] = moved;
      for (const each of moved) expect(each, said).toBeCloseTo(first);
      const isAt = end >= room[axis] - 0.05 && end <= room[axis] + 0.1;
      if (isAt && start > 0.0501) expect(first, said).toBeCloseTo(by);
      if (!isAt && shapes.every(({ center }) => center[axis] <= size[axis])) expect(now.shapes, said).toEqual(shapes);
      // As large again, and it's all where it was, to the last digit, unless it came to the other wall meanwhile.
      if (isAt && start + Math.min(by, 0) > 0.0501) expect(sized(room, now).shapes, said).toEqual(shapes);
    }
  });

  it("is the set it was once it's as large again, from the same one", () => {
    expect(sized([5, 8, 3])).toBe(SIGNED);
    expect(sized([0, 2000, 3]).room).toEqual({ width: 0.01, depth: 1000, height: 3 });
  });

  it("draws the room as the server does", () => {
    expect(roomPartOf(SET)).toEqual(STAGE.parts.room);
  });
});
