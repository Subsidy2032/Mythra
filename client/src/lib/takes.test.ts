import { describe, expect, it } from "vitest";

import type { OutputCosts, Take } from "@/lib/api";
import { comparable, describeTake, inputsOnce, takesToCompare } from "@/lib/takes";

const take = (number: number, fields: Partial<Take> = {}): Take => ({
  number,
  content: null,
  prompt: "",
  source: "generated",
  duration_seconds: null,
  seed: null,
  model: "fake/pretend",
  inputs: null,
  left_out: [],
  created_at: null,
  ...fields,
});
const numbered = (count: number) => Array.from({ length: count }, (_, index) => take(index + 1));

describe("what a take says of how it was made", () => {
  const costs = {
    currency: "USD",
    takes: [
      { take: 1, cost: 0.04 },
      { take: 2, cost: null },
    ],
  } as OutputCosts;
  const says = (each: Take, cropFrom?: string) => describeTake(each, "keyframe/shot_01", costs, "Asia/Tokyo", cropFrom);

  it("is its model, its seed and what it cost, or why that isn't known", () => {
    expect(says(take(1, { seed: 0 }))).toBe("Made by the model · fake/pretend · seed 0 · $0.04");
    expect(says(take(2))).toBe("Made by the model · fake/pretend · price unknown");
    expect(says(take(3))).toBe("Made by the model · fake/pretend · cost not recorded");
  });

  it("is when it was made, in the time zone it's told", () => {
    expect(says(take(2, { created_at: "2027-01-02T15:51:00Z" }))).toBe(
      "Made by the model · fake/pretend · Jan 3, 2027, 12:51 AM · price unknown",
    );
  });

  it("is where it came from, without a cost for one no model made", () => {
    const own = [{ output: "keyframe/shot_01", take: 1 }];
    expect(says(take(3, { source: "uploaded", model: null }))).toBe("Uploaded");
    expect(says(take(1, { source: "changed", inputs: own }))).toBe("Changed from take 1 · fake/pretend · $0.04");
    expect(says(take(3, { source: "cropped", model: null, inputs: own }), "Shot 2")).toBe("Cropped from take 1");
    const matched = [{ output: "keyframe/shot_02", take: 4 }];
    expect(says(take(3, { source: "cropped", model: null, inputs: matched }), "Shot 2")).toBe(
      "Cropped from take 4 of Shot 2's keyframe",
    );
  });
});

it("was made from each take once, whatever it was used for", () => {
  const place = { output: "reference_image/location/second_avenue", take: 1 };
  const set = { output: "set/location/second_avenue", take: 1 };
  // Another take of the same output is another input.
  const redone = { ...place, take: 2 };
  expect(inputsOnce([set, place, { ...place }, redone])).toEqual([set, place, redone]);
});

describe("the takes compared at first", () => {
  it("are all of them while they fit", () => {
    expect(takesToCompare(numbered(3), 1, 2)).toEqual([1, 2, 3]);
    expect(takesToCompare(numbered(4), null, null)).toEqual([1, 2, 3, 4]);
  });

  it("are otherwise the one in use, the one looked at and the newest, in their order", () => {
    expect(takesToCompare(numbered(10), 1, 2)).toEqual([1, 2, 9, 10]);
    expect(takesToCompare(numbered(10), 2, 2)).toEqual([2, 8, 9, 10]);
    expect(takesToCompare(numbered(10), null, null)).toEqual([7, 8, 9, 10]);
  });
});

it("only compares two takes or more that are looked at or listened to", () => {
  expect((["image", "video", "audio"] as const).map((media) => comparable(numbered(2), media))).toEqual([true, true, true]);
  expect(comparable(numbered(1), "image")).toBe(false);
  expect((["script", "captions", "layout"] as const).map((media) => comparable(numbered(2), media))).toEqual([
    false, false, false,
  ]);
});
