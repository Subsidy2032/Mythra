import { expect, it } from "vitest";

import type { Costs, OutputCost, SceneCosts, Target } from "@/lib/api";
import {
  aboutCost,
  costsByOutput,
  describeCosts,
  describeExpected,
  describeSpent,
  formatCost,
  habitsNote,
  mayNote,
  runCost,
  totalNote,
  startNote,
} from "@/lib/costs";
import { RULES } from "@/test/rules";

const NO_TARGET: Target = { scene: 1, shot: null, effect: null, asset_kind: null, asset_id: null, image: null };

function output(step: string, shot: string | null, perTake: number | null): OutputCost {
  return {
    step,
    target: { ...NO_TARGET, shot },
    spent: { cost: 0, unpriced: 0, unrecorded: 0 },
    per_take: perTake,
    model: "fake/a",
    takes_per_output: 1,
    expected: perTake,
    needs_work: true,
    gap: perTake === null ? "No price" : null,
    take_gap: null,
  };
}

function costs(spent: number, expected: number, fields: Partial<Costs> = {}): Costs {
  const all = { complete: true, gaps: [], finished: false, ...fields };
  return { spent: { cost: spent, unpriced: 0, unrecorded: 0 }, expected, ...all };
}

it("formats amounts to the cent, and tiny ones as under a cent", () => {
  expect(formatCost(4.2, "USD")).toBe("$4.20");
  expect(formatCost(0, "USD")).toBe("$0.00");
  expect(formatCost(0.0004, "USD")).toBe("<$0.01");
  expect(formatCost(1234.567, "USD")).toBe("$1,234.57");
});

it("says what spent leaves out", () => {
  expect(describeSpent({ cost: 4.21, unpriced: 0, unrecorded: 0 }, "USD")).toBe("$4.21");
  expect(describeSpent({ cost: 4.21, unpriced: 1, unrecorded: 3 }, "USD")).toBe(
    "$4.21 + 1 call without a price + 3 earlier takes not recorded",
  );
});

it("says expected is at least what's known when some of it isn't", () => {
  expect(describeExpected(costs(0, 11.5), "USD")).toBe("about $11.50");
  expect(describeExpected(costs(0, 11.5, { complete: false, gaps: ["No price"] }), "USD")).toBe("at least $11.50");
  expect(describeCosts(costs(4.21, 11.5), "USD")).toBe("$4.21 spent · about $11.50 when done");
});

it("says only what something finished cost", () => {
  expect(describeCosts(costs(2.17, 2.17, { finished: true }), "USD")).toBe("$2.17 spent");
  const old = { ...costs(0.2, 0.87, { finished: true }), spent: { cost: 0.2, unpriced: 0, unrecorded: 3 } };
  expect(describeCosts(old, "USD")).toBe("about $0.87 spent, counting 3 earlier takes at today's prices");
});

it("adds up what a run's outputs cost, counting those without a known cost", () => {
  const scene: SceneCosts = {
    currency: "USD",
    total: costs(0, 0),
    scene: costs(0, 0),
    shots: [],
    outputs: [output("video", "shot_01", 0.4), output("video", "shot_02", 0.8), output("lipsync", "shot_01", null)],
    takes_per_output: {},
  };
  const outputs = costsByOutput(scene);

  const both = runCost(outputs, ["video/shot_01", "video/shot_02"]);
  expect(both.cost).toBeCloseTo(1.2);
  expect(both.unknown).toBe(0);
  expect(runCost(outputs, ["video/shot_01", "lipsync/shot_01", "keyframe/shot_01"])).toEqual({ cost: 0.4, unknown: 2 });
});

it("counts a price that leaves something out as only part of what it costs", () => {
  const reply = "Script leaves out its output tokens until a take has been made with fake/text";
  const outputs = costsByOutput({
    outputs: [output("video", "shot_01", 0.8), { ...output("script", null, 0.02), gap: reply }],
  } as SceneCosts);

  expect(runCost(outputs, ["script"])).toEqual({ cost: 0.02, unknown: 1 });
  expect(aboutCost(runCost(outputs, ["script"]), "USD")).toBe("at least $0.02");
  expect(aboutCost(runCost(outputs, ["video/shot_01"]), "USD")).toBe("about $0.80");
});

it("explains the estimate by the takes the user usually makes", () => {
  expect(habitsNote({}, RULES.steps)).toBe("Expected as one take of each output, until you've made some.");
  expect(habitsNote({ video: 2.5, keyframe: 1.25 }, RULES.steps)).toBe(
    "Expected from how many takes you usually make of each: keyframe 1.3, video 2.5; one for the rest.",
  );
});

it("says about what a run costs, and nothing for what costs nothing", () => {
  expect(aboutCost({ cost: 2.4, unknown: 0 }, "USD")).toBe("about $2.40");
  expect(aboutCost({ cost: 2.4, unknown: 0 }, "USD", true)).toBe("up to about $2.40");
  expect(aboutCost({ cost: 0, unknown: 0 }, "USD")).toBe("");
});

it("says what's true of a run's cost when some of it isn't known", () => {
  expect(aboutCost({ cost: 2.4, unknown: 1 }, "USD")).toBe("at least $2.40");
  // It need not make all of what's in the sum, so that's neither the least it costs nor the most.
  expect(aboutCost({ cost: 2.4, unknown: 1 }, "USD", true)).toBe("up to about $2.40, plus what isn't known");
  expect(aboutCost({ cost: 0, unknown: 2 }, "USD")).toBe("cost not known");
  expect(aboutCost({ cost: 0, unknown: 2 }, "USD", true)).toBe("cost not known");
});

it("says what a question's list comes to, and nothing for what costs nothing", () => {
  expect(totalNote({ cost: 1.6, unknown: 0 }, "USD")).toBe("That's about $1.60, at one take of each.");
  expect(totalNote({ cost: 1.6, unknown: 1 }, "USD")).toBe("That's at least $1.60, at one take of each.");
  expect(totalNote({ cost: 0, unknown: 2 }, "USD")).toBe("What that costs isn't known.");
  expect(totalNote({ cost: 0, unknown: 0 }, "USD")).toBe("");
});

it("says what a run may go on to cost, if it makes all of that", () => {
  expect(mayNote({ cost: 1.98, unknown: 0 }, "USD", true)).toBe("That's about $1.98 more, if it makes all of them.");
  expect(mayNote({ cost: 1.98, unknown: 1 }, "USD", false)).toBe("That's at least $1.98, if it makes all of them.");
  expect(mayNote({ cost: 0, unknown: 1 }, "USD", true)).toBe("What those cost isn't known.");
  expect(mayNote({ cost: 0, unknown: 0 }, "USD", true)).toBe("");
});

it("says beside a button what it starts costs", () => {
  expect(startNote("writing it", { cost: 0.021, gap: null }, "USD")).toBe("Writing it costs about $0.02.");
  expect(startNote("a change", { cost: 0.021, gap: "It leaves out its reply" }, "USD")).toBe("A change costs at least $0.02.");
  expect(startNote("a change", { cost: null, gap: "No price is set" }, "USD")).toBe("What a change costs isn't known.");
  expect(startNote("a change", { cost: 0, gap: null }, "USD")).toBe("");
});
