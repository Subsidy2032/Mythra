import { PerspectiveCamera, Vector3 } from "three";
import { describe, expect, it } from "vitest";

import { STAGE } from "@/test/stage";

import type { SetPart, Spot, StagingCamera } from "./api";
import { aim } from "./stage-scene";
import {
  beyond,
  cameraMoved,
  covers,
  dragged,
  footprints,
  HANDLE,
  handlesAt,
  headingTo,
  heightSet,
  lookMoved,
  MARGIN,
  namesAt,
  offPlan,
  onPlan,
  planSize,
  pressedAt,
  settled,
  sight,
  type Area,
} from "./staging";

const ROOM: [number, number, number] = [4, 6, 3];
const CAMERA: StagingCamera = { position: [1, 2, 1.5], look_at: [2, 4, 1.2], vertical_fov: 40 };

describe("the plan", () => {
  it("has the back left corner at its top left, inside the margin", () => {
    expect(planSize(ROOM)).toEqual([4 + 2 * MARGIN, 6 + 2 * MARGIN]);
    const corner = onPlan(ROOM, [0, 6]);
    expect(corner[0]).toBeCloseTo(MARGIN, 9);
    expect(corner[1]).toBeCloseTo(MARGIN, 9);
    expect(onPlan(ROOM, [4, 0])).toEqual([4 + MARGIN, 6 + MARGIN]);
  });

  it("says which spot a place on it is", () => {
    const spot = offPlan(ROOM, onPlan(ROOM, [1.2, 3.4]));
    expect([spot[0], spot[1]].map((each) => Number(each.toFixed(9)))).toEqual([1.2, 3.4]);
  });

  it("is the room and its margins across, for a drag from one corner to the other", () => {
    // Down the plan is towards the entrance.
    expect(dragged(ROOM, 1, 1)).toEqual([4 + 2 * MARGIN, -6 - 2 * MARGIN]);
  });

  it("shows what's in the set by its outline, the lowest first, and says what hangs", () => {
    const found = footprints(STAGE.parts.parts);
    expect(found.map(({ name, hangs }) => [name, hangs])).toEqual([
      ["bench", false],
      ["cabinet", false],
      ["Radio", false],
      ["post", false],
      ["lamp", true],
    ]);
    expect(found[1]).toMatchObject({ kind: "box", center: [2.9, 4.4], size: [1.2, 0.5], turn: 30, colour: "#6b4528" });
    expect(found[3]).toMatchObject({ kind: "cylinder", center: [0.7, 3.6], size: [0.4, 0.4], turn: 0 });
  });

  it("doesn't call something tall hanging, whose top alone is overhead", () => {
    const shelf: SetPart = { kind: "box", name: "shelf", center: [1, 1, 1.4], size: [1, 1, 2.8], turn: 0, colour: "#000000", glow: false, prop: null };
    expect(footprints([shelf])[0].hangs).toBe(false);
  });

  it("tells which spots something is at, turned as it is", () => {
    const found = footprints(STAGE.parts.parts);
    const [cabinet, post] = ["cabinet", "post"].map((name) => found.find((each) => each.name === name)!);
    // The cabinet is 1.2 m wide and turned 30 degrees clockwise: its right end is nearer the entrance.
    expect(([[2.9, 4.4], [3.38, 4.13], [2.42, 4.67]] satisfies Spot[]).every((spot) => covers(cabinet, spot))).toBe(true);
    expect(([[3.38, 4.67], [2.42, 4.13], [2.9, 4.75]] satisfies Spot[]).some((spot) => covers(cabinet, spot))).toBe(false);
    // Round, so not at the corners of the square around it.
    expect([covers(post, [0.89, 3.6]), covers(post, [0.86, 3.76])]).toEqual([true, false]);
    // And how far from one: past the post's side, past a side of the bench, and past a corner of it.
    const bench = found.find((each) => each.name === "bench")!;
    expect(beyond(post, [1.4, 3.6])).toBeCloseTo(0.5, 9);
    expect(beyond(bench, [2.55, 2.6])).toBeCloseTo(0.5, 9);
    expect(beyond(bench, [2.75, 3.7])).toBeCloseTo(0.5, 9);
  });
});

