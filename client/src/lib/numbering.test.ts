import { expect, it } from "vitest";

import type { Numbering } from "@/lib/api";
import { sceneLabels, scenePlace } from "@/lib/numbering";

// Scenes 1 and 3 were deleted, and scene 2's script written again, so its IDs carry on from the first script's.
const NUMBERING: Numbering = [
  { number: 2, shots: [{ id: "shot_04", effects: ["sfx_05", "sfx_06"] }, { id: "shot_05", effects: ["sfx_07"] }] },
  { number: 4, shots: [] },
];

it("numbers scenes by their places among the project's scenes", () => {
  expect([scenePlace(NUMBERING, 2), scenePlace(NUMBERING, 4)]).toEqual([1, 2]);
  // One added since the numbering was read comes after the rest.
  expect(scenePlace(NUMBERING, 5)).toBe(3);
});

it("numbers shots by their places in the script, and effects by their places in their shot", () => {
  const labels = sceneLabels(NUMBERING, 2);
  expect(["shot_04", "shot_05"].map(labels.shot)).toEqual(["Shot 1", "Shot 2"]);
  expect(["sfx_05", "sfx_06", "sfx_07"].map(labels.effect)).toEqual(["Effect 1", "Effect 2", "Effect 1"]);
  // Several at once.
  const three = sceneLabels([{ number: 1, shots: ["a", "b", "c", "d"].map((id) => ({ id, effects: [] })) }], 1);
  expect([["b"], ["a", "b"], ["a", "b", "d"]].map(three.shots)).toEqual(["Shot 2", "Shots 1 and 2", "Shots 1, 2 and 4"]);
  // Those of a script written before, whose outputs are left over.
  expect([labels.shot("shot_01"), labels.effect("sfx_01")]).toEqual(["Removed shot", "Removed effect"]);
  // A scene without a script, or one not in the numbering, has none.
  expect([sceneLabels(NUMBERING, 4).shot("shot_04"), sceneLabels(NUMBERING, 9).shot("shot_04")]).toEqual([
    "Removed shot",
    "Removed shot",
  ]);
});
