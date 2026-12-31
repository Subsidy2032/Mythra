import { expect, it } from "vitest";

import { placesFor } from "./scene-order";

const scene = (number: number, summary: string | null = null, direction: string | null = null) => ({ number, summary, direction });
// In the order of the story, which isn't their numbers'.
const SCENES = [scene(3, "Dawn."), scene(1, null, "Noon falls"), scene(2)];

it("lists the places a scene can be moved to, each but its own", () => {
  const first = { before: 3, after: null };
  const afterDawn = { before: 1, after: { place: 1, what: "Dawn." } };
  expect(placesFor(SCENES, 3)).toEqual([
    { before: 2, after: { place: 2, what: "Noon falls" } },
    { before: null, after: { place: 3, what: null } },
  ]);
  expect(placesFor(SCENES, 1)).toEqual([first, { before: null, after: { place: 3, what: null } }]);
  expect(placesFor(SCENES, 2)).toEqual([first, afterDawn]);
});

it("lists every place for a new scene", () => {
  expect(placesFor(SCENES).map(({ before, after }) => [before, after?.place ?? null])).toEqual([
    [3, null],
    [1, 1],
    [2, 2],
    [null, 3],
  ]);
  expect(placesFor([])).toEqual([{ before: null, after: null }]);
});

it("has nowhere to move the only scene", () => {
  expect(placesFor([scene(1)], 1)).toEqual([]);
});

it("cuts what happens in a scene short, between its characters", () => {
  const [, { after }] = placesFor([scene(1, `${"a".repeat(58)}👩‍🚀 goes on`), scene(2), scene(3)], 3);
  expect(after!.what).toBe(`${"a".repeat(58)}👩‍🚀…`);
  const [, whole] = placesFor([scene(1, "a".repeat(60)), scene(2), scene(3)], 3);
  expect(whole.after!.what).toBe("a".repeat(60));
});
