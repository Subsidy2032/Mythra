import { describe, expect, it } from "vitest";

import { RULES } from "@/test/rules";
import { SET, STAGE } from "@/test/stage";

import type { LocationSet, Point, SetShape, SetSign } from "./api";
import {
  doneWith,
  goesWith,
  namesOf,
  partsOf,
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

  it("are pressed on the plan at their wall, after what stands there", () => {
    const outlines = SIGNED.signs.map((each) => signOutline(SIGNED, each));
    const places = (spot: [number, number], reach: number) =>
      shapesAt(BAR.shapes, spot, reach, outlines).map((index) => [...NAMES, ...SIGNED.signs.map(({ name }) => name)][index]);
    expect(places([4.99, 4.5], 0.3)).toEqual(["neon"]);
    expect(places([4.99, 4.7], 0.3)).toEqual(["neon"]);
    expect(places([2, 7.9], 0.2)).toEqual(["mirror"]);
    expect(places([0.3, 1.2], 0.3)).toEqual(["counter"]);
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
    // The bench stands 15 cm off the wall; its back is at it, and so is the sign's side.
    expect(moves(sized([6, 8, 3]))).toEqual({ back: [1, 0, 0], shelf: [1, 0, 0], neon: [1, 0, 0], "way out": [1, 0, 0] });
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
    // The bench to the wall, and its back with it.
    const along = { back: [-2.4, 0, 0], shelf: [-2.4, 0, 0], neon: [-2.4, 0, 0], "way out": [-2.4, 0, 0] };
    expect(moves(smaller)).toEqual({ ...along, bench: [-2, 0, 0] });
    // A sign stays on its wall whole, or in the middle of one it's too long for, as does one that has all of it.
    expect([2, 0.6].map((width) => sized([width, 8, 3]).signs[MIRROR].at[0])).toEqual([1.5, 0.3]);
    const across = signChanged(SIGNED, MIRROR, { at: [2.5, 8, 1.6], size: [5, 0.8] });
    expect(sized([6, 8, 3], across).signs[MIRROR].at).toEqual([2.5, 8, 1.6]);
    // What goes with the wall goes no farther than the other.
    const wide = { ...BAR, shapes: [box("sofa", [3.5, 4, 0.4], [3, 1, 0.8])] };
    expect(sized([1, 8, 3], wide).shapes[0].center[0]).toBe(0);
    // A table in one piece, by its farthest leg.
    const far = { ...BAR, shapes: [box("top", [3, 4, 0.73], [1, 1, 0.04]), ...[2.6, 3.4].map((x) => box("leg", [x, 4, 0.355], [0.1, 0.1, 0.71]))] };
    expect(sized([3, 8, 3], far).shapes.map(({ center }) => center[0])).toEqual([2.6, 2.2, 3]);
    // Under a lower ceiling nothing goes into the floor.
    const low = sized([5, 8, 0.5]);
    for (const { center, size } of low.shapes) expect(center[2] - size[2] / 2).toBeGreaterThanOrEqual(-0.0001);
  });

  it("is the set it was once it's as large again, from the same one", () => {
    expect(sized([5, 8, 3])).toBe(SIGNED);
    expect(sized([0, 2000, 3]).room).toEqual({ width: 0.01, depth: 1000, height: 3 });
  });

  it("draws the room as the server does", () => {
    expect(roomPartOf(SET)).toEqual(STAGE.parts.room);
  });
});
