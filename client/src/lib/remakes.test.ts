import { describe, expect, it } from "vitest";

import type { Editing, OutputCost, Script, SlotStatus, Target } from "@/lib/api";
import { costsByOutput } from "@/lib/costs";
import { sceneLabels } from "@/lib/numbering";
import { madeFirst, putOutOfDate, remakeOffer, remakeRequest, sceneRunGoesOn, type RemakeOffer } from "@/lib/remakes";
import { buildBoard, outputKey } from "@/lib/scene-board";
import { apiJob } from "@/test/models";
import { RULES } from "@/test/rules";

const NO_TARGET: Target = { scene: 1, shot: null, effect: null, asset_kind: null, asset_id: null, image: null };
const NEW = "kling/kling-4.0";
const OTHER = { made_by: "fake/cheap", now: NEW };
const SHOTS = ["shot_02", "shot_01", "shot_03"];
const step = (name: string) => RULES.steps.find((each) => each.name === name)!;

/** A status row of scene 1, done and ready unless said otherwise. */
function status(name: string, target: Partial<Target> = {}, fields: Partial<SlotStatus> = {}): SlotStatus {
  return {
    ...{ step: name, target: { ...NO_TARGET, ...target }, state: "done", ready: true, takes: 1, selected: 1, message: null },
    ...{ needs: null, refusal: null, settings: {}, seed: null, seed_from: null, waits_for: [], remade_after: [] },
    ...{ other_model: null, made_from: [], made_before: [], failed_again: false, run_changes: null },
    ...fields,
  };
}

const video = (shot: string, fields: Partial<SlotStatus> = {}) => status("video", { shot }, { other_model: OTHER, ...fields });
const output = (name: string, shot: string) => ({ step: name, target: { ...NO_TARGET, shot } });
const madeFrom = (...keys: string[]) => ({ made_from: keys });
const videos = (...shots: string[]) => madeFrom(...shots.map((shot) => `video/${shot}`));

const SCRIPT = {
  shots: SHOTS.map((id) => ({ id, sounds: id === "shot_01" ? [{ id: "sfx_01" }] : [] })),
} as unknown as Script;
const NUMBERED = SHOTS.map((id) => ({ id, effects: id === "shot_01" ? ["sfx_01"] : [] }));
const LABELS = sceneLabels([{ number: 1, shots: NUMBERED }], 1);

const cost = (name: string, shot: string, per_take: number | null, effect: string | null = null): OutputCost => ({
  ...{ step: name, target: { ...NO_TARGET, shot, effect }, spent: { cost: 0, unpriced: 0, unrecorded: 0 } },
  ...{ per_take, model: NEW, takes_per_output: 1, expected: 0, needs_work: false, gap: null, take_gap: null },
});
const COSTS = costsByOutput({ outputs: SHOTS.map((shot) => cost("video", shot, 0.8)) } as never);

/** What's edited about each of these takes, by shot. */
const edited = (takes: Record<string, string[]>) => {
  const edits = (of: string[]) => Object.fromEntries(of.map((take) => [take, {}]));
  return { shots: Object.fromEntries(Object.entries(takes).map(([shot, of]) => [shot, edits(of)])) } as unknown as Editing;
};

function offer(
  statuses: SlotStatus[],
  { name = "video", jobs = [], editing = edited({}) }: { name?: string; jobs?: Parameters<typeof buildBoard>[3]; editing?: Editing } = {},
): RemakeOffer | null {
  const board = buildBoard(RULES.steps, statuses, SCRIPT, jobs);
  return remakeOffer(board, step(name), { labels: LABELS, costs: COSTS, editing, picture: "video" });
}

const keys = (offered: RemakeOffer | null) => offered?.outputs.map(({ key }) => key);

