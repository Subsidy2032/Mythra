import { describe, expect, it } from "vitest";

import type { Job, OutputCost, Script, SlotStatus, Target } from "@/lib/api";
import { sceneLabels } from "@/lib/numbering";
import { buildBoard, outputKey } from "@/lib/scene-board";
import { stagingNote, stepOffer, type StepOffer } from "@/lib/step-offer";
import { apiJob } from "@/test/models";
import { apiEntry, apiProject } from "@/test/projects";
import { RULES, STAGED } from "@/test/rules";

const NO_TARGET: Target = { scene: 1, shot: null, effect: null, asset_kind: null, asset_id: null, image: null };
const PENDING = { state: "pending", selected: null, takes: 0 } as const;
const STALE = { state: "stale" } as const;
const MODEL = "kling/kling-4.0";

/** A status row of scene 1, ready but not made yet unless said otherwise. */
function status(step: string, target: Partial<Target> = {}, fields: Partial<SlotStatus> = PENDING): SlotStatus {
  return {
    ...{ step, target: { ...NO_TARGET, ...target }, state: "done", ready: true, takes: 1, selected: 1, message: null },
    ...{ needs: null, refusal: null, settings: {}, seed: null, seed_from: null, waits_for: [], remade_after: [] },
    ...{ other_model: null, made_from: [], made_before: [], failed_again: false, run_changes: null },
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

/**
 * What ▶ offers for the one step these outputs are of. price: what a take of each costs, or of each by its key; free:
 * by key, those that call no model.
 */
function offer(
  statuses: SlotStatus[],
  { price = 0.8, gap = null, jobs = [], free = [] }: {
    price?: number | null | Record<string, number | null>;
    gap?: string | null;
    jobs?: Job[];
    free?: string[];
  } = {},
): StepOffer | null {
  const [progress] = buildBoard(RULES.steps, statuses, SCRIPT, jobs).progress;
  const costs = new Map(
    statuses.map((each) => {
      const key = outputKey(each);
      const per_take = free.includes(key) ? 0 : price !== null && typeof price === "object" ? price[key] : price;
      const why = per_take === null ? "Video: kling/kling-4.0 has no price" : gap;
      return [key, { per_take, model: free.includes(key) ? null : MODEL, gap: why } as OutputCost];
    }),
  );
  const context = { labels: LABELS, project: PROJECT, costs, currency: "USD" };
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
      ...{ mixed: false, gaps: [], again: [], leaves: [], each: false },
    });
  });

  it("calls a sound effect by its shot too, a scene's own output by its step, and a reference image by its name", () => {
    expect(names(offer([status("sound_effect", { shot: "shot_01", effect: "sfx_01" })]))).toEqual(["Shot 2, Effect 1"]);
    expect(names(offer([status("music")]))).toEqual(["Music"]);
    expect(names(offer([reference("mara"), reference("mara", "side")]))).toEqual(["Mara", "Mara: Side view"]);
  });

  it("is a job each for reference images alone", () => {
    expect([offer([reference("mara")])?.each, offer([video("shot_02")])?.each]).toEqual([true, false]);
  });

  it("has no price only when all of it costs nothing", () => {
    const [first, second] = ["video/shot_02", "video/shot_01"];
    const priced = (price: Record<string, number | null>, free: string[] = []) => {
      const offered = offer([video("shot_02"), video("shot_01")], { price, free })!;
      return [offered.price, offered.outputs.map((each) => each.price), offered.model, offered.mixed];
    };
    const costless = ["costs nothing", "costs nothing"];

    // A model of one's own makes them for nothing, and it's the one that makes them all the same.
    expect(priced({ [first]: 0, [second]: 0 })).toEqual(["", costless, MODEL, false]);
    expect(priced({}, [first, second])).toEqual(["", costless, null, false]);
    expect(offer([video("shot_02")], { price: 0 })?.title).toBe("Make the one video that can be made now");
    // What calls no model, such as a keyframe cropped out of another, isn't said to be made with it.
    expect(priced({ [second]: 0.8 }, [first])).toEqual(["about $0.80", ["costs nothing", "about $0.80"], MODEL, true]);
    expect(priced({ [first]: 0.8, [second]: null })).toEqual(["at least $0.80", ["about $0.80", "cost not known"], MODEL, false]);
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
    expect(names(offered)).toEqual(["Shot 2"]);
    expect(offered?.leaves).toEqual([{ outputs: "Shot 1", reason: "Being made already, or queued to be" }]);
  });
});

