import { describe, expect, it } from "vitest";

import type { Job, OutputCost, Script, SlotStatus, Target } from "@/lib/api";
import { sceneLabels } from "@/lib/numbering";
import { buildBoard, outputKey } from "@/lib/scene-board";
import { stepOffer, stillWhole, type StepOffer } from "@/lib/step-offer";
import { apiJob } from "@/test/models";
import { apiEntry, apiProject } from "@/test/projects";
import { RULES } from "@/test/rules";

const NO_TARGET: Target = { scene: 1, shot: null, effect: null, asset_kind: null, asset_id: null, image: null };
const PENDING = { state: "pending", selected: null, takes: 0 } as const;
const STALE = { state: "stale" } as const;
const MODEL = "kling/kling-4.0";

/** A status row of scene 1, ready but not made yet unless said otherwise. */
function status(step: string, target: Partial<Target> = {}, fields: Partial<SlotStatus> = PENDING): SlotStatus {
  return {
    ...{ step, target: { ...NO_TARGET, ...target }, state: "done", ready: true, takes: 1, selected: 1, message: null },
    ...{ needs: null, refusal: null, settings: {}, seed: null, seed_from: null, waits_for: [], remade_after: [] },
    ...{ other_model: null, made_from: [] },
    ...fields,
  };
}

const video = (shot: string, fields: Partial<SlotStatus> = PENDING) => status("video", { shot }, fields);
const reference = (id: string, image: string | null = null) =>
  status("reference_image", { scene: null, asset_kind: "character", asset_id: id, image });

const SHOTS = [{ id: "shot_02", effects: [] }, { id: "shot_01", effects: ["sfx_01"] }, { id: "shot_03", effects: [] }];
const LABELS = sceneLabels([{ number: 1, shots: SHOTS }], 1);
const SCRIPT = { shots: SHOTS.map(({ id }) => ({ id, sounds: [] })) } as unknown as Script;
const PROJECT = apiProject({
  characters: [apiEntry({ id: "mara", name: "Mara", extra_images: [{ id: "side", label: "Side view", description: "" }] })],
});

/** What ▶ offers for the one step these outputs are of. price: what a take of each costs, or of each by its key. */
function offer(
  statuses: SlotStatus[],
  { price = 0.8, gap = null, jobs = [] }: {
    price?: number | null | Record<string, number | null>;
    gap?: string | null;
    jobs?: Job[];
  } = {},
): StepOffer | null {
  const [progress] = buildBoard(RULES.steps, statuses, SCRIPT, jobs).progress;
  const costs = new Map(
    statuses.map((each) => {
      const key = outputKey(each);
      const per_take = price !== null && typeof price === "object" ? price[key] : price;
      return [key, { per_take, gap: per_take === null ? "Video: kling/kling-4.0 has no price" : gap } as OutputCost];
    }),
  );
  const context = { labels: LABELS, project: PROJECT, costs, currency: "USD", model: MODEL };
  return stepOffer(progress, context, "scene");
}

const names = (offered: StepOffer | null) => offered?.outputs.map(({ name }) => name);

describe("what ▶ offers to make", () => {
  it("is each output by its name with what a take costs, and what they come to", () => {
    const offered = offer([video("shot_02"), video("shot_01")]);

    const of = (shot: string) => ({ step: "video", target: { ...NO_TARGET, shot }, price: "about $0.80" });
    expect(offered).toEqual({
      title: "Make the 2 video that can be made now, about $1.60",
      outputs: [
        { key: "video/shot_02", name: "Shot 1", ...of("shot_02") },
        { key: "video/shot_01", name: "Shot 2", ...of("shot_01") },
      ],
      price: "about $1.60",
      total: "That's about $1.60, at one take of each.",
      model: MODEL,
      ...{ mixed: false, gaps: [], again: "", leaves: [], whole: true },
    });
  });

  it("calls a sound effect by its shot too, a scene's own output by its step, and a reference image by its name", () => {
    expect(names(offer([status("sound_effect", { shot: "shot_01", effect: "sfx_01" })]))).toEqual(["Shot 2, Effect 1"]);
    expect(names(offer([status("music")]))).toEqual(["Music"]);
    expect(names(offer([reference("mara"), reference("mara", "side")]))).toEqual(["Mara", "Mara: Side view"]);
  });

  it("has no price only when all of it costs nothing", () => {
    const [first, second] = ["video/shot_02", "video/shot_01"];
    const priced = (price: Record<string, number | null>) => {
      const offered = offer([video("shot_02"), video("shot_01")], { price })!;
      return [offered.price, offered.outputs.map((each) => each.price), offered.mixed];
    };

    expect(priced({ [first]: 0, [second]: 0 })).toEqual(["", ["costs nothing", "costs nothing"], false]);
    expect(offer([video("shot_02")], { price: 0 })?.title).toBe("Make the one video that can be made now");
    // What calls no model, such as a keyframe cropped out of another, isn't said to be made with it.
    expect(priced({ [first]: 0, [second]: 0.8 })).toEqual(["about $0.80", ["costs nothing", "about $0.80"], true]);
    expect(priced({ [first]: 0, [second]: null })).toEqual(["cost not known", ["costs nothing", "cost not known"], true]);
    expect(priced({ [first]: 0.8, [second]: null })).toEqual(["at least $0.80", ["about $0.80", "cost not known"], false]);
  });

  it("says once what its price leaves out, and why one isn't known", () => {
    const reply = "Script leaves out its output tokens until a take has been made with fake/text";
    const partly = offer([video("shot_02"), video("shot_01")], { gap: reply });
    expect([partly?.price, partly?.gaps]).toEqual(["at least $1.60", [`${reply}.`]]);
    expect(offer([video("shot_02"), video("shot_01")], { price: null })).toMatchObject({
      title: "Make the 2 video that can be made now, cost not known",
      total: "What that costs isn't known.",
      gaps: ["Video: kling/kling-4.0 has no price."],
    });
  });
});

