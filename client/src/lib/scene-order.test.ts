import { expect, it } from "vitest";

import { placeLabel, placesFor, sceneOrder } from "./scene-order";

const scene = (number: number, summary: string | null = null, direction: string | null = null) => ({ number, summary, direction });
// In the order of the story, which isn't their numbers'.
const ORDER = sceneOrder([scene(3, "Dawn."), scene(1, null, "Noon falls"), scene(2)]);

/** The places as the page lists them, each with the scene it's after. */
const listed = (moved: number, chosen?: number | null) =>
  placesFor(ORDER, moved, chosen).map((place) => [place.after, placeLabel(place, "scene")]);

const FIRST = [null, "First"];
const AFTER_DAWN = [3, "After scene 1: Dawn."];
const AFTER_NOON = [1, "After scene 2: Noon falls"];
const AFTER_THIRD = [2, "After scene 3"];

it("lists the places a scene can be moved to, each but its own", () => {
  expect(listed(3)).toEqual([AFTER_NOON, AFTER_THIRD]);
  expect(listed(1)).toEqual([FIRST, AFTER_THIRD]);
  expect(listed(2)).toEqual([FIRST, AFTER_DAWN]);
  expect(placesFor(sceneOrder([scene(1)]), 1)).toEqual([]);
});

it("lists the places for a new scene, but the end, where it goes unless it's told otherwise", () => {
  const listedNew = (chosen?: number | null) =>
    placesFor(ORDER, null, chosen).map((place) => [place.after, placeLabel(place, "scene")]);
  expect(listedNew()).toEqual([FIRST, AFTER_DAWN, AFTER_NOON]);
  // After the last is another choice than the end: a scene added meanwhile comes after one, and before the other.
  expect(listedNew(2)).toEqual([FIRST, AFTER_DAWN, AFTER_NOON, AFTER_THIRD]);
  expect(placesFor([], null)).toEqual([]);
});

it("keeps the scene chosen, whatever became of it meanwhile", () => {
  // It's where it was to go already.
  expect(listed(1, 3)).toEqual([FIRST, AFTER_DAWN, AFTER_THIRD]);
  expect(listed(3, null)).toEqual([FIRST, AFTER_NOON, AFTER_THIRD]);
  expect(listed(1, 2)).toEqual(listed(1));
  // It isn't there any more, which is said rather than another chosen.
  expect(listed(1, 9)).toEqual([[9, "After a scene that isn't there any more"], FIRST, AFTER_THIRD]);
});

it("cuts what happens in a scene short, between its characters", () => {
  const cut = (text: string) => sceneOrder([scene(1, text)])[0].what;
  expect(cut(`${"a".repeat(58)}👩‍🚀 goes on`)).toBe(`${"a".repeat(58)}👩‍🚀…`);
  expect(cut("a".repeat(60))).toBe("a".repeat(60));
});
