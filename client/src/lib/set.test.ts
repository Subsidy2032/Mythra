import { describe, expect, it } from "vitest";

import { RULES } from "@/test/rules";
import { SET, STAGE } from "@/test/stage";

import type { LocationSet, Point, SetShape } from "./api";
import {
  doneWith,
  goesWith,
  namesOf,
  partsOf,
  setWith,
  shapeAdded,
  shapesAt,
  shapesCopied,
  shapeSized,
  shapesMoved,
  shapesRaised,
  shapesRemoved,
  shapesTurned,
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
const namesAt = (places: number[], set = BAR) => places.map((index) => set.shapes[index].name);
/** A shape with what goes along with it by itself. */
const whole = (name: (typeof NAMES)[number], set = BAR) => {
  const lead = named(name);
  return { lead, with: goesWith(set.shapes, lead) };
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
    expect(namesAt(goesWith(BAR.shapes, TABLE))).toEqual(["leg", "cup"]);
    expect(namesAt(goesWith(BAR.shapes, named("counter")))).toEqual(["radio"]);
  });

  it("takes nothing along with what stands on another, nor with a rug", () => {
    for (const name of ["radio", "cup", "rug", "stool"] as const) expect(goesWith(BAR.shapes, named(name))).toEqual([]);
    // Nor what's only a little wider than what stands on it.
    expect(goesWith([box("stand", [2, 2, 0.25], [0.5, 0.5, 0.5]), box("vase", [2, 2, 0.6], [0.4, 0.4, 0.2])], 1)).toEqual([]);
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
    expect(goesWith(shapes, 4)).toEqual([0, 1, 2, 3, 5, 6, 7]);
    // A leg by itself is only that.
    expect(goesWith(shapes, 0)).toEqual([]);
  });

  it("takes along the plate that a table's pole stands on", () => {
    const shapes = [cylinder("plate", [2, 2, 0.015], 0.4, 0.03), cylinder("pole", [2, 2, 0.365], 0.06, 0.67), cylinder("top", [2, 2, 0.72], 0.7, 0.04)];
    expect(goesWith(shapes, 2)).toEqual([0, 1]);
  });
});

it("offers what only touches a thing, or what goes along with it", () => {
  expect(namesAt(touches(BAR.shapes, named("bench")))).toEqual(["back"]);
  expect(namesAt(touches(BAR.shapes, TABLE))).toEqual(["rug"]);
  expect(touches(BAR.shapes, named("shelf"))).toEqual([]);
  // Turned, the corner of one comes as near as the other's side.
  const shapes = [box("one", [2, 2, 0.5], [1, 1, 1], 45), box("other", [3.22, 2, 0.5], [1, 1, 1]), box("far", [3.3, 2, 0.5], [1, 1, 1])];
  expect(touches(shapes, 0)).toEqual([1]);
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

it("says what a thing could be put on, unless it's on it already", () => {
  const under = shapesMoved(BAR, alone("stool"), [2.5, 4.4]);
  expect(supportUnder(under, alone("stool"))).toEqual({ name: "table", height: 0.75 });
  expect(supportUnder(BAR, alone("radio"))).toBeNull();
  expect(supportUnder(BAR, alone("stool"))).toBeNull();
});

describe("shapesCopied", () => {
  it("puts a copy beside what it's of, as high, at the end of the list", () => {
    const { set, group } = shapesCopied(BAR, whole("table"));
    expect(set.shapes.slice(0, BAR.shapes.length)).toEqual(BAR.shapes);
    expect(namesAt([group.lead, ...group.with], set)).toEqual(["table", "leg", "cup"]);
    expect(set.shapes[group.lead]).toEqual({ ...BAR.shapes[TABLE], center: [3.4, 4, 0.73] });
    expect(goesWith(set.shapes, group.lead)).toEqual(group.with);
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

  it("is done again for another group from where it all began", () => {
    const changes: Change[] = [{ at: [3, 4] }, { looks: { name: "desk" } }, { looks: { colour: "#ffffff" } }, { height: 0.91 }];
    const { shapes } = doneTo(alone("table"), ...changes);
    expect(shapes[TABLE]).toMatchObject({ name: "desk", colour: "#ffffff", center: [3, 4, 0.93] });
    expect(shapes.toSpliced(TABLE, 1)).toEqual(BAR.shapes.toSpliced(TABLE, 1));
    expect(centerOf(doneTo(whole("table"), ...changes), "cup")).toEqual([3, 4.5, 1]);
  });
});

it("draws a set as the server does, but for what a staging placed in it", () => {
  expect(partsOf(SET, STAGE.parts)).toEqual(STAGE.parts.parts.filter((part) => part.kind !== "box" || part.prop === null));
});