describe("what's offered to be made again", () => {
  it("is what another model made and is done, in the script's order, with its take, its maker and its price", () => {
    const own = video("shot_03", { other_model: null });
    const offered = offer([video("shot_01", { selected: 3, takes: 3 }), video("shot_02"), own]);

    expect(offered?.model).toBe(NEW);
    const all = { effect: null, madeBy: "fake/cheap", perTake: 0.8, edited: false, behind: [] };
    expect(offered?.outputs).toEqual([
      { key: "video/shot_02", name: "Shot 1", shot: "shot_02", take: 1, ...all },
      { key: "video/shot_01", name: "Shot 2", shot: "shot_01", take: 3, ...all },
    ]);
    expect(offered?.later).toBe(0);
  });

  it("names a sound effect with its shot, and says when its price isn't known", () => {
    const effect = status("sound_effect", { shot: "shot_01", effect: "sfx_01" }, { other_model: OTHER });
    const [offered] = offer([effect], { name: "sound_effect" })!.outputs;
    expect([offered.name, offered.effect, offered.perTake]).toEqual(["Shot 2, Effect 1", "sfx_01", null]);
  });

  it("isn't what a job has, needs work, or waits, which is only counted when it can be made again later", () => {
    const making = apiJob({ kind: "redo", step: "video", shot: "shot_02" });
    const stale = output("keyframe", "shot_03");
    const statuses = [video("shot_01"), video("shot_02"), video("shot_03", { remade_after: [stale] })];

    const offered = offer(statuses, { jobs: [making] });

    // Shot 3's keyframe is to be made again, which would have its video made, and paid for, twice.
    expect([keys(offered), offered?.later]).toEqual([["video/shot_01"], 1]);
    const asks = offer([video("shot_01"), video("shot_02", { ready: false, needs: "Mark the speaker" })]);
    expect([keys(asks), asks?.later]).toEqual([["video/shot_01"], 1]);
    // Out of date, it's ▶'s to make.
    expect(offer([video("shot_01", { state: "stale", other_model: null })])).toBeNull();
    expect(offer([video("shot_03", { remade_after: [stale] })])).toBeNull();
  });

  it("isn't made from what a job is to make, directly or through others, whichever model made that", () => {
    const keyframe = (shot: string) => status("keyframe", { shot }, madeFrom("reference_image/character/mara"));
    const mara = status("reference_image", { scene: null, asset_kind: "character", asset_id: "mara" });
    const lipsync = (shot: string) => status("lipsync", { shot }, { other_model: OTHER, ...videos(shot) });
    const scene = [
      mara, keyframe("shot_01"), keyframe("shot_02"),
      status("video", { shot: "shot_01" }, madeFrom("keyframe/shot_01")),
      status("video", { shot: "shot_02" }, madeFrom("keyframe/shot_02")),
      lipsync("shot_01"), lipsync("shot_02"),
    ];
    const left = (...jobs: Parameters<typeof buildBoard>[3]) => {
      const offered = offer(scene, { name: "lipsync", jobs });
      return [keys(offered), offered?.later];
    };

    expect(left()).toEqual([["lipsync/shot_02", "lipsync/shot_01"], 0]);
    const again = apiJob({ kind: "redo", step: "keyframe", shot: "shot_02" });
    expect(left(again)).toEqual([["lipsync/shot_01"], 1]);
    const making = { step: "keyframe", scene: 1, shot: "shot_02" };
    expect(left({ ...again, status: "running", current: [making] })).toEqual([["lipsync/shot_01"], 1]);
    // Mara's image is behind both, so there's nothing to offer until it's made.
    const image = { asset_kind: "character", asset_id: "mara" } as const;
    expect(left(apiJob({ kind: "generate_asset", scene: null, step: "reference_image", ...image }))).toEqual([
      undefined, undefined,
    ]);
  });

  it("is only for a step with an output for each shot or sound effect", () => {
    expect(offer([status("music", {}, { other_model: OTHER })], { name: "music" })).toBeNull();
    expect(offer([status("script", {}, { other_model: OTHER })], { name: "script" })).toBeNull();
  });

  it("says which clips were edited by hand, by the take in use, and of no other step", () => {
    const editing = edited({ shot_01: ["1"], shot_02: ["1"] });
    const offered = offer([video("shot_01"), video("shot_02", { selected: 2, takes: 2 })], { editing });
    // Shot 1's edits are its first take's, which isn't in use.
    expect(offered?.outputs.map((each) => [each.name, each.edited])).toEqual([["Shot 1", false], ["Shot 2", true]]);
    const voice = offer([status("voice", { shot: "shot_01" }, { other_model: OTHER })], { name: "voice", editing });
    expect(voice?.outputs.map((each) => each.edited)).toEqual([false]);
  });
});

