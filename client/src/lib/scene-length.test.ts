import { expect, it } from "vitest";

import { lengthNote, parseTargetSeconds } from "./scene-length";

it("nothing to say without a plan or a target", () => {
  expect(lengthNote(null, null)).toBeNull();
});

it("a target alone, before there's a script", () => {
  expect(lengthNote(null, 20)).toEqual({ text: "Aims for about 20 s", offTarget: false });
});

it("a plan alone, when the story decides", () => {
  expect(lengthNote(26, null)).toEqual({ text: "Runs 26 s as planned", offTarget: false });
});

it("a plan within a quarter of the target isn't flagged", () => {
  expect(lengthNote(24, 20)).toEqual({ text: "Runs 24 s as planned, aiming for about 20 s", offTarget: false });
  expect(lengthNote(15, 20)?.offTarget).toBe(false);
});

it("a plan further off the target is flagged, long or short", () => {
  expect(lengthNote(26, 20)?.offTarget).toBe(true);
  expect(lengthNote(14, 20)?.offTarget).toBe(true);
});

it("a typed target is a whole number above 0, or empty", () => {
  expect(parseTargetSeconds(" 20 ")).toBe(20);
  expect(parseTargetSeconds("")).toBeNull();
  expect(parseTargetSeconds("0")).toBeUndefined();
  expect(parseTargetSeconds("12.5")).toBeUndefined();
  expect(parseTargetSeconds("soon")).toBeUndefined();
});