describe("a camera moved by hand", () => {
  it("goes on looking at the same point, at the same height", () => {
    expect(cameraMoved(CAMERA, [1, -0.504], ROOM)).toEqual({ ...CAMERA, position: [2, 1.5, 1.5] });
  });

  it("stops 5 cm from a wall, and the point it looks at at the wall", () => {
    expect(cameraMoved(CAMERA, [-9, 9], ROOM)?.position).toEqual([0.05, 5.95, 1.5]);
    expect(lookMoved(CAMERA, [9, -9], ROOM)).toEqual({ ...CAMERA, look_at: [4, 0, 1.2] });
  });

  it("isn't moved onto the point it looks at, nor that onto it", () => {
    const level: StagingCamera = { ...CAMERA, look_at: [2, 4, 1.5] };
    expect(cameraMoved(level, [1, 1.95], ROOM)).toBeNull();
    expect(lookMoved(level, [-1, -1.95], ROOM)).toBeNull();
    // Right over it, looking straight down.
    expect(cameraMoved(CAMERA, [1, 2], ROOM)?.position).toEqual([2, 4, 1.5]);
    const over: StagingCamera = { ...CAMERA, look_at: [1, 2, 0.5] };
    expect(heightSet(over, "position", 0.55)).toBeNull();
    expect(heightSet(over, "look_at", 1)?.look_at).toEqual([1, 2, 1]);
  });

  it("looks at a nearer point on the same line, for one past a wall", () => {
    const past = settled({ position: [1, 1, 1], look_at: [2, 11, 2], vertical_fov: 40 }, ROOM);
    expect(past.position).toEqual([1, 1, 1]);
    expect(past.look_at.map((each) => Number(each.toFixed(6)))).toEqual([1.5, 6, 1.5]);
    // Through the floor.
    expect(settled({ position: [1, 1, 1], look_at: [1, 5, -1], vertical_fov: 40 }, ROOM).look_at).toEqual([1, 3, 0]);
  });

  it("is left as it is when it looks at a point inside, or on a wall", () => {
    expect(settled(CAMERA, ROOM)).toBe(CAMERA);
    const wall: StagingCamera = { ...CAMERA, look_at: [2, 6, 0] };
    expect(settled(wall, ROOM)).toBe(wall);
  });
});

describe("what a camera sees on the plan", () => {
  // The picture's edges as aim has them, which stage-scene.test.ts holds to the server's.
  it.each(STAGE.views.filter(({ name }) => name !== "straight down"))("ends at the picture's sides: $name", (view) => {
    const aspect = view.width / view.height;
    const camera = new PerspectiveCamera(50, aspect);
    aim(camera, view.camera);
    camera.updateMatrixWorld();
    const { position, look_at } = view.camera;
    const [from, ...edges] = sight(view.camera, aspect, 3)!;
    expect(from).toEqual(position.slice(0, 2));
    // As high as what's in the middle of the picture so far ahead.
    const level = Math.hypot(look_at[0] - position[0], look_at[1] - position[1]);
    const height = position[2] + (3 * (look_at[2] - position[2])) / level;
    const falls = edges.map(([x, y]) => new Vector3(x, y, height).project(camera));
    expect(falls[0].x).toBeCloseTo(-1, 6);
    expect(falls[1].x).toBeCloseTo(1, 6);
    for (const each of falls) expect(each.y).toBeCloseTo(0, 6);
  });

  it("is nothing for one that looks straight down", () => {
    const down = STAGE.views.find(({ name }) => name === "straight down")!;
    expect(sight(down.camera, 16 / 9, 3)).toBeNull();
  });
});