describe("what's said of the outputs ticked", () => {
  const scene = [
    video("shot_01"),
    video("shot_02"),
    status("lipsync", { shot: "shot_01" }, videos("shot_01")),
    status("lipsync", { shot: "shot_02" }, { ...videos("shot_02"), state: "stale" }),
    status("lipsync", { shot: "shot_03" }, { ...videos("shot_01"), state: "skipped", selected: null, takes: 0 }),
    status("assembly", {}, videos("shot_01", "shot_02")),
  ];

  it("puts out of date what's made from them, but for what already is and what isn't made", () => {
    const offered = offer(scene)!;
    const put = (...chosen: string[]) => putOutOfDate(offered, chosen).map(outputKey).sort();

    expect(put("video/shot_01", "video/shot_02")).toEqual(["assembly", "lipsync/shot_01"]);
    expect(put("video/shot_02")).toEqual(["assembly"]);
    expect(put()).toEqual([]);
  });

  it("puts out of date a keyframe drawn with another, unless it's made again itself", () => {
    const keyframe = (shot: string, fields: Partial<SlotStatus> = {}) =>
      status("keyframe", { shot }, { other_model: OTHER, ...fields });
    const drawnWith = madeFrom("keyframe/shot_01");
    const offered = offer([keyframe("shot_01"), keyframe("shot_02", drawnWith)], { name: "keyframe" })!;

    expect(putOutOfDate(offered, ["keyframe/shot_01"]).map(outputKey)).toEqual(["keyframe/shot_02"]);
    expect(putOutOfDate(offered, ["keyframe/shot_01", "keyframe/shot_02"])).toEqual([]);
  });

  it("names the steps behind them that another model made too, reference images as well, but not the script", () => {
    const image = status("reference_image", { scene: null, asset_kind: "character", asset_id: "mara" }, { other_model: OTHER });
    const own = status("reference_image", { scene: null, asset_kind: "location", asset_id: "tower" });
    const offered = offer([
      status("script", {}, { other_model: OTHER }),
      image,
      own,
      status("voice", { shot: "shot_01" }, { other_model: OTHER }),
      status("voice", { shot: "shot_02" }),
      status("keyframe", { shot: "shot_02" }, madeFrom("script", "reference_image/character/mara")),
      video("shot_01", madeFrom("script", "voice/shot_01", "reference_image/location/tower")),
      video("shot_02", madeFrom("script", "voice/shot_02", "keyframe/shot_02")),
    ])!;

    // Mara's image is behind Shot 1's video through its keyframe.
    expect(madeFirst(offered, ["video/shot_01", "video/shot_02"])).toEqual(["Reference images", "Voice"]);
    expect(madeFirst(offered, ["video/shot_02"])).toEqual(["Reference images"]);
    expect(madeFirst(offered, ["video/shot_01"])).toEqual(["Voice"]);
    expect(madeFirst(offered, [])).toEqual([]);
  });

  it("asks for them alone, each by its take, with the model that was shown", () => {
    const offered = offer([video("shot_01", { selected: 2, takes: 2 }), video("shot_02")])!;
    expect(remakeRequest(offered, ["video/shot_01"])).toEqual({
      action: "redo",
      step: "video",
      remake: { model: NEW, outputs: [{ shot: "shot_01", effect: null, take: 2 }] },
    });
  });
});

it("waits for a run of the scene, but not for one asked to stop, another scene's or a step's", () => {
  const run = apiJob({ kind: "run_all", scene: 1, status: "running" });
  expect(sceneRunGoesOn([run], 1)).toBe(true);
  expect(sceneRunGoesOn([{ ...run, status: "queued" }], 1)).toBe(true);
  expect(sceneRunGoesOn([{ ...run, cancel_requested: true }], 1)).toBe(false);
  expect(sceneRunGoesOn([run], 2)).toBe(false);
  expect(sceneRunGoesOn([apiJob({ kind: "run", step: "video", scene: 1 })], 1)).toBe(false);
});