describe("what ▶ says it leaves out", () => {
  it("is what else isn't done, with why, together where that's the same", () => {
    const ratio = "kling/kling-4.0 can't make 21:9";
    const refused = { ...PENDING, refusal: ratio, message: ratio };
    const offered = offer([video("shot_02", refused), video("shot_01"), video("shot_03", refused)]);
    expect(names(offered)).toEqual(["Shot 2"]);
    expect(offered?.leaves).toEqual([{ outputs: "Shot 1 and Shot 3", reason: ratio }]);

    const waiting = { ...PENDING, ready: false };
    const asks = offer([video("shot_02", waiting), video("shot_01", { ...waiting, needs: "Mark the speaker" }), video("shot_03")]);
    expect(asks?.leaves).toEqual([
      { outputs: "Shot 1", reason: "What it's made from isn't done yet" },
      { outputs: "Shot 2", reason: "Mark the speaker" },
    ]);
  });

  it("isn't what's done or not needed, unless a job has it", () => {
    const statuses = [video("shot_02", {}), video("shot_01"), video("shot_03", { state: "skipped", selected: null })];
    expect(offer(statuses)?.leaves).toEqual([]);

    const offered = offer(statuses, { jobs: [apiJob({ kind: "redo", step: "video", shot: "shot_02" })] });
    // And then a run of the whole step could make that one again, so what's offered is made on its own.
    expect([names(offered), offered?.whole]).toEqual([["Shot 2"], false]);
    expect(offered?.leaves).toEqual([{ outputs: "Shot 1", reason: "Being made already, or queued to be" }]);
  });
});

describe("what ▶ says of what's out of date", () => {
  const one = "The new take is used once it's made, and the one there is now is kept.";
  const several = "Each new take is used once it's made, and the one there is now is kept.";

  it("says that it's made again, by name unless that's all of it", () => {
    const again = (...fields: Partial<SlotStatus>[]) =>
      offer(fields.map((each, index) => video(SHOTS[index].id, each)))?.again;

    expect(again(STALE)).toBe(`It's out of date, so it's made again. ${one}`);
    expect(again(STALE, STALE)).toBe(`They're all out of date, so they're made again. ${several}`);
    expect(again(STALE, PENDING, STALE)).toBe(`Shot 1 and Shot 3 are out of date, so they're made again. ${several}`);
    expect(again(STALE, PENDING)).toBe(`Shot 1 is out of date, so it's made again. ${one}`);
  });

  it("isn't said of what failed or was never made", () => {
    expect(offer([video("shot_02", { ...PENDING, state: "failed" }), video("shot_01")])?.again).toBe("");
  });
});

it("is made as one run of the step only while that makes nothing the question didn't list", () => {
  const first = video("shot_02");
  const asked = offer([first, video("shot_01", {})])!;
  const redo = apiJob({ kind: "redo", step: "video", shot: "shot_01" });

  expect(stillWhole(asked, asked)).toBe(true);
  // One of those it listed is made meanwhile, which the run then skips.
  expect(stillWhole(offer([first, video("shot_01")])!, asked)).toBe(true);
  // Another went out of date, or a job is making it, or nothing says how the rest stand.
  expect(stillWhole(asked, offer([first, video("shot_01", STALE)]))).toBe(false);
  expect(stillWhole(asked, offer([first, video("shot_01", {})], { jobs: [redo] }))).toBe(false);
  expect(stillWhole(asked, null)).toBe(false);
  // It was to be a job each as it was asked.
  expect(stillWhole(offer([first, video("shot_01", {})], { jobs: [redo] })!, asked)).toBe(false);
});

it("offers nothing with nothing to make, and nothing to press with only what can't be made", () => {
  expect(offer([video("shot_02", {})])).toBeNull();
  const ratio = "kling/kling-4.0 can't make 21:9";
  const refused = offer([video("shot_02", { ...PENDING, refusal: ratio, message: ratio })]);
  expect([refused?.outputs, refused?.title]).toEqual([[], `Video can't be made as the scene is now: ${ratio}`]);
});
