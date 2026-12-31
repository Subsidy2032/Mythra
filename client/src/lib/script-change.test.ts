import { expect, it } from "vitest";

import type { SceneSummary, Script } from "@/lib/api";
import { rulesNotKept, scriptsBeforeRules, withoutWords } from "@/lib/script-change";
import { apiJob } from "@/test/models";

const script = (rules?: string[]): Script => ({
  summary: "",
  music: { needed: false, description: "" },
  ambience: { needed: false, description: "" },
  shots: [],
  new_characters: [],
  new_locations: [],
  new_props: [],
  new_images: [],
  ...(rules && { rules }),
});

it("lists the project's rules a script wasn't written with, in the project's order", () => {
  const rules = ["Mara sits at the head.", "Nobody smiles.", "It always rains."];
  expect(rulesNotKept(script(["It always rains.", "Mara sits at the head."]), rules)).toEqual(["Nobody smiles."]);
  // A rule reworded since counts as new.
  expect(rulesNotKept(script(["Mara sits at the head"]), rules.slice(0, 1))).toEqual(["Mara sits at the head."]);
});

it("counts every rule as new for a script written before rules were kept, and none without a script", () => {
  expect(rulesNotKept(script(), ["Nobody smiles."])).toEqual(["Nobody smiles."]);
  expect(rulesNotKept(null, [])).toEqual([]);
});

it("says what a change without words does: applies the rules, fits the script to its set, or both", () => {
  expect(withoutWords(["Nobody smiles."], null)).toEqual({
    button: "Apply the rules",
    hint: "or leave it empty to apply the rules",
  });
  expect(withoutWords([], "Town")).toEqual({
    button: "Fit it to the set",
    hint: "or leave it empty to fit it to the set",
  });
  expect(withoutWords(["Nobody smiles."], "Town")).toEqual({
    button: "Apply the rules and fit it to the set",
    hint: "or leave it empty to apply the rules and fit it to the set",
  });
  expect(withoutWords([], null)).toBeNull();
});

/** A scene as the project's page gets it, with where its script in use stands. */
const scene = (number: number, script: SceneSummary["script"]): SceneSummary => ({
  number,
  direction: null,
  summary: script && "",
  shots: 0,
  cover_shot: null,
  states: {},
  script,
  video_behind: null,
  update_can_cost: false,
});

it("finds the scripts written before a rule, by their scenes' places, with the rules they weren't written with", () => {
  const rules = ["Mara sits at the head.", "Nobody smiles.", "It always rains."];
  // Scene 2 was deleted, so the places aren't the numbers.
  const scenes = [
    scene(1, { take: 2, state: "done", rules: ["Mara sits at the head."] }),
    scene(3, { take: 1, state: "done", rules }),
    scene(4, { take: 1, state: "done", rules: ["It always rains.", "Mara sits at the head."] }),
  ];
  expect(scriptsBeforeRules(scenes, rules, [])).toEqual({
    rules: ["Nobody smiles.", "It always rains."],
    apply: [{ scene: 1, place: 1, take: 2 }, { scene: 4, place: 3, take: 1 }],
    again: [],
  });
  expect(scriptsBeforeRules(scenes, [], [])).toEqual({ rules: [], apply: [], again: [] });
});

it("leaves out a script to be written again, and one a job is writing or is to", () => {
  const before = (state: "done" | "stale" | "failed") => ({ take: 1, state, rules: [] });
  const scenes = [
    scene(1, before("stale")), scene(2, before("failed")), scene(3, before("done")), scene(4, null),
    scene(5, before("done")), scene(6, before("stale")),
  ];
  const found = (jobs: Parameters<typeof scriptsBeforeRules>[2]) => {
    const { apply, again } = scriptsBeforeRules(scenes, ["Nobody smiles."], jobs);
    return { apply: apply.map(({ scene }) => scene), again: again.map(({ scene }) => scene) };
  };
  expect(found([])).toEqual({ apply: [3, 5], again: [1, 2, 6] });
  const change = apiJob({ kind: "change_take", step: "script", scene: 3 });
  expect(found([change])).toEqual({ apply: [5], again: [1, 2, 6] });
  // Asked to stop, it may still be making the one it had started.
  expect(found([{ ...change, status: "running", cancel_requested: true }])).toEqual({ apply: [5], again: [1, 2, 6] });
  // A run of the whole scene writes its script only when that needs work; one of another step never does.
  const runs = [5, 6].map((number) => apiJob({ kind: "run_all", scene: number }));
  expect(found([...runs, apiJob({ kind: "run", step: "video", scene: 3 })])).toEqual({ apply: [3, 5], again: [1, 2] });
});
