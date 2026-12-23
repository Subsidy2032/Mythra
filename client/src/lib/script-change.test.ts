import { expect, it } from "vitest";

import type { Script } from "@/lib/api";
import { rulesNotKept } from "@/lib/script-change";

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