describe("the plan's handles", () => {
  const PLAN: [number, number] = [300, 400];

  it("are where the camera is and what it looks at", () => {
    expect(handlesAt([100, 300], [150, 200], PLAN)).toEqual([[100, 300], [150, 200]]);
  });

  it.each([
    { where: "in the middle", camera: [100, 200], look: [110, 200] },
    { where: "one over the other", camera: [100, 200], look: [100, 200] },
    { where: "at a wall", camera: [270, 200], look: [295, 200] },
    { where: "in a corner", camera: [4, 396], look: [10, 390] },
  ] satisfies { where: string; camera: [number, number]; look: [number, number] }[])(
    "don't lie over each other, and stay on the plan: $where",
    ({ camera, look }) => {
      const [one, other] = handlesAt(camera, look, PLAN);
      expect(Math.hypot(other[0] - one[0], other[1] - one[1])).toBeGreaterThanOrEqual(HANDLE - 1e-9);
      for (const each of [one, other]) {
        for (const axis of [0, 1]) {
          expect(each[axis]).toBeGreaterThanOrEqual(HANDLE / 2);
          expect(each[axis]).toBeLessThanOrEqual(PLAN[axis] - HANDLE / 2);
        }
      }
    },
  );
});

describe("a press on the plan", () => {
  const camera = { key: "camera", at: [100, 300] };
  const look = { key: "camera", at: [100, 100] };
  const mara = { key: "person/mara", at: [104, 100] };
  const ben = { key: "person/ben", at: [120, 100] };
  const places = [camera, look, mara, ben];

  it("is on the nearest of what a finger can mean there", () => {
    expect(pressedAt([106, 100], places, "person/ben")).toBe(mara);
    expect(pressedAt([116, 100], places, "camera")).toBe(ben);
    expect(pressedAt([100, 279], places, "person/ben")).toBe(camera);
    expect(pressedAt([100, 277], places, "person/ben")).toBeNull();
  });

  it("is on the next one when the nearest is chosen, and on that one again after", () => {
    expect(pressedAt([101, 100], places, "camera")).toBe(mara);
    expect(pressedAt([101, 100], places, "person/mara")).toBe(look);
    // With nothing else there, it's what's chosen.
    expect(pressedAt([100, 300], places, "camera")).toBe(camera);
  });

  it("is on something large anywhere over it, yet on someone closer by who's in front of it", () => {
    // A crate 200 pixels wide, with Mara on it off to one side, and Ben well beside it.
    const on = (x: number, chosen = "camera") => {
      const crate = { key: "prop/0", at: [200, 300], beyond: Math.max(Math.abs(x - 200) - 100, 0) };
      const people = [{ key: "person/mara", at: [260, 300] }, { key: "person/ben", at: [325, 300] }];
      return pressedAt([x, 300], [...people, crate], chosen)?.key;
    };
    expect([on(130), on(210), on(296)]).toEqual(["prop/0", "prop/0", "prop/0"]);
    expect([on(250), on(268)]).toEqual(["person/mara", "person/mara"]);
    expect([on(308), on(318)]).toEqual(["person/ben", "person/ben"]);
    // Ten pixels past its edge, and eleven.
    expect([on(90), on(89)]).toEqual(["prop/0", undefined]);
    expect([on(250, "person/mara"), on(275, "prop/0")]).toEqual(["prop/0", "person/mara"]);
  });

  it("is so far round from another place, clockwise from the back wall", () => {
    const around = [[0, -9], [9, -9], [9, 0], [0, 9], [-9, 0]].map((to) => headingTo([0, 0], to));
    expect(around).toEqual([0, 45, 90, 180, 270]);
  });
});

describe("the plan's names", () => {
  const PLAN: [number, number] = [300, 400];

  it("go where there's room, the first ones first", () => {
    const taken: Area[] = [[100, 100, 44, 44]];
    const shown = namesAt(
      [
        { key: "mara", text: "Mara", at: [[100, 110], [100, 140]] },
        { key: "bench", text: "bench", at: [[105, 142]] },
        { key: "door", text: "door", at: [[2, 200]] },
      ],
      taken,
      PLAN,
    );
    expect(shown.get("mara")).toEqual([100, 140]);
    // Over Mara's, so it isn't shown.
    expect(shown.has("bench")).toBe(false);
    // Moved in from the plan's side.
    expect(shown.get("door")![0]).toBeGreaterThan(10);
  });
});
