import { describe, expect, it } from "vitest";

import { aspectOf, centred, heightOf, moved, resized, sameBox, within } from "./crop";

const WIDE = 16 / 9;
const MIN = 0.2;

describe("aspectOf", () => {
  it("reads a ratio, and takes 16:9 for one it can't", () => {
    expect(aspectOf("9:16")).toBe(9 / 16);
    expect(aspectOf("wide")).toBe(WIDE);
  });
});

describe("a crop on a picture of its own shape", () => {
  it("is as tall a share of the picture as it's wide", () => {
    expect(heightOf({ x: 0, y: 0, width: 0.5 }, WIDE, WIDE)).toBe(0.5);
  });

  it("moves, but not past the picture's edges", () => {
    const box = { x: 0.25, y: 0.25, width: 0.5 };
    expect(moved(box, 0.1, -0.05, WIDE, WIDE, MIN)).toEqual({ x: 0.35, y: 0.2, width: 0.5 });
    expect(moved(box, 0.4, 0.4, WIDE, WIDE, MIN)).toEqual({ x: 0.5, y: 0.5, width: 0.5 });
    expect(moved(box, -1, -1, WIDE, WIDE, MIN)).toEqual({ x: 0, y: 0, width: 0.5 });
  });

  it("resizes from its bottom right corner, no narrower than the least, nor past the edges", () => {
    const box = { x: 0.25, y: 0.25, width: 0.5 };
    expect(resized(box, 0.1, WIDE, WIDE, MIN)).toEqual({ x: 0.25, y: 0.25, width: 0.6 });
    expect(resized(box, -0.45, WIDE, WIDE, MIN)).toEqual({ x: 0.25, y: 0.25, width: MIN });
    expect(resized(box, 0.5, WIDE, WIDE, MIN)).toEqual({ x: 0.25, y: 0.25, width: 0.75 });
  });

  it("starts centred, half the picture wide", () => {
    expect(centred(WIDE, WIDE)).toEqual({ x: 0.25, y: 0.25, width: 0.5 });
  });
});

describe("a crop on a picture of another shape", () => {
  it("is never taller than the picture", () => {
    // A square keyframe, cropped at 16:9: the box can be as wide as it.
    expect(within({ x: 0, y: 0.9, width: 1 }, 1, WIDE, MIN)).toEqual({ x: 0, y: 0.4375, width: 1 });
    // A 16:9 keyframe, cropped at 9:16: no wider than its height allows.
    expect(within({ x: 0.9, y: 0, width: 1 }, WIDE, 9 / 16, MIN).width).toBeCloseTo(0.3164, 4);
  });
});

describe("sameBox", () => {
  it("compares boxes to a tenth of a pixel", () => {
    expect(sameBox({ x: 0.25, y: 0.1, width: 0.5 }, { x: 0.250001, y: 0.1, width: 0.5 })).toBe(true);
    expect(sameBox({ x: 0.25, y: 0.1, width: 0.5 }, null)).toBe(false);
    expect(sameBox(null, null)).toBe(true);
  });
});