describe("what ▶ says of what's made again", () => {
  const one = "The new take is used once it's made, and the one there is now is kept.";
  const several = "Each new take is used once it's made, and the one there is now is kept.";
  const FAILED = { state: "failed" } as const;
  const AGAIN = { state: "failed", failed_again: true } as const;
  const again = (...fields: Partial<SlotStatus>[]) =>
    offer(fields.map((each, index) => video(SHOTS[index].id, each)))?.again;

  it("names what's out of date, unless that's all of it", () => {
    expect(again(STALE)).toEqual([`It's out of date, so it's made again. ${one}`]);
    expect(again(STALE, STALE)).toEqual([`They're all out of date, so they're made again. ${several}`]);
    expect(again(STALE, PENDING, STALE)).toEqual([`Shot 1 and Shot 3 are out of date, so they're made again. ${several}`]);
    expect(again(STALE, PENDING)).toEqual([`Shot 1 is out of date, so it's made again. ${one}`]);
  });

  it("says that a take in use is up to date though another one failed, and how it's kept", () => {
    const keep = "To keep the one there is, which costs nothing, press \"Keep as it is\" in its takes.";
    expect(again(AGAIN)).toEqual([`Only another take of it failed: the one in use is up to date. ${one} ${keep}`]);
    expect(again(PENDING, AGAIN)).toEqual([`Only another take of Shot 2 failed: the one in use is up to date. ${one} ${keep}`]);
    expect(again(AGAIN, STALE, AGAIN)).toEqual([
      `Shot 2 is out of date, so it's made again. ${one}`,
      `Only another take of Shot 1 and Shot 3 failed: those in use are up to date. ${several} ` +
        "To keep those there are, which costs nothing, press \"Keep as it is\" in their takes.",
    ]);
  });

  it("says why the API has a take out of date, and what a run changes of it", () => {
    const why = "Shot 2 says something else now";
    const changes = "A run stages Shot 2 again and leaves the rest as it is.";
    const staging = { ...STALE, message: why, run_changes: changes };
    expect(again(staging)).toEqual([`It's out of date, so it's made again. ${one}`, `${why}. ${changes}`]);
    expect(again(PENDING, staging)).toEqual([`Shot 2 is out of date, so it's made again. ${one}`, `Shot 2: ${why}. ${changes}`]);
    // Why one failed is on its page, not in the question; what a run changes of the take there is, is.
    expect(again({ ...FAILED, message: "Kit is busy", run_changes: changes })).toEqual([
      `It failed, so it's made again. ${one}`,
      changes,
    ]);
    // Nothing is changed of an output without a take.
    expect(again({ ...PENDING, message: "Waits for its set" })).toEqual([]);
  });

  it("says so of what failed over a take that isn't up to date either, and nothing of what has none", () => {
    expect(again(FAILED, PENDING)).toEqual([`Shot 1 failed, so it's made again. ${one}`]);
    expect(again(FAILED, FAILED)).toEqual([`They all failed, so they're made again. ${several}`]);
    expect(again({ ...PENDING, state: "failed" }, PENDING)).toEqual([]);
  });
});

it("offers nothing with nothing to make, and nothing to press with only what can't be made", () => {
  expect(offer([video("shot_02", {})])).toBeNull();
  const ratio = "kling/kling-4.0 can't make 21:9";
  const refused = offer([video("shot_02", { ...PENDING, refusal: ratio, message: ratio })]);
  expect([refused?.outputs, refused?.title]).toEqual([[], `Video can't be made as the scene is now: ${ratio}`]);
});

describe("what's said of a staging before its scene is run", () => {
  const SET = { scene: null, asset_kind: "location", asset_id: "town" } as const;
  const why = "Shot 2 says something else now";
  const changes = "A run stages Shot 2 again and leaves the rest as it is.";
  const behind = (step: string, target: Partial<Target> = {}) => ({ remade_after: [{ step, target: { ...NO_TARGET, ...target } }] });
  const note = (fields: Partial<Record<"script" | "set" | "staging" | "plate", Partial<SlotStatus>>>, jobs: Job[] = []) =>
    stagingNote(
      buildBoard(
        STAGED,
        [
          status("script", {}, fields.script ?? {}),
          status("set", SET, fields.set ?? {}),
          status("staging", { ...SET, scene: 1 }, fields.staging ?? {}),
          status("plate", { shot: "shot_02" }, fields.plate ?? {}),
        ],
        SCRIPT,
        jobs,
      ),
      "spot",
    );

  it("is nothing while the run leaves it as it is, or there's none yet", () => {
    expect(note({})).toBeNull();
    expect(note({ plate: STALE })).toBeNull();
    expect(note({ staging: PENDING, plate: { ...PENDING, ready: false } })).toBeNull();
  });

  it("is why the run stages some of it again, and what", () => {
    expect(note({ staging: { ...STALE, message: why, run_changes: changes } })).toBe(`Staging: ${why}. ${changes}`);
    expect(note({ staging: { state: "failed", failed_again: true, message: "Kit is busy" } })).toBe(
      "Staging: another take is made of it, and the one there is now is kept.",
    );
  });

  it("is that all of it goes with a script that's written again, whatever its status says", () => {
    const all = "Once the script is written, all of the spot is staged anew from it; the staging there is now stays among its takes.";
    expect(note({ script: STALE, staging: behind("script") })).toBe(all);
    expect(note({ script: STALE, staging: { ...STALE, message: why, run_changes: changes } })).toBe(all);
  });

  it("is that it may be staged again, while its set is being made", () => {
    const making = [apiJob({ kind: "generate_asset", scene: null, step: "set", asset_kind: "location", asset_id: "town" })];
    expect(note({ staging: behind("set", SET) }, making)).toBe(
      "What of the staging doesn't fit its set once that's made is staged again.",
    );
  });

  it("is that it stays though its set has changed, when its plates are to be drawn in that", () => {
    const made_before = [{ step: "set", target: { ...NO_TARGET, ...SET } }];
    expect(note({ staging: { made_before }, plate: STALE })).toContain("Everyone still fits, so the staging stays");
    expect(note({ staging: { made_before } })).toBeNull();
  });
});
