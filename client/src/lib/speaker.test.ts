import { describe, expect, it } from "vitest";

import { pointIn } from "./speaker";

const BOX = { left: 100, top: 50, width: 400, height: 200 };

describe("pointIn", () => {
  it("gives the click as fractions of the image from its top left", () => {
    expect(pointIn(BOX, 200, 100)).toEqual({ x: 0.25, y: 0.25 });
    expect(pointIn(BOX, 500, 250)).toEqual({ x: 1, y: 1 });
  });

  it("keeps a click on the image's edge inside it", () => {
    expect(pointIn(BOX, 90, 260)).toEqual({ x: 0, y: 1 });
  });

  it("rounds to four decimals", () => {
    expect(pointIn({ left: 0, top: 0, width: 3, height: 3 }, 1, 2)).toEqual({ x: 0.3333, y: 0.6667 });
  });
});
