import { expect, it } from "vitest";

import type { Job, JobTarget, Numbering, Script, SlotState, SlotStatus, Target } from "@/lib/api";
import { sceneLabels } from "@/lib/numbering";
import {
  buildBoard,
  cellState,
  describeFailure,
  describeJob,
  describeOutputs,
  describeWaits,
  editsWait,
  filmBehind,
  filmStep,
  filmWaitsFor,
  imagesRefused,
  imagesToAskFor,
  imagesToMake,
  leftOutOfRun,
  held,
  locationOf,
  makingAny,
  makingInScene,
  ofBible,
  outOfDateNotice,
  outOfDateWith,
  outputKey,
  parseOutputKey,
  problemOf,
  sceneProblem,
  progressOf,
  referenceName,
  referenceParts,
  refusedOutputs,
  runMayMake,
  runSummary,
  videosOfRun,
  scriptFailure,
  setWaits,
  shotWaitsFor,
  slotOf,
  placesWait,
  stagedThere,
  stagingWaits,
  stateLabel,
  stillToMake,
  stepRunTitle,
  takeNotices,
  turnedOff,
  unfilmed,
  waitingImages,
  waitingOnUser,
  toMakeTitle,
  whyRefused,
  writingScript,
  type Cell,
  type CellState,
  type ScriptFailure,
  type StepCount,
  type StepProgress,
} from "@/lib/scene-board";
import { setStep } from "@/lib/workflow";
import { apiJob } from "@/test/models";
import { apiEntry, apiProject } from "@/test/projects";
import { RULES, STAGED } from "@/test/rules";

const STEPS = RULES.steps;
// What a run without the videos leaves out.
const LATER = STEPS.filter((step) => step.from_picture).map((step) => step.name);
const NO_TARGET: Target = { scene: 1, shot: null, effect: null, asset_kind: null, asset_id: null, image: null };

// Scene 1 at one of its places, as its staging there is for.
const AT_TOWN = { scene: 1, asset_kind: "location", asset_id: "town" } as const;

// Scene 1 was deleted and scene 2's script written again, so its shots and effects carry on from the first script's
// IDs; they're named by their places all the same.
const NUMBERING: Numbering = [
  { number: 2, shots: [{ id: "shot_04", effects: ["sfx_05", "sfx_06"] }, { id: "shot_05", effects: ["sfx_07"] }] },
  { number: 4, shots: [] },
];

/** A status row of scene 1, done and ready unless said otherwise. */
function status(step: string, target: Partial<Target> = {}, fields: Partial<SlotStatus> = {}): SlotStatus {
  return {
    step,
    target: { ...NO_TARGET, ...target },
    state: "done",
    ready: true,
    takes: 1,
    selected: 1,
    message: null,
    needs: null,
    refusal: null,
    settings: {},
    seed: null,
    seed_from: null,
    waits_for: [],
    remade_after: [],
    other_model: null,
    made_from: [],
    made_before: [],
    failed_again: false,
    run_changes: null,
    ...fields,
  };
}

const reference = (id: string, fields: Partial<SlotStatus> = {}) =>
  status("reference_image", { scene: null, asset_kind: "character", asset_id: id }, fields);

const job = apiJob;

const PROJECT = apiProject({
  characters: [apiEntry({ id: "mara", name: "Mara" })],
  props: [apiEntry({ id: "fizz", name: "Fizz", must_match: true })],
});

const shot = (id: string, sounds: string[] = []): Script["shots"][number] => ({
  id,
  visual: `Visual of ${id}`,
  camera: "",
  location: null,
  characters: [],
  props: [],
  images: {},
  line: "",
  speaker: null,
  line_kind: "narration",
  sounds: sounds.map((effect) => ({ id: effect, description: effect, start_seconds: 0, duration_seconds: 1 })),
});

// The script lists shot_02 first: the board follows the script, not the status.
const SCRIPT: Script = {
  summary: "Mara climbs the tower.",
  music: { needed: true, description: "Strings" },
  ambience: { needed: false, description: "" },
  shots: [shot("shot_02"), shot("shot_01", ["sfx_01", "sfx_02"])],
  new_characters: [],
  new_locations: [],
  new_props: [],
  new_images: [],
};

const STATUS: SlotStatus[] = [
  status("script"),
  reference("mara"),
  status("voice", { shot: "shot_01" }),
  status("voice", { shot: "shot_02" }, { state: "stale", message: "The line changed" }),
  status("video", { shot: "shot_01" }, { state: "pending", selected: null, takes: 0 }),
  status("video", { shot: "shot_02" }, { state: "pending", selected: null, takes: 0, ready: false }),
  status("lipsync", { shot: "shot_01" }, { state: "skipped" }),
  status("sound_effect", { shot: "shot_01", effect: "sfx_01" }),
  status("sound_effect", { shot: "shot_01", effect: "sfx_02" }, { state: "failed", message: "Too long" }),
  status("music", {}, { state: "pending", selected: null, takes: 0, ready: false }),
];

it("lays a scene out as its script, references, a row per shot and the scene's own outputs", () => {
  const board = buildBoard(STEPS, STATUS, SCRIPT, []);

  expect(board.script?.key).toBe("script");
  expect(board.references.map((cell) => cell.key)).toEqual(["reference_image/character/mara"]);
  expect(board.shotSteps.map((step) => step.name)).toEqual(["voice", "keyframe", "end_frame", "video", "lipsync", "sound_effect"]);
  expect(board.shots.map((row) => row.id)).toEqual(["shot_02", "shot_01"]);
  const [second, first] = board.shots;
  expect(second.shot?.visual).toBe("Visual of shot_02");
  expect(first.cells.sound_effect.map((cell) => cell.key)).toEqual([
    "sound_effect/shot_01/sfx_01",
    "sound_effect/shot_01/sfx_02",
  ]);
  expect(first.cells.keyframe).toBeUndefined();
  expect(board.sceneCells.map((cell) => cell.key)).toEqual(["music"]);
});

it("sets the scene's video apart from its other outputs, with the captions it plays with", () => {
  const statuses = [
    ...STATUS,
    status("subtitles"),
    status("assembly", {}, { state: "stale", message: null }),
  ];
  const board = buildBoard(STEPS, statuses, SCRIPT, []);

  expect(board.sceneVideo?.key).toBe("assembly");
  expect(board.captions?.key).toBe("subtitles");
  expect(board.sceneCells.map((cell) => cell.key)).toEqual(["music", "subtitles"]);
  expect(runSummary(board).map(({ step }) => step.name)).toContain("assembly");
});

it("says why the scene can't be put together when its captions are what's refused", () => {
  const board = (captions: Partial<SlotStatus>, video: Partial<SlotStatus> = {}) =>
    buildBoard(
      STEPS,
      [
        ...STATUS,
        status("subtitles", {}, { state: "stale", message: "The dissolve doesn't fit", ...captions }),
        status("assembly", {}, { state: "stale", ready: false, message: null, ...video }),
      ],
      SCRIPT,
      [],
    );

  expect(sceneProblem(board({}))).toBe("The dissolve doesn't fit");
  expect(sceneProblem(board({ message: null }))).toBeNull();
  expect(sceneProblem(board({ ready: false }))).toBeNull();
  // Its own problem comes first.
  expect(sceneProblem(board({}, { state: "failed", ready: true, message: "The music ends early" }))).toBe("The music ends early");
});

it("says why the scene can't be put together while a run that leaves it out goes on", () => {
  const refusal = "The dissolve doesn't fit";
  const refused = { state: "stale", message: refusal, refusal } as const;
  const captions = status("subtitles", {}, refused);
  const waits_for = [{ step: captions.step, target: captions.target }];
  const statuses = [...STATUS, captions, status("assembly", {}, { state: "stale", ready: false, waits_for })];
  const problem = (jobs: Job[]) => sceneProblem(buildBoard(STEPS, statuses, SCRIPT, jobs));

  expect(problem([job({ status: "running" })])).toBe(refusal);
  // A job of the captions alone tries them, and says itself what's wrong.
  expect(problem([job({ kind: "run", step: "subtitles" })])).toBeNull();
});

it("says what's wrong with an output a player shows, but not that it waits for what it's made from", () => {
  const problem = (state: SlotState, fields: Partial<SlotStatus> = {}) =>
    problemOf(status("assembly", {}, { state, message: "The dissolve doesn't fit", ...fields }));

  expect(problem("failed")).toBe("The dissolve doesn't fit");
  expect(problem("failed", { ready: false })).toBe("The dissolve doesn't fit");
  // Never put together, or out of date, it can't be put together as it is.
  expect(problem("pending", { takes: 0, selected: null })).toBe("The dissolve doesn't fit");
  expect(problem("stale")).toBe("The dissolve doesn't fit");
  expect(problem("stale", { message: null })).toBeNull();
  expect(problem("pending", { ready: false })).toBeNull();
  expect(problem("stale", { ready: false })).toBeNull();
  expect(problem("done")).toBeNull();
  expect(problem("skipped")).toBeNull();
});

it("keeps a shot the script no longer has, after the script's", () => {
  const board = buildBoard(STEPS, [...STATUS, status("voice", { shot: "shot_09" })], SCRIPT, []);
  expect(board.shots.map((row) => [row.id, row.shot])).toEqual([
    ["shot_02", expect.anything()],
    ["shot_01", expect.anything()],
    ["shot_09", null],
  ]);
});

it("says what each step has done, what it can make now and what waits", () => {
  const progress = Object.fromEntries(buildBoard(STEPS, STATUS, SCRIPT, []).progress.map((each) => [each.step.name, each]));

  expect(Object.keys(progress)).toEqual(["script", "reference_image", "voice", "video", "lipsync", "sound_effect", "music"]);
  expect([progress.voice.done, progress.voice.total, progress.voice.state]).toEqual([1, 2, "stale"]);
  expect(progress.voice.runnable.map((cell) => cell.key)).toEqual(["voice/shot_02"]);
  // shot_02's video waits for what it's made from; shot_01's can be made.
  expect(progress.video.state).toBe("pending");
  expect(progress.video.runnable.map((cell) => cell.key)).toEqual(["video/shot_01"]);
  expect([progress.lipsync.done, progress.lipsync.state]).toEqual([1, "skipped"]);
  expect(progress.sound_effect.state).toBe("failed");
  expect([progress.music.state, progress.music.runnable]).toEqual(["waiting", []]);
});

it("names the shots' outputs a run stops before, since they need the user first", () => {
  const needs = "Mark the speaker's face on the keyframe";
  const statuses = [
    ...STATUS,
    status("lipsync", { shot: "shot_02" }, { state: "pending", selected: null, takes: 0, ready: false, needs }),
  ];
  const board = buildBoard(STEPS, statuses, SCRIPT, []);

  const labels = sceneLabels([{ number: 1, shots: [{ id: "shot_01", effects: [] }, { id: "shot_02", effects: [] }] }], 1);
  expect(waitingOnUser(board, labels, PROJECT)).toEqual([{ output: "Lip sync · Shot 2", needs }]);
  // A run without the videos doesn't come to it.
  expect(waitingOnUser(board, labels, PROJECT, LATER)).toEqual([]);
  // It isn't one a run of its step can make now.
  const lipsync = board.progress.find((each) => each.step.name === "lipsync")!;
  expect(lipsync.runnable).toEqual([]);
  expect(waitingOnUser(buildBoard(STEPS, STATUS, SCRIPT, []), labels, PROJECT)).toEqual([]);

  // A must-match prop's image, which has to be uploaded.
  const upload = "Upload a reference image of Fizz: it must match the real object exactly, so it isn't generated";
  const fizz = status("reference_image", { scene: null, asset_kind: "prop", asset_id: "fizz" }, {
    state: "pending", selected: null, takes: 0, ready: false, needs: upload,
  });
  expect(waitingOnUser(buildBoard(STEPS, [...STATUS, fizz], SCRIPT, []), labels, PROJECT)).toEqual([
    { output: "Reference images · Fizz", needs: upload },
  ]);
});

it("leaves out of a run what it doesn't make: reference images, and what waits for them or for the user", () => {
  const mara = { step: "reference_image", target: reference("mara").target };
  const lipsync = { step: "lipsync", target: { ...NO_TARGET, shot: "shot_02" } };
  const pending = { state: "pending", selected: null, takes: 0 } as const;
  const statuses = [
    status("script"),
    reference("mara", pending),
    // Out of date, but what's made from it was made from its take in use, so nothing waits for it.
    reference("tom", { state: "stale" }),
    status("voice", { shot: "shot_01" }, pending),
    status("video", { shot: "shot_01" }, { ...pending, ready: false, waits_for: [mara] }),
    status("lipsync", { shot: "shot_02" }, { ...pending, ready: false, needs: "Mark the speaker's face on the keyframe" }),
    status("assembly", {}, { ...pending, ready: false, waits_for: [mara, lipsync] }),
  ];
  const board = buildBoard(STEPS, statuses, SCRIPT, []);

  expect(runSummary(board).map(({ step, count }) => [step.name, count])).toEqual([["voice", 1]]);
  expect(waitingImages(board).map((cell) => cell.key)).toEqual(["reference_image/character/mara"]);
  expect(imagesToMake(waitingImages(board)).map((cell) => cell.key)).toEqual(["reference_image/character/mara"]);
  const [second, first] = board.shots;
  expect(shotWaitsFor(board, first).map((cell) => cell.key)).toEqual(["reference_image/character/mara"]);
  expect(shotWaitsFor(board, second)).toEqual([]);

  // Queued or being made, it isn't queued again; the shots wait for it all the same.
  const queued = job({ kind: "generate_asset", scene: null, step: "reference_image", asset_kind: "character", asset_id: "mara" });
  const meanwhile = buildBoard(STEPS, statuses, SCRIPT, [queued]);
  expect(waitingImages(meanwhile).map((cell) => cell.state)).toEqual(["queued"]);
  expect(imagesToMake(waitingImages(meanwhile))).toEqual([]);
  // One whose job was asked to stop before it started on it is to be made again.
  const stopped = buildBoard(STEPS, statuses, SCRIPT, [{ ...queued, status: "running", cancel_requested: true }]);
  expect(imagesToMake(waitingImages(stopped)).map((cell) => cell.key)).toEqual(["reference_image/character/mara"]);
});

it("has a shot to film until each of the script's has a video in use, up to date or not", () => {
  const made = (first: Partial<SlotStatus>, second: Partial<SlotStatus>) =>
    buildBoard(STEPS, [status("video", { shot: "shot_01" }, first), status("video", { shot: "shot_02" }, second)], SCRIPT, []);
  const pending = { state: "pending", selected: null, takes: 0 } as const;
  expect(unfilmed(made(pending, pending), "video")).toBe(true);
  expect(unfilmed(made({}, pending), "video")).toBe(true);
  expect(unfilmed(made({}, { state: "stale" }), "video")).toBe(false);
  // Not by one left over from a shot the script no longer has, nor before there's a script.
  const left = status("video", { shot: "shot_09" }, pending);
  const videos = [status("video", { shot: "shot_01" }), status("video", { shot: "shot_02" }), left];
  expect(unfilmed(buildBoard(STEPS, videos, SCRIPT, []), "video")).toBe(false);
  expect(unfilmed(buildBoard(STEPS, [status("script", {}, pending)], null, []), "video")).toBe(false);
});

it("leaves out of a run what a step refuses to make and what waits for it, and says why once for each reason", () => {
  const pending = { state: "pending", selected: null, takes: 0 } as const;
  const late = "Effect 2 starts at 5s but Shot 2's clip is 4s; move it or lengthen the shot";
  const long = "Shot 1's line is 9s but fake/video makes at most 8s; shorten it";
  const effect = status("sound_effect", { shot: "shot_01", effect: "sfx_02" }, { ...pending, refusal: late, message: late });
  const subtitles = status("subtitles", {}, { ...pending, refusal: late, message: late });
  const waits_for = [effect, subtitles].map(({ step, target }) => ({ step, target }));
  const statuses = [
    status("script"),
    status("video", { shot: "shot_01" }, pending),
    status("video", { shot: "shot_02" }, { ...pending, refusal: long, message: long }),
    status("sound_effect", { shot: "shot_01", effect: "sfx_01" }, pending),
    effect,
    subtitles,
    status("assembly", {}, { ...pending, ready: false, waits_for }),
  ];
  const board = buildBoard(STEPS, statuses, SCRIPT, []);
  const labels = sceneLabels(
    [{ number: 1, shots: [{ id: "shot_02", effects: [] }, { id: "shot_01", effects: ["sfx_01", "sfx_02"] }] }], 1,
  );

  expect(runSummary(board).map(({ step, count }) => [step.name, count])).toEqual([["video", 1], ["sound_effect", 1]]);
  expect(refusedOutputs(board, labels)).toEqual([
    { outputs: "Video · Shot 1", reason: long },
    { outputs: "Sound effects · Shot 2, Effect 2 and Subtitles", reason: late },
  ]);
  // A run without the videos isn't held up by one that can't be made, nor by the subtitles.
  expect(refusedOutputs(board, labels, LATER)).toEqual([{ outputs: "Sound effects · Shot 2, Effect 2", reason: late }]);
  expect(refusedOutputs(buildBoard(STEPS, STATUS, SCRIPT, []), labels)).toEqual([]);
});

it("says apart what a step can make now and what it refuses to, with why", () => {
  const pending = { state: "pending", selected: null, takes: 0 } as const;
  const late = "Effect 1 starts at 5s but Shot 2's clip is 4s; move it or lengthen the shot";
  const effects = (refusals: (string | null)[], jobs: Job[] = []) =>
    buildBoard(
      STEPS,
      refusals.map((refusal, i) => status("sound_effect", { shot: "shot_01", effect: `sfx_0${i + 1}` }, { ...pending, refusal, message: refusal })),
      SCRIPT,
      jobs,
    ).progress[0];
  const keys = (cells: Cell[]) => cells.map(({ key }) => key);

  const some = effects([late, null, null]);
  expect(keys(some.runnable)).toEqual(["sound_effect/shot_01/sfx_02", "sound_effect/shot_01/sfx_03"]);
  expect(keys(some.refused)).toEqual(["sound_effect/shot_01/sfx_01"]);
  expect(stepRunTitle(some, "scene")).toBe(
    `Make the 2 sound effects that can be made now; 1 can't be made as the scene is now: ${late}`,
  );
  // With what they cost, if anything, right after them.
  expect(stepRunTitle(some, "scene", "about $0.04")).toBe(
    `Make the 2 sound effects that can be made now, about $0.04; 1 can't be made as the scene is now: ${late}`,
  );

  const only = effects([late, "It's too long"]);
  expect([keys(only.runnable), only.refused.length]).toEqual([[], 2]);
  expect(stepRunTitle(only, "spot")).toBe(`Sound effects can't be made as the spot is now: ${late} (and 1 more)`);

  expect(stepRunTitle(effects([null]), "scene")).toBe("Make the one sound effects that can be made now");
  // While a job has the step, there's nothing else to make, and what the job leaves out still says why.
  const queued = effects([late, null], [job({ kind: "run", step: "sound_effect" })]);
  expect([keys(queued.runnable), keys(queued.refused)]).toEqual([[], ["sound_effect/shot_01/sfx_01"]]);
  // The other is on its way, so it isn't said of both.
  expect(stepRunTitle(queued, "scene")).toBe(`Sound effects: 1 can't be made as the scene is now: ${late}`);
});

it("keeps a step's run to the outputs it names, and leaves the others to be made", () => {
  const pending = { state: "pending", selected: null, takes: 0 } as const;
  const ids = ["shot_01", "shot_02", "shot_03"];
  const voices = (jobs: Job[], ...fields: Partial<SlotStatus>[]) =>
    buildBoard(STEPS, ids.map((id, i) => status("voice", { shot: id }, { ...pending, ...fields[i] })), SCRIPT, jobs).progress[0];
  const naming = (...shots: string[]) =>
    job({ kind: "run", step: "voice", only: { model: "fake/a", outputs: shots.map((shot) => ({ shot, effect: null })) } });
  const statesOf = ({ cells }: StepProgress) => cells.map(({ state }) => state);
  const runnable = (progress: StepProgress) => progress.runnable.map(({ key }) => key);

  const named = voices([naming("shot_01", "shot_03")]);
  expect(statesOf(named)).toEqual(["queued", "pending", "queued"]);
  expect(runnable(named)).toEqual(["voice/shot_02"]);
  // One that needs no work by now is left as it is, and one that waits for the person isn't on its way.
  const settled = voices([naming(...ids)], { state: "done", takes: 1, selected: 1 }, { ready: false, needs: "Pick a voice" });
  expect(statesOf(settled)).toEqual(["done", "waiting", "queued"]);
  // A run that names none is for them all, as before.
  expect(statesOf(voices([job({ kind: "run", step: "voice" })]))).toEqual(["queued", "queued", "queued"]);
  // A scene's own output is named by its step alone.
  const music = job({ kind: "run", step: "music", only: { model: null, outputs: [{ shot: null, effect: null }] } });
  expect(statesOf(buildBoard(STEPS, [status("music", {}, pending)], SCRIPT, [music]).progress[0])).toEqual(["queued"]);
});

it("finds which of the reference images asked for are still to be made", () => {
  const pending = { state: "pending", selected: null, takes: 0 } as const;
  const [mara, tom, ann] = ["mara", "tom", "ann"].map((id) => reference(id, pending));
  const asked = [mara, tom].map(({ step, target }) => ({ step, target }));
  const still = (statuses: SlotStatus[], jobs: Job[] = []) => stillToMake(asked, statuses, jobs).map(({ target }) => target.asset_id);

  // Only of those asked for, whatever else needs making.
  expect(still([mara, tom, ann])).toEqual(["mara", "tom"]);
  expect(still([reference("mara"), tom, ann])).toEqual(["tom"]);
  const making = job({ kind: "generate_asset", scene: null, step: "reference_image", asset_kind: "character", asset_id: "tom" });
  expect(still([mara, tom], [making])).toEqual(["mara"]);
  expect(still([mara, reference("tom", { ...pending, refusal: "Too wide" })])).toEqual(["mara"]);
  // One deleted since has no status.
  expect(still([tom])).toEqual(["tom"]);
});

it("leaves out of the reference images to make those their step refuses", () => {
  const pending = { state: "pending", selected: null, takes: 0 } as const;
  const ratio = "fake/image can't make 21:9; choose another ratio or model";
  const refused = { ...pending, refusal: ratio, message: ratio };
  const mara = reference("mara", pending);
  const tom = reference("tom", refused);
  const town = { scene: null, asset_kind: "location", asset_id: "town" } as const;
  const set = status("set", town, refused);
  const waits_for = [mara, tom, set].map(({ step, target }) => ({ step, target }));
  const statuses = [status("script"), mara, tom, set, status("keyframe", { shot: "shot_01" }, { ...pending, ready: false, waits_for })];
  const images = (jobs: Job[]) => waitingImages(buildBoard(STAGED, statuses, SCRIPT, jobs));
  const keys = (cells: Cell[]) => cells.map(({ key }) => key);

  expect(keys(imagesToMake(images([])))).toEqual(["reference_image/character/mara"]);
  expect(keys(imagesRefused(images([])))).toEqual(["reference_image/character/tom", "set/location/town"]);
  expect(whyRefused(imagesRefused(images([])), "spot")).toBe(`can't be made as the spot is now: ${ratio} (and 1 more)`);
  // The shots wait for them all the same.
  expect(imagesToAskFor(images([])).length).toBe(3);

  // One with a job of its own is that job's, refused or not.
  const own = job({ kind: "generate_asset", scene: null, step: "reference_image", asset_kind: "character", asset_id: "tom" });
  expect(keys(imagesToMake(images([own])))).toEqual(["reference_image/character/mara"]);
  expect(keys(imagesRefused(images([own])))).toEqual(["set/location/town"]);
  expect(whyRefused(imagesRefused(images([own])), "spot")).toBe(`can't be made as the spot is now: ${ratio}`);
});

it("says what the button of the reference images makes, and what it can't", () => {
  const toMake = [{ step: "reference_image", target: { ...NO_TARGET, scene: null, asset_kind: "character" as const, asset_id: "mara" } }];
  const refused = { count: 2, why: "can't be made as the scene is now: it's too wide (and 1 more)" };
  const title = (images: Parameters<typeof toMakeTitle>[0]) => toMakeTitle(images, "The sets", "Makes the set.");

  expect(title({ toMake, making: false, refused: null })).toBe("Makes the set.");
  expect(title({ toMake, making: true, refused })).toBe(`Makes the set. 2 ${refused.why}`);
  expect(title({ toMake: [], making: false, refused })).toBe(`The sets ${refused.why}`);
  expect(title({ toMake: [], making: true, refused })).toBe(`The sets it waits for are being made; 2 ${refused.why}`);
  expect(title({ toMake: [], making: true, refused: null })).toBe("The sets it waits for are being made");
});

it("lists apart what a run may go on to make: what it puts out of date, and what waits for images being made", () => {
  const at = (step: string, target: Partial<Target>) => ({ step, target: { ...NO_TARGET, ...target } });
  const image = { scene: null, asset_kind: "character", asset_id: "mara" } as const;
  const statuses = [
    status("script"),
    status("reference_image", image, { state: "pending", selected: null, takes: 0 }),
    status("keyframe", { shot: "shot_01" }, { state: "stale" }),
    status("video", { shot: "shot_01" }, { remade_after: [at("keyframe", { shot: "shot_01" })] }),
    // It's behind one the run doesn't make while the image isn't being made.
    status("keyframe", { shot: "shot_02" }, { state: "stale", ready: false, waits_for: [at("reference_image", image)] }),
    status("video", { shot: "shot_02" }, { remade_after: [at("keyframe", { shot: "shot_02" })] }),
    status("music"),
    // Removed in the editor from the video take in use, or by the script.
    status("sound_effect", { shot: "shot_01", effect: "sfx_01" }, { state: "skipped", remade_after: [at("keyframe", { shot: "shot_01" })] }),
    status("sound_effect", { shot: "shot_01", effect: "sfx_02" }, { state: "skipped" }),
  ];
  const may = (jobs: ReturnType<typeof job>[]) => runMayMake(buildBoard(STEPS, statuses, SCRIPT, jobs)).map(({ keys }) => keys);

  expect(may([])).toEqual([["video/shot_01"], ["sound_effect/shot_01/sfx_01"]]);

  const making = job({ kind: "generate_asset", scene: null, step: "reference_image", asset_kind: "character", asset_id: "mara" });
  expect(may([making]).map((keys) => [...keys].sort())).toEqual([
    ["keyframe/shot_02"], ["video/shot_01", "video/shot_02"], ["sound_effect/shot_01/sfx_01"],
  ]);
  const images = (jobs: ReturnType<typeof job>[]) => imagesToAskFor(waitingImages(buildBoard(STEPS, statuses, SCRIPT, jobs)));
  expect([images([]).length, images([making]).length]).toEqual([1, 0]);
});

it("counts what running the scene would make, by step", () => {
  const summary = runSummary(buildBoard(STEPS, STATUS, SCRIPT, []));
  expect(summary.map(({ step, count }) => [step.name, count])).toEqual([
    ["voice", 1],
    ["video", 2],
    ["sound_effect", 1],
    ["music", 1],
  ]);
});

it("counts apart what a run without the videos makes, and what it may go on to", () => {
  const counted = (counts: StepCount[]) => counts.map(({ step, count }) => [step.name, count]);
  const board = buildBoard(STEPS, STATUS, SCRIPT, []);
  expect(counted(runSummary(board, LATER))).toEqual([["voice", 1], ["sound_effect", 1], ["music", 1]]);

  const behind = (step: string, id: string) => ({ remade_after: [{ step, target: { ...NO_TARGET, shot: id } }] });
  const keyframes = buildBoard(STEPS, [
    status("script"),
    status("keyframe", { shot: "shot_01" }, { state: "stale" }),
    // Drawn with the first's, so it may be made again, and so may both videos.
    status("keyframe", { shot: "shot_02" }, behind("keyframe", "shot_01")),
    status("video", { shot: "shot_01" }, { state: "pending", selected: null, takes: 0 }),
    status("video", { shot: "shot_02" }, behind("keyframe", "shot_02")),
    // An effect the editor took out of a clip comes back with its next one, which this run doesn't make.
    status("sound_effect", { shot: "shot_01", effect: "sfx_01" }, { state: "skipped", ...behind("video", "shot_01") }),
  ], SCRIPT, []);
  expect([counted(runSummary(keyframes)), counted(runMayMake(keyframes))]).toEqual([
    [["keyframe", 1], ["video", 1]], [["keyframe", 1], ["sound_effect", 1]],
  ]);
  expect([counted(runSummary(keyframes, LATER)), counted(runMayMake(keyframes, LATER))]).toEqual([
    [["keyframe", 1]], [["keyframe", 1]],
  ]);
});

it("makes a scene's videos only once they've been asked about, or are all that's left", () => {
  const MARA: Partial<Target> = { scene: null, asset_kind: "character", asset_id: "mara" };
  const unmade = { state: "pending", selected: null, takes: 0 } as const;
  const waiting = { ...unmade, ready: false, waits_for: [{ step: "reference_image", target: { ...NO_TARGET, ...MARA } }] };
  const [first, second] = [{ shot: "shot_01" }, { shot: "shot_02" }];
  const of = (rows: SlotStatus[], jobs: ReturnType<typeof job>[] = [], script: Script | null = SCRIPT) =>
    videosOfRun(buildBoard(STEPS, rows, script, jobs), "video");
  const image = reference("mara", unmade);
  const none = [status("script"), image, status("video", first, waiting), status("video", second, waiting)];
  const music = status("music", {}, unmade);

  // A script to write, whose shots go on to their videos.
  expect(of([status("script", {}, unmade), music], [], null)).toEqual({ videos: "asked", first: true });
  // The shots' images aren't made: it lists none, so it makes none. Once they're being made, it may go on to them.
  expect(of([...none, music]).videos).toBe("left");
  const making = job({ kind: "generate_asset", scene: null, step: "reference_image", asset_kind: "character", asset_id: "mara" });
  expect(of([...none, music], [making]).videos).toBe("asked");
  // One shot's image is missing, and the other's video is all there is to make: it's listed, so it's made.
  const one = [status("script"), image, status("video", first, unmade), status("video", second, waiting)];
  expect(of(one)).toEqual({ videos: "made", first: true });
  expect(of([...one, music]).videos).toBe("asked");
  // A lip sync it lists isn't left out for want of the other shot's video.
  const synced = [status("script"), image, status("video", first), status("lipsync", first, { state: "stale" }), status("video", second, waiting)];
  expect(of([...synced, music])).toEqual({ videos: "made", first: false });
  // Every shot has its video.
  const filmed = [status("script"), status("video", first), status("video", second), music];
  expect(of(filmed)).toEqual({ videos: "made", first: false });
});

it("holds up every edit only while the script is written, and deleting a scene while it's being made", () => {
  const video = job({ status: "running", current: [{ step: "video", scene: 1, shot: "shot_01" }] });
  const script = job({ id: 2, scene: 2, status: "running", current: [{ step: "script", scene: 2 }], exclusive: true });

  expect(editsWait([video])).toBe(false);
  expect(editsWait([video, script])).toBe(true);
  // A queued job makes nothing yet.
  expect(editsWait([{ ...script, status: "queued", current: [] }])).toBe(false);
  expect([1, 2, 3].map((scene) => makingInScene([video, script], scene))).toEqual([true, true, false]);
  expect(makingInScene([{ ...video, status: "succeeded", current: [] }], 1)).toBe(false);
});

it("holds up saving a staging while it, or a script, is being made", () => {
  const staging = job({ status: "running", current: [{ step: "staging", ...AT_TOWN }] });
  expect([1, 2].map((scene) => stagingWaits([staging], scene, "town"))).toEqual([true, false]);
  // Another place's is another staging.
  expect(stagingWaits([staging], 1, "inn")).toBe(false);
  expect(stagingWaits([job({ status: "running", current: [{ step: "plate", scene: 1, shot: "shot_01" }] })], 1, "town")).toBe(false);
  expect(stagingWaits([job({ scene: 2, status: "running", current: [{ step: "script", scene: 2 }], exclusive: true })], 1, "town")).toBe(true);
});

it("holds up saving a place's set while it, or an image of the place, or a script, is being made", () => {
  const making = (step: string, asset_kind: "location" | "character", asset_id: string) =>
    job({ status: "running", current: [{ step, asset_kind, asset_id }] });
  const waits = (each: Job) => setWaits([each], "lighthouse");
  expect(waits(making("set", "location", "lighthouse"))).toBe(true);
  expect(waits(making("reference_image", "location", "lighthouse"))).toBe(true);
  expect(waits(making("set", "location", "cellar"))).toBe(false);
  expect(waits(making("reference_image", "character", "lighthouse"))).toBe(false);
  expect(waits(job({ status: "running", current: [{ step: "script", scene: 2 }], exclusive: true }))).toBe(true);
  // One that only waits makes its set after the save.
  expect(waits({ ...making("set", "location", "lighthouse"), status: "queued", current: [] })).toBe(false);
});

it("holds up deleting the project while anything of it is being made", () => {
  const image = job({ status: "running", current: [{ step: "reference_image", asset_kind: "character", asset_id: "mara" }] });
  expect(makingAny([job({ status: "queued" }), image])).toBe(true);
  // One that only waits is stopped with the project.
  expect(makingAny([job({ status: "queued" }), { ...image, current: [] }])).toBe(false);
  expect(makingAny([])).toBe(false);
});

it("takes a scene's script for being written only while one of its own jobs writes it", () => {
  const script = job({ kind: "redo", step: "script", status: "running", current: [{ step: "script", scene: 1 }], exclusive: true });
  const voice = job({ id: 2, kind: "run", step: "voice", status: "running", current: [{ step: "voice", scene: 1, shot: "shot_01" }] });
  const writing = (jobs: Job[], scene: number) => writingScript(jobs, scene)?.id ?? null;

  expect([1, 2].map((scene) => writing([voice, script], scene))).toEqual([1, null]);
  // Another output of the scene being made is no script, and a queued job writes nothing yet.
  expect(writing([voice], 1)).toBeNull();
  expect(writing([{ ...script, status: "queued", current: [], exclusive: false }], 1)).toBeNull();
  // A change of a take of the script rewrites it too.
  expect(writingScript([voice, { ...script, id: 3, kind: "change_take", take: 1 }], 1)).toMatchObject({ id: 3, kind: "change_take" });
});

// Why writing scene 1's script failed, as the script editor says it. A job writes the script again, a run put off for
// its model's limit waits for its next try with nothing current, and a change rewrites a take of it.
const SCRIPT_TARGET = { step: "script", scene: 1 };
const WRITING: Partial<Job> = { step: "script", status: "running", current: [SCRIPT_TARGET], exclusive: true };
const REDO = job({ id: 7, kind: "redo", ...WRITING });
const PUT_OFF: Job = { ...REDO, current: [], exclusive: false };
const QUEUED: Job = { ...PUT_OFF, status: "queued" };
const CHANGE = job({ id: 8, kind: "change_take", take: 1, change: "Set it at night", ...WRITING });
const BUSY = "The text model is overloaded";
const SPENT = "The text model's limit for the day is used up";

/**
 * What the editor shows, and whether as news, at each look at the page: the reason the script's output has, and the
 * project's unfinished jobs.
 */
function looks(...pages: [failure: string | null, jobs: Job[]][]): [shown: string | null, news: boolean][] {
  let known: ScriptFailure | null = null;
  return pages.map(([failure, jobs]) => {
    known = scriptFailure(known, failure, jobs, 1);
    return [known.shown, known.news];
  });
}

it("shows why the script failed as part of the page it opened with, and stays as it is while nothing changes", () => {
  expect(looks([BUSY, []], [BUSY, []])).toEqual([[BUSY, false], [BUSY, false]]);
  // Another scene's script being written, or a job of this scene's that hasn't started, hides nothing.
  const elsewhere = { ...REDO, scene: 2, current: [{ step: "script", scene: 2 }] };
  expect(looks([BUSY, [elsewhere, QUEUED]])).toEqual([[BUSY, false]]);

  // The same page looked at again is known already, so the editor, which keeps what it knows as it renders, settles.
  const befores = [null, scriptFailure(null, BUSY, [REDO], 1), scriptFailure(null, BUSY, [CHANGE], 1)];
  const pages: [string | null, Job[]][] = [[BUSY, []], [SPENT, []], [null, []], [BUSY, [REDO]], [BUSY, [PUT_OFF]]];
  for (const before of befores) {
    for (const [failure, jobs] of pages) {
      const known = scriptFailure(before, failure, jobs, 1);
      expect(scriptFailure(known, failure, jobs, 1)).toEqual(known);
    }
  }
});

it("hides why the script failed until the job writing it again has ended, between its tries too", () => {
  // Failing the same way is a second failure: news, in the same words, and it stays so at the next look.
  expect(looks([BUSY, []], [BUSY, [REDO]], [BUSY, [PUT_OFF]], [BUSY, [REDO]], [BUSY, []], [BUSY, []])).toEqual([
    [BUSY, false], [null, false], [null, false], [null, false], [BUSY, true], [BUSY, true],
  ]);
  // In other words, and with none left once it's written.
  expect(looks([BUSY, []], [BUSY, [REDO]], [SPENT, []]).at(-1)).toEqual([SPENT, true]);
  expect(looks([BUSY, []], [BUSY, [REDO]], [null, []]).at(-1)).toEqual([null, false]);
  // Opened while it's being written, the editor has said nothing yet.
  expect(looks([BUSY, [REDO]], [BUSY, []])).toEqual([[null, false], [BUSY, true]]);
});

it("brings back why the script failed without news after a change of the script that failed", () => {
  // A failed change leaves the output's reason as it was: the failure is the job's, not the script's.
  expect(looks([BUSY, []], [BUSY, [CHANGE]], [BUSY, []])).toEqual([[BUSY, false], [null, false], [BUSY, false]]);
  expect(looks([BUSY, [CHANGE]], [BUSY, []]).at(-1)).toEqual([BUSY, false]);
  // One that was news isn't told a second time.
  expect(looks([null, []], [BUSY, []], [BUSY, [CHANGE]], [BUSY, []])).toEqual([
    [null, false], [BUSY, true], [null, false], [BUSY, false],
  ]);
  // Other words are another failure, whoever wrote them meanwhile.
  expect(looks([BUSY, []], [BUSY, [CHANGE]], [SPENT, []]).at(-1)).toEqual([SPENT, true]);
});

it("tells of a script that failed while the editor was open, though it never saw the job writing it", () => {
  expect(looks([null, [QUEUED]], [BUSY, []])).toEqual([[null, false], [BUSY, true]]);
  expect(looks([null, [QUEUED]], [null, [REDO]], [BUSY, []]).at(-1)).toEqual([BUSY, true]);
  // Saved by hand it's gone, and one that fails after is news again.
  expect(looks([BUSY, []], [null, []], [BUSY, []])).toEqual([[BUSY, false], [null, false], [BUSY, true]]);
});

it("hides why the script failed until every job seen writing it has ended, and tells of a run among them", () => {
  // A change starts between the tries of a run that's put off, and fails: the run hasn't ended.
  expect(looks([BUSY, []], [BUSY, [REDO]], [BUSY, [PUT_OFF, CHANGE]], [BUSY, [PUT_OFF]], [BUSY, []])).toEqual([
    [BUSY, false], [null, false], [null, false], [null, false], [BUSY, true],
  ]);
  // The run ends as a change starts: when the change has failed too, the run's failure is still to tell.
  expect(looks([BUSY, []], [BUSY, [REDO]], [BUSY, [CHANGE]], [BUSY, []]).at(-1)).toEqual([BUSY, true]);
});

it("shows what a job is making, and what it will make", () => {
  const video = STATUS[4];
  const done = STATUS[2];
  const running = job({ status: "running", current: [{ step: "video", scene: 1, shot: "shot_01" }] });

  expect(cellState(video, [running])).toBe("making");
  // Several jobs run at once, each making several outputs.
  const voice = job({ id: 2, kind: "redo", step: "voice", status: "running" });
  const both = {
    ...voice,
    current: [
      { step: "voice", scene: 1, shot: "shot_02" },
      { step: "voice", scene: 1, shot: "shot_01" },
    ],
  };
  expect(cellState(done, [running, both])).toBe("making");
  // A scene run will make what needs work, not what's done.
  expect(cellState(STATUS[5], [running])).toBe("queued");
  expect(cellState(done, [running])).toBe("done");
  // A redo makes new takes of done ones; once it has, it's done with them.
  const redo = job({ kind: "redo", step: "voice", shot: "shot_01" });
  expect(cellState(done, [redo])).toBe("queued");
  expect(cellState(done, [{ ...redo, progress: [{ step: "voice", scene: 1, shot: "shot_01" }] }])).toBe("done");
  // A run of one shot leaves the others, and another scene's job leaves this one's.
  expect(cellState(video, [job({ kind: "run", step: "video", shot: "shot_02" })])).toBe("pending");
  expect(cellState(video, [job({ scene: 2 })])).toBe("pending");
  // Without a job, what can't be made yet waits.
  expect(cellState(STATUS[5], [])).toBe("waiting");
  // What isn't needed stays so, even under a redo of its step.
  expect(cellState(STATUS[6], [job({ kind: "redo", step: "lipsync" })])).toBe("skipped");
  const image = job({ kind: "generate_asset", scene: null, step: "reference_image", asset_kind: "character", asset_id: "mara" });
  expect(cellState(reference("mara"), [image])).toBe("queued");
  expect(cellState(reference("tom"), [image])).toBe("done");
  // A change of a take makes a new take of its one output, though it's done.
  const change = job({ kind: "change_take", step: "voice", shot: "shot_01", take: 1, change: "Softer" });
  expect(cellState(done, [change])).toBe("queued");
  expect(cellState(done, [{ ...change, shot: "shot_02" }])).toBe("done");
  expect(cellState(done, [{ ...change, progress: [{ step: "voice", scene: 1, shot: "shot_01" }] }])).toBe("done");
  const changeImage = { ...image, kind: "change_take" as const, take: 2, change: "A hat" };
  expect(cellState(reference("mara"), [changeImage])).toBe("queued");
  expect(cellState(reference("mara", { target: { ...NO_TARGET, scene: null, asset_kind: "character", asset_id: "mara", image: "side" } }), [changeImage])).toBe("done");
});

it("shows what a job asked to stop hasn't started as it stands, and what it's making as making", () => {
  const stopped = { status: "running", cancel_requested: true } as const;
  const [done, stale, video, waiting] = [STATUS[2], STATUS[3], STATUS[4], STATUS[5]];
  const run = job({ ...stopped, current: [{ step: "voice", scene: 1, shot: "shot_02" }] });

  // It finishes what it's making, and starts nothing more.
  expect(cellState(stale, [run])).toBe("making");
  expect(cellState(video, [run])).toBe("pending");
  expect(cellState(STATUS[8], [run])).toBe("failed");
  expect(cellState(waiting, [run])).toBe("waiting");
  // A step's run or redo, and a job of one output.
  expect(cellState(done, [job({ ...stopped, kind: "redo", step: "voice" })])).toBe("done");
  expect(cellState(video, [job({ ...stopped, kind: "run", step: "video" })])).toBe("pending");
  const image = job({ ...stopped, kind: "generate_asset", scene: null, step: "reference_image", asset_kind: "character", asset_id: "mara" });
  expect(cellState(reference("mara", { state: "stale" }), [image])).toBe("stale");
  const change = job({ ...stopped, kind: "change_take", step: "voice", shot: "shot_01", take: 1, change: "Softer" });
  expect(cellState(done, [change])).toBe("done");
  // A job queued since has it all the same.
  expect(cellState(video, [run, job({ id: 2, kind: "run", step: "video", shot: "shot_01" })])).toBe("queued");

  // So a run of its step can be queued for it again.
  const progress = Object.fromEntries(buildBoard(STEPS, STATUS, SCRIPT, [run]).progress.map((each) => [each.step.name, each]));
  expect([progress.voice.state, progress.voice.runnable]).toEqual(["making", []]);
  expect(progress.video.state).toBe("pending");
  expect(progress.video.runnable.map((cell) => cell.key)).toEqual(["video/shot_01"]);
  expect(progress.sound_effect.runnable.map((cell) => cell.key)).toEqual(["sound_effect/shot_01/sfx_02"]);
});

it("shows what a run leaves out as it stands, and as queued what it goes on to", () => {
  const pending = { state: "pending", selected: null, takes: 0 } as const;
  const waiting = { ...pending, ready: false };
  const refusal = "Effect 1 starts at 5s but Shot 1's clip is 4s; move it or lengthen the shot";
  const outputOf = ({ step, target }: SlotStatus) => ({ step, target });
  const effect = status("sound_effect", { shot: "shot_01", effect: "sfx_01" }, { ...pending, refusal, message: refusal });
  const mara = reference("mara", pending);
  const lipsync = status("lipsync", { shot: "shot_01" }, { ...waiting, needs: "Mark the speaker's face on the keyframe" });
  const keyframe = status("keyframe", { shot: "shot_01" }, { ...waiting, waits_for: [outputOf(mara)] });
  const scene = status("assembly", {}, { ...waiting, waits_for: [outputOf(effect)] });
  const run = job({ id: 5, status: "running" });

  expect(cellState(effect, [run])).toBe("pending");
  expect(cellState({ ...effect, state: "stale" }, [run])).toBe("stale");
  expect(cellState(lipsync, [run])).toBe("waiting");
  expect(cellState(keyframe, [run])).toBe("waiting");
  expect(cellState(scene, [run])).toBe("waiting");
  // What waits for something the run makes first.
  expect(cellState(status("video", { shot: "shot_01" }, waiting), [run])).toBe("queued");

  // The run waits for an image that's on its way, by a job of its own, and then goes on, but not to what's refused.
  const image = job({ id: 2, kind: "generate_asset", scene: null, step: "reference_image", asset_kind: "character", asset_id: "mara" });
  expect(cellState(keyframe, [run, image])).toBe("queued");
  expect(cellState(keyframe, [run, { ...image, kind: "change_take", take: 1, change: "A hat" }])).toBe("queued");
  expect(cellState(keyframe, [run, { ...image, asset_id: "tom" }])).toBe("waiting");
  // Nor is one whose job was asked to stop, unless it's making it.
  const stopped = { ...image, status: "running", cancel_requested: true } as const;
  const making = [outputOf(mara)].map(({ step, target }) => ({ step, ...target }));
  expect(cellState(keyframe, [run, stopped])).toBe("waiting");
  expect(cellState(keyframe, [run, { ...stopped, current: making }])).toBe("queued");
  // It doesn't wait for one queued after it, unless that's being made already.
  const later = { ...image, id: 6 };
  expect(cellState(keyframe, [run, later])).toBe("waiting");
  expect(cellState(keyframe, [run, { ...later, status: "running", current: making }])).toBe("queued");
  expect(cellState({ ...scene, waits_for: [outputOf(mara), outputOf(effect)] }, [run, image])).toBe("waiting");
  // Only images are waited for so: a change of a take the user has something to do for first isn't one on its way.
  const change = job({ id: 3, kind: "change_take", step: "lipsync", shot: "shot_01", take: 1, change: "Slower" });
  expect(cellState({ ...scene, waits_for: [outputOf(lipsync)] }, [run, change])).toBe("waiting");

  // A run or a redo of the whole step, and one of all of a shot's effects.
  for (const each of [
    job({ kind: "run", step: "sound_effect" }),
    job({ kind: "redo", step: "sound_effect" }),
    job({ kind: "run", step: "sound_effect", shot: "shot_01" }),
  ]) {
    expect(cellState(effect, [each])).toBe("pending");
    expect(cellState({ ...effect, refusal: null, message: null }, [each])).toBe("queued");
  }
});

it("shows the videos as they stand while a run without them makes the rest", () => {
  const run = job({ status: "running", without: LATER });
  const [voice, video, waiting] = [STATUS[3], STATUS[4], STATUS[5]];

  expect(cellState(voice, [run])).toBe("queued");
  expect([cellState(video, [run]), cellState(waiting, [run])]).toEqual(["pending", "waiting"]);
  // So one can be queued beside it, and the run goes on from no take of it, whatever holds it back.
  expect(cellState(video, [run, job({ id: 2, kind: "run", step: "video", shot: "shot_01" })])).toBe("queued");
  const lipsync = status("lipsync", { shot: "shot_01" }, { state: "stale", ready: false, needs: "Mark the speaker's face" });
  expect(leftOutOfRun(lipsync, [job({ status: "running" })])).toBe(true);
  expect(leftOutOfRun(lipsync, [run])).toBe(false);
});

it("tells the outputs a run leaves out, whose takes it would go on from once they're changed", () => {
  const stale = { state: "stale", ready: false } as const;
  const image = { step: "reference_image", target: { ...NO_TARGET, scene: null, asset_kind: "character" as const, asset_id: "mara" } };
  const keyframe = status("keyframe", { shot: "shot_01" }, { ...stale, waits_for: [image] });
  const run = job({ status: "running" });

  expect(leftOutOfRun(keyframe, [run])).toBe(true);
  expect(leftOutOfRun(keyframe, [job({ kind: "run", step: "keyframe" })])).toBe(true);
  expect(leftOutOfRun(keyframe, [])).toBe(false);
  // Another scene's run, another step's, and what the run makes or that's done.
  expect(leftOutOfRun(keyframe, [{ ...run, scene: 2 }, job({ kind: "run", step: "voice" })])).toBe(false);
  expect(leftOutOfRun({ ...keyframe, waits_for: [] }, [run])).toBe(false);
  expect(leftOutOfRun(status("keyframe", { shot: "shot_01" }), [run])).toBe(false);

  // A scene run would make again what it made before an edit put it out of date; a step's run makes each output once.
  const progress = [{ step: "keyframe", ...keyframe.target }];
  expect(leftOutOfRun(keyframe, [{ ...run, progress }])).toBe(true);
  expect(leftOutOfRun(keyframe, [job({ kind: "run", step: "keyframe", progress })])).toBe(false);
  expect(leftOutOfRun(keyframe, [{ ...run, cancel_requested: true }])).toBe(false);
});

it("keeps an output queued for a job of its own, refused or not", () => {
  const refusal = "It can't be made as things are";
  const refused = { state: "pending", selected: null, takes: 0, message: refusal, refusal } as const;
  const effect = status("sound_effect", { shot: "shot_01", effect: "sfx_01" }, refused);
  const own = job({ id: 2, kind: "run", step: "sound_effect", shot: "shot_01", effect: "sfx_01" });

  expect(cellState(effect, [own])).toBe("queued");
  expect(cellState(effect, [{ ...own, kind: "redo" }])).toBe("queued");
  // Also beside a run that leaves it out.
  expect(cellState(effect, [job({ status: "running" }), own])).toBe("queued");
  // The scene has one of its own outputs of each step, so a run of the step is that output's.
  expect(cellState(status("subtitles", {}, refused), [job({ kind: "run", step: "subtitles" })])).toBe("queued");
  const image = job({ kind: "generate_asset", scene: null, step: "reference_image", asset_kind: "character", asset_id: "mara" });
  expect(cellState(reference("mara", refused), [image])).toBe("queued");
  // The film's job is its outputs' own, though they wait for the scenes.
  const waits_for = [{ step: "assembly", target: NO_TARGET }];
  const makeFilm = job({ kind: "make_film", scene: null, step: null });
  expect(cellState(film("film", { state: "pending", ready: false, waits_for }), [makeFilm])).toBe("queued");
});

it("calls a state what the API's rules call it, and the board's own states by its own words", () => {
  const states: SlotState[] = ["pending", "done", "skipped", "failed", "stale"];
  expect(states.map((state) => stateLabel(RULES.states, state))).toEqual([
    "Not made yet", "Done", "Not needed", "Failed", "Out of date",
  ]);
  // The words are the API's: other words for a state are followed.
  const reworded = RULES.states.map((each) =>
    each.name === "stale" ? { ...each, label: "Needs making again" } : each,
  );
  expect([stateLabel(reworded, "stale"), stateLabel(reworded, "done")]).toEqual(["Needs making again", "Done"]);

  // What the board works out itself isn't the API's to name.
  const own: CellState[] = ["waiting", "queued", "making"];
  expect(own.map((state) => stateLabel(RULES.states, state))).toEqual(["Waiting", "Queued", "Making…"]);
  expect(own.map((state) => stateLabel([], state))).toEqual(["Waiting", "Queued", "Making…"]);
});

it("says a state the rules don't name by its name", () => {
  expect(stateLabel(RULES.states.filter((each) => each.name !== "stale"), "stale")).toBe("stale");
  // An API older than the client gives no states.
  expect(stateLabel(undefined, "pending")).toBe("pending");
  // A state only a newer API knows is said by the label it gives.
  const newer = [...RULES.states, { name: "held" as SlotState, label: "On hold" }];
  expect(stateLabel(newer, "held" as CellState)).toBe("On hold");
  // Whatever it's named: one named like something every object has is no state of the board's own.
  expect(stateLabel(RULES.states, "constructor" as CellState)).toBe("constructor");
});

it("names each output by a key the URL can carry, and reads it back", () => {
  const keys = STATUS.map(outputKey);
  expect(keys).toContain("sound_effect/shot_01/sfx_02");
  for (const each of STATUS) {
    const parsed = parseOutputKey(outputKey(each), STEPS, each.target.scene);
    expect(parsed && [parsed.step.name, parsed.target]).toEqual([each.step, each.target]);
  }
  const extra = parseOutputKey("reference_image/prop/lamp/open_lid", STEPS, null);
  expect(extra?.target).toEqual({ ...NO_TARGET, scene: null, asset_kind: "prop", asset_id: "lamp", image: "open_lid" });

  for (const wrong of ["nope", "video", "video/shot_01/sfx_01", "music/shot_01", "reference_image/vehicle/van", "voice/"]) {
    expect(parseOutputKey(wrong, STEPS, 1)).toBeNull();
  }
  // A scene's outputs need the scene, which an output of another scene names.
  expect(parseOutputKey("video/shot_01", STEPS, null)).toBeNull();
  expect(parseOutputKey("scenes/4/keyframe/shot_01", STEPS, 1)?.target).toEqual({ ...NO_TARGET, scene: 4, shot: "shot_01" });
  expect(parseOutputKey("scenes/4/keyframe/shot_01", STEPS, null)?.target.scene).toBe(4);
  expect(parseOutputKey("scenes/four/keyframe/shot_01", STEPS, 1)).toBeNull();
});

it("describes jobs and targets in words, numbered by their places", () => {
  expect(describeJob(job({ scene: 4 }), STEPS, NUMBERING)).toBe("Everything in Scene 2");
  expect(describeJob(job({ scene: 4, without: LATER }), STEPS, NUMBERING)).toBe("Everything but the videos in Scene 2");
  expect(describeJob(job({ scene: 2, kind: "redo", step: "keyframe", shot: "shot_05" }), STEPS, NUMBERING)).toBe(
    "New take of keyframe · Scene 1, Shot 2",
  );
  const effect = { step: "sound_effect", scene: 2, shot: "shot_04", effect: "sfx_06" };
  const running = job({ scene: 2, status: "running", current: [effect] });
  expect(describeJob(running, STEPS, NUMBERING)).toBe("Sound effects · Scene 1, Shot 1, Effect 2");
  const more = { step: "sound_effect", scene: 2, shot: "shot_05", effect: "sfx_07" };
  expect(describeJob({ ...running, current: [...running.current, more, more] }, STEPS, NUMBERING)).toBe(
    "Sound effects · Scene 1, Shot 1, Effect 2 and 2 more",
  );
  // Between targets, it says what it runs.
  expect(describeJob(job({ scene: 2, status: "running" }), STEPS, NUMBERING)).toBe("Everything in Scene 1");
  const image = job({ kind: "generate_asset", scene: null, step: "reference_image", asset_id: "mara", asset_image: "side" });
  expect(describeJob(image, STEPS, NUMBERING)).toBe("Reference images · mara, side");
  const change = job({ scene: 2, kind: "change_take", step: "keyframe", shot: "shot_05", take: 3, change: "No water" });
  expect(describeJob(change, STEPS, NUMBERING)).toBe("Change of keyframe take 3 · Scene 1, Shot 2");
  // One that names the outputs it makes again says how many.
  const remake = { model: "fake/b", outputs: [{ shot: "shot_04", take: 1 }, { shot: "shot_05", take: 1 }] };
  const again = job({ scene: 2, kind: "redo", step: "video", remake });
  expect(describeJob(again, STEPS, NUMBERING)).toBe("2 new takes of video · Scene 1");
  expect(describeJob({ ...again, remake: { ...remake, outputs: remake.outputs.slice(1) } }, STEPS, NUMBERING)).toBe(
    "1 new take of video · Scene 1",
  );
  // A run that names one is that one's, and with more, it says how many.
  const only = { model: "fake/b", outputs: [{ shot: "shot_04", effect: "sfx_06" }, { shot: "shot_05", effect: "sfx_07" }] };
  const named = job({ scene: 2, kind: "run", step: "sound_effect", only });
  expect(describeJob(named, STEPS, NUMBERING)).toBe("Sound effects ×2 · Scene 1");
  expect(describeJob({ ...named, only: { ...only, outputs: only.outputs.slice(0, 1) } }, STEPS, NUMBERING)).toBe(
    "Sound effects · Scene 1, Shot 1, Effect 2",
  );
  const music = job({ scene: 2, kind: "run", step: "music", only: { model: null, outputs: [{ shot: null, effect: null }] } });
  expect(describeJob(music, STEPS, NUMBERING)).toBe("Music · Scene 1");
  // A shot of a script written before, whose outputs are left over.
  expect(describeJob(job({ scene: 2, kind: "redo", step: "video", shot: "shot_01" }), STEPS, NUMBERING)).toBe(
    "New take of video · Scene 1, Removed shot",
  );
});

it("queues of a redo that names its outputs only those, each while the take it's to replace is in use", () => {
  const made = (shotId: string, selected = 1) => status("video", { shot: shotId }, { selected, takes: selected });
  const outputs = [{ shot: "shot_01", take: 1 }, { shot: "shot_03", take: 1 }];
  const again = job({ kind: "redo", step: "video", remake: { model: "fake/b", outputs } });
  const shown = ["shot_01", "shot_02", "shot_03"].map((each) => cellState(made(each), [again]));
  expect(shown).toEqual(["queued", "done", "queued"]);
  // Another take in use by now, it's left as it is.
  expect(cellState(made("shot_03", 2), [again])).toBe("done");
  const effect = status("sound_effect", { shot: "shot_01", effect: "sfx_02" });
  const named = (id: string) =>
    job({ ...again, step: "sound_effect", remake: { model: "fake/b", outputs: [{ shot: "shot_01", effect: id, take: 1 }] } });
  expect([cellState(effect, [named("sfx_01")]), cellState(effect, [named("sfx_02")])]).toEqual(["done", "queued"]);
});

it("says of a redo that names its outputs how many it made before it failed", () => {
  const outputs = ["shot_04", "shot_05", "shot_06"].map((each) => ({ shot: each, take: 1 }));
  const made = { step: "video", scene: 2, shot: "shot_04" };
  const failure = { step: "video", scene: 2, shot: "shot_05", reason: "It was refused", more: 0, rest_made: false };
  const again = job({ scene: 2, kind: "redo", step: "video", remake: { model: "fake/b", outputs }, status: "failed" });
  const told = (fields: Partial<Job>) => describeFailure({ ...again, ...fields }, STEPS, NUMBERING);
  expect(told({ failure, progress: [made] })).toBe("failed at Shot 2: It was refused (1 of 3 made)");
  expect(told({ error: "Video is made with fake/a now", progress: [] })).toBe("failed: Video is made with fake/a now (0 of 3 made)");
});

it("sums up outputs by step, with their scenes", () => {
  const at = (step: string, scene: number | null, shot: string | null = null) => ({ step, target: { ...NO_TARGET, scene, shot } });
  expect(describeOutputs([], STEPS, NUMBERING)).toBeNull();
  const one = [at("video", 4, "shot_02"), at("lipsync", 4, "shot_02"), at("assembly", 4)];
  expect(describeOutputs(one, STEPS, NUMBERING)).toBe("Video, Lip sync and Scene, in scene 2");
  // In the steps' order, whatever order they come in.
  const twoScenes = [at("video", 4, "shot_01"), at("keyframe", 4, "shot_01"), at("keyframe", 2, "shot_04"), at("video", 2, "shot_04")];
  expect(describeOutputs(twoScenes, STEPS, NUMBERING)).toBe("Keyframe ×2 and Video ×2, in scenes 1 and 2");
});

it("finds what a take puts out of date, but for what the API says it keeps", () => {
  const marked = "The speaker's face has to be marked again on the new keyframe.";
  const at = (step: string, kept_by: number[], asks: string | null = null) => ({
    step,
    target: { ...NO_TARGET, scene: 4, shot: step === "assembly" ? null : "shot_02" },
    asks,
    kept_by,
  });
  // A take there isn't yet keeps nothing; what's asked again is said once.
  const dependents = [at("video", [1], marked), at("lipsync", [1], marked), at("assembly", [])];
  expect(outOfDateWith(dependents, STEPS, NUMBERING)).toEqual({
    outputs: "Video, Lip sync and Scene, in scene 2",
    costs: true,
    asks: [marked],
  });
  // The take the video and its lip sync were made from keeps them, and what they'd ask. Putting the scene together
  // again calls no model.
  expect(outOfDateWith(dependents, STEPS, NUMBERING, 1)).toEqual({ outputs: "Scene, in scene 2", costs: false, asks: [] });
  expect(outOfDateWith(dependents, STEPS, NUMBERING, 2)).toEqual(outOfDateWith(dependents, STEPS, NUMBERING));
  const allKept = [at("video", [1]), at("assembly", [1, 3])];
  expect(outOfDateWith(allKept, STEPS, NUMBERING, 1)).toBeNull();
  expect(outOfDateWith([], STEPS, NUMBERING)).toBeNull();
});

it("says what a take puts out of date in the same words wherever it's said", () => {
  const outOfDate = { outputs: "Video, Lip sync and Scene, in scene 1", costs: true, asks: [] as string[] };
  expect(outOfDateNotice("The new take is used once it's made, which puts out of date", outOfDate)).toBe(
    "The new take is used once it's made, which puts out of date: Video, Lip sync and Scene, in scene 1. " +
      "Making them again calls their models, at a cost.",
  );
  const marked = "The speaker's face has to be marked again on the new keyframe.";
  expect(outOfDateNotice("The new take is used at once, which puts out of date", { ...outOfDate, asks: [marked] })).toBe(
    "The new take is used at once, which puts out of date: Video, Lip sync and Scene, in scene 1. " +
      `Making them again calls their models, at a cost. ${marked}`,
  );
  // Not a cost there isn't.
  expect(outOfDateNotice("Making another take can put out of date", { outputs: "Scene", costs: false, asks: [] })).toBe(
    "Making another take can put out of date: Scene.",
  );
});

it("says under a take's buttons what using it, and another take, put out of date", () => {
  const all = { outputs: "Video, Lip sync and Scene, in scene 1", costs: true, asks: [] as string[] };
  const costs = "Making them again calls their models, at a cost.";
  // Nothing is made from the output.
  expect(takeNotices(null, null)).toEqual([]);
  // The take in use is looked at, or one that keeps everything.
  expect(takeNotices(null, { how: "Making or uploading", outOfDate: all })).toEqual([
    `Making or uploading another take can put out of date: ${all.outputs}. ${costs}`,
  ]);
  // A take nothing was made from: one sentence for both.
  expect(takeNotices({ take: 2, outOfDate: { ...all } }, { how: "Making", outOfDate: all })).toEqual([
    `Using take 2, or making another, can put out of date: ${all.outputs}. ${costs}`,
  ]);
  // A take that keeps part of it: the take's first.
  const part = { outputs: "Scene, in scene 1", costs: false, asks: [] as string[] };
  expect(takeNotices({ take: 1, outOfDate: part }, { how: "Uploading", outOfDate: all })).toEqual([
    `Using take 1 can put out of date: ${part.outputs}.`,
    `Uploading another take can put out of date: ${all.outputs}. ${costs}`,
  ]);
});

it("says why running jobs wait to start something", () => {
  const reason = "Waits for kling/kling-4.0, which runs 1 at a time";
  const video = { step: "video", scene: 2, shot: "shot_05", reason };
  const waits = job({ status: "running", waiting: [video] });

  expect(describeWaits([waits], STEPS, NUMBERING)).toBe(`Video · Scene 1, Shot 2: ${reason}`);
  const more = { step: "voice", scene: 2, shot: "shot_04", reason: "Waits for this worker, which runs 8 at a time" };
  expect(describeWaits([job({ status: "running" }), { ...waits, waiting: [video, more, more] }], STEPS, NUMBERING)).toBe(
    `Video · Scene 1, Shot 2: ${reason} (and 2 more waiting)`,
  );
  // Nothing waits, or only queued jobs, which wait for a worker.
  expect(describeWaits([job({ status: "running" }), job({})], STEPS, NUMBERING)).toBeNull();
});

it("says how a failed job ended once, with where only as far as the job's words leave it out", () => {
  const why = "The speech model is down";
  // The API's error names the output again, which the bar's own words for the job have said.
  const error = `Voice failed for scene 1: ${why}`;
  const failed = (fields: Partial<Job>, at: JobTarget, more = 0, rest_made = false) =>
    job({ scene: 2, status: "failed", error, ...fields, failure: { ...at, reason: why, more, rest_made } });
  const told = (ended: Job) => describeFailure(ended, STEPS, NUMBERING);

  // A job of one output: its words say which.
  expect(told(failed({ kind: "redo", step: "script" }, { step: "script", scene: 2 }))).toBe(`failed: ${why}`);
  const keyframe = { step: "keyframe", scene: 2, shot: "shot_05" };
  expect(told(failed({ kind: "change_take", ...keyframe, take: 1 }, keyframe))).toBe(`failed: ${why}`);
  const side = { step: "reference_image", asset_kind: "character" as const, asset_id: "mara" };
  const image = failed({ kind: "generate_asset", scene: null, ...side, asset_image: "side" }, { ...side, image: "side" });
  expect(told(image)).toBe(`failed: ${why}`);
  // A step's run, of the scene or of one shot's effects: which of them.
  const voice = { step: "voice", scene: 2, shot: "shot_05" };
  expect(told(failed({ kind: "run", step: "voice" }, voice))).toBe(`failed at Shot 2: ${why}`);
  // One that names the only one it's for says which already.
  const naming = (...shots: string[]) => ({ model: "fake/b", outputs: shots.map((shot) => ({ shot, effect: null })) });
  expect(told(failed({ kind: "run", step: "voice", only: naming("shot_05") }, voice))).toBe(`failed: ${why}`);
  expect(told(failed({ kind: "run", step: "voice", only: naming("shot_04", "shot_05") }, voice))).toBe(`failed at Shot 2: ${why}`);
  const effect = { step: "sound_effect", scene: 2, shot: "shot_04", effect: "sfx_06" };
  const ofShot = { kind: "redo" as const, step: "sound_effect", shot: "shot_04" };
  expect(told(failed(ofShot, effect))).toBe(`failed at Effect 2: ${why}`);
  // A scene's run: the step too.
  expect(told(failed({ kind: "run_all" }, voice))).toBe(`failed at Voice · Shot 2: ${why}`);
  expect(told(failed({ kind: "run_all" }, { step: "script", scene: 2 }))).toBe(`failed at Script: ${why}`);
  // The film's: the step, unless it's the film itself.
  const makeFilm = { kind: "make_film" as const, scene: null };
  expect(told(failed(makeFilm, { step: "film_subtitles" }))).toBe(`failed at Film subtitles: ${why}`);
  expect(told(failed(makeFilm, { step: "film" }))).toBe(`failed: ${why}`);

  // What it left out and failed for at its end, with how many more, and that the rest is made.
  const effects = { kind: "run" as const, step: "sound_effect" };
  const first = { step: "sound_effect", scene: 2, shot: "shot_04", effect: "sfx_05" };
  expect(told(failed(effects, first, 1, true))).toBe(
    `failed at Shot 1, Effect 1: ${why} (and 1 more failed; everything else it could make is made)`,
  );
  expect(told(failed(effects, first, 2))).toBe(`failed at Shot 1, Effect 1: ${why} (and 2 more failed)`);
  expect(told(failed(effects, first, 0, true))).toBe(
    `failed at Shot 1, Effect 1: ${why} (everything else it could make is made)`,
  );

  // Without the parts (something went wrong in Mythra, or the job failed before the API told them), the API's sentence.
  const whole = "Something went wrong in Mythra. It's been logged. (ref ab12cd)";
  expect(told(job({ status: "failed", error: whole }))).toBe(`failed: ${whole}`);
});

it("adds up a scene's states for its progress bar", () => {
  const states: Partial<Record<SlotState, number>> = { done: 5, skipped: 1, stale: 2, failed: 1, pending: 3 };
  expect(progressOf(states)).toEqual({ finished: 6, stale: 2, failed: 1, pending: 3, total: 12 });
  expect(progressOf({})).toEqual({ finished: 0, stale: 0, failed: 0, pending: 0, total: 0 });
});

it("tells an output the user turned off from one the script makes unnecessary", () => {
  expect(turnedOff(status("lipsync", { shot: "shot_02" }, { state: "skipped", settings: { needed: false } }))).toBe(true);
  expect(turnedOff(status("lipsync", { shot: "shot_01" }, { state: "skipped" }))).toBe(false);
  // Off but not yet skipped (a take was still in use), it shows as it stands.
  expect(turnedOff(status("lipsync", { shot: "shot_02" }, { state: "stale", settings: { needed: false } }))).toBe(false);
});

// The whole film: the project's own outputs, made from every scene (film_step.py).

const film = (step: string, fields: Partial<SlotStatus> = {}) => status(step, { scene: null }, fields);

it("shows what the film's job will make, and finds the film's outputs by a key of their own", () => {
  const makeFilm = job({ kind: "make_film", scene: null, step: null });
  expect(cellState(film("film", { state: "stale" }), [makeFilm])).toBe("queued");
  // Only as far as it needs work, and never a scene's output.
  expect(cellState(film("film_subtitles"), [makeFilm])).toBe("done");
  expect(cellState(STATUS[5], [makeFilm])).toBe("waiting");
  const making = job({ kind: "make_film", scene: null, step: null, status: "running", current: [{ step: "film" }] });
  expect(cellState(film("film", { state: "pending" }), [making])).toBe("making");
  // Asked to stop while it makes the subtitles, it leaves the film as it stands.
  const stopped = { ...making, cancel_requested: true, current: [{ step: "film_subtitles" }] };
  expect(cellState(film("film_subtitles", { state: "stale" }), [stopped])).toBe("making");
  expect(cellState(film("film", { state: "stale" }), [stopped])).toBe("stale");

  expect(outputKey(film("film"))).toBe("film");
  expect(parseOutputKey("film", STEPS, null)?.target).toEqual({ ...NO_TARGET, scene: null });
  // Read in a scene's page too, and never as a scene's.
  expect(parseOutputKey("film_subtitles", STEPS, 2)?.target.scene).toBeNull();
  expect(parseOutputKey("scenes/2/film", STEPS, null)).toBeNull();
  expect(parseOutputKey("film/extra", STEPS, null)).toBeNull();
  expect(slotOf("film", film("film").target)).toEqual({ scene: null, step: "film", shot: null, effect: null });
});

it("names the film's jobs, and holds up deleting a scene while the film is being made from it", () => {
  const queued = job({ kind: "make_film", scene: null, step: null });
  expect(describeJob(queued, STEPS, NUMBERING)).toBe("Film");
  const running = { ...queued, status: "running" as const, current: [{ step: "film_subtitles" }] };
  expect(describeJob(running, STEPS, NUMBERING)).toBe("Film subtitles");
  expect(describeWaits([{ ...running, waiting: [{ step: "film", reason: "Waits for job 3" }] }], STEPS, NUMBERING)).toBe(
    "Film: Waits for job 3",
  );
  expect([1, 2].map((scene) => makingInScene([{ ...running, current: [{ step: "film" }] }], scene))).toEqual([true, true]);
  expect(makingInScene([queued], 1)).toBe(false);
  expect(filmStep(STEPS)?.name).toBe("film");
});

it("lists the scenes the film waits for, in story order", () => {
  const assembly = (scene: number) => ({ step: "assembly", target: { ...NO_TARGET, scene } });
  const statuses = [
    film("film_subtitles", { state: "pending", waits_for: [assembly(4), assembly(2)] }),
    film("film", { state: "pending", waits_for: [assembly(4)] }),
  ];
  expect(filmWaitsFor(statuses, [1, 2, 3, 4])).toEqual([2, 4]);
  // Scene 4 was moved before scene 2.
  expect(filmWaitsFor(statuses, [4, 1, 2, 3])).toEqual([4, 2]);
  // Scene 4 was deleted since.
  expect(filmWaitsFor(statuses, [1, 2, 3])).toEqual([2]);
  expect(filmWaitsFor([film("film")], [1, 2])).toEqual([]);
});

it("tells the scenes the film shows as they were, in story order, and which can cost something to bring up to date", () => {
  const scene = (number: number, video_behind: string[] | null, update_can_cost = false) => ({ number, video_behind, update_can_cost });
  // Scene 4 was moved before scene 2; scene 1 is up to date, and scene 3 was never put together.
  const scenes = [
    scene(4, ["voice", "subtitles"], true),
    scene(1, []),
    scene(2, ["subtitles", "assembly"]),
    scene(3, null),
  ];
  expect(filmBehind(scenes, [3])).toEqual([
    { scene: 4, costs: true },
    { scene: 2, costs: false },
  ]);
  // One the film waits for is said already.
  expect(filmBehind(scenes, [2, 3])).toEqual([{ scene: 4, costs: true }]);
});

it("finds the step that makes a location's set, where scenes are staged in 3D", () => {
  expect(setStep(STAGED)?.name).toBe("set");
  expect(setStep(STEPS)).toBeUndefined();
});

it("puts a staging beside the script, and asks for the images a set it waits for is made from", () => {
  const town = status("reference_image", { scene: null, asset_kind: "location", asset_id: "town" }, { state: "pending", selected: null, takes: 0 });
  const set = status("set", { scene: null, asset_kind: "location", asset_id: "town" }, {
    state: "pending", selected: null, takes: 0, ready: false, waits_for: [{ step: "reference_image", target: town.target }],
  });
  const staging = status("staging", AT_TOWN, {
    state: "pending", selected: null, takes: 0, ready: false, waits_for: [{ step: "set", target: set.target }],
  });
  const plate = status("plate", { shot: "shot_01" }, {
    state: "pending", selected: null, takes: 0, ready: false, waits_for: [{ step: "set", target: set.target }],
  });
  const board = buildBoard(STAGED, [status("script"), town, set, staging, plate], SCRIPT, []);

  expect(board.stagings.map(({ key }) => key)).toEqual(["staging/location/town"]);
  expect(board.script?.key).toBe("script");
  expect(board.sceneCells).toEqual([]);
  expect(board.shots.find((row) => row.id === "shot_01")?.cells.plate.map((cell) => cell.key)).toEqual(["plate/shot_01"]);
  // The scene waits for the set, and through it for the location's image, which a staged shot doesn't send; only the
  // image can be made yet.
  expect(waitingImages(board).map((cell) => cell.key)).toEqual(["reference_image/location/town", "set/location/town"]);
  expect(imagesToMake(waitingImages(board)).map((cell) => cell.key)).toEqual(["reference_image/location/town"]);
  expect(parseOutputKey("set/location/town", STAGED, 1)?.target).toEqual({ ...set.target, scene: null });
});

it("tells a scene's staging from the bible's outputs of the same place", () => {
  const town = { scene: null, asset_kind: "location", asset_id: "town" } as const;
  expect([AT_TOWN, town, { scene: 1, shot: "shot_01" }, {}].map(ofBible)).toEqual([false, true, false, false]);
  expect([AT_TOWN, town, { scene: 1, shot: "shot_01" }, {}].map(locationOf)).toEqual(["town", null, null, null]);
  expect(slotOf("staging", { ...NO_TARGET, ...AT_TOWN })).toMatchObject({ scene: 1, step: "staging", location: "town" });
  expect(slotOf("script", NO_TARGET)).toEqual({ scene: 1, step: "script", shot: null, effect: null });

  // What waits for it waits for something the scene run makes, whatever else is of that place.
  const plate = status("plate", { shot: "shot_01" }, {
    state: "pending", selected: null, takes: 0, ready: false, waits_for: [{ step: "staging", target: { ...NO_TARGET, ...AT_TOWN } }],
  });
  expect(held(plate, () => true)).toBe(true);
});

it("has a staging for each of the scene's places, which says whether the scene is staged there", () => {
  const inn = { ...AT_TOWN, asset_id: "inn" };
  const unstaged = { state: "skipped", selected: null, takes: 0, settings: { needed: false } } as const;
  const board = buildBoard(STAGED, [status("staging", AT_TOWN, { settings: { needed: true } }), status("staging", inn, unstaged)], SCRIPT, []);
  expect(board.stagings.map(({ status }) => [locationOf(status.target), stagedThere(status)])).toEqual([["town", true], ["inn", false]]);
  // Nothing is left to make of the one it isn't staged at, and it opens its takes, to be turned on.
  expect(runSummary(board)).toEqual([]);
  expect(board.stagings.map(({ status }) => turnedOff(status))).toEqual([false, true]);
});

it("has where a scene is staged wait for what would go on from it", () => {
  const run = job({ scene: 1, kind: "run_all" });
  expect(placesWait([run], 1, "clip")).toContain("Wait until what's being made in the clip is done");
  expect(placesWait([job({ scene: 1, kind: "run", step: "keyframe" })], 1, "clip")).not.toBeNull();
  // One that's stopping makes nothing more, and a change of a take, a job of another scene or an image nothing of it.
  expect(placesWait([{ ...run, cancel_requested: true }], 1, "clip")).toBeNull();
  expect(placesWait([job({ scene: 1, kind: "change_take", step: "keyframe", shot: "shot_01", take: 1 })], 1, "clip")).toBeNull();
  expect(placesWait([run, job({ scene: null, kind: "generate_asset", step: "set" })], 2, "clip")).toBeNull();
});

it("names a staging by its place, in a key that's read back, and no other output by one", () => {
  const key = outputKey(status("staging", AT_TOWN));
  expect(key).toBe("staging/location/town");
  const parsed = parseOutputKey(key, STAGED, 1);
  expect([parsed?.step.name, parsed?.target]).toEqual(["staging", { ...NO_TARGET, ...AT_TOWN }]);
  expect(parseOutputKey(`scenes/4/${key}`, STAGED, 1)?.target.scene).toBe(4);
  const wrong = ["staging", "staging/town", "staging/character/mara", "staging/location/town/main", "sound_effect/location/sfx_01"];
  for (const each of wrong) expect(parseOutputKey(each, STAGED, 1)).toBeNull();
  expect(parseOutputKey(key, STAGED, null)).toBeNull();
});

it("queues of a scene's stagings those at the places a job is for", () => {
  const at = (id: string) => status("staging", { ...AT_TOWN, asset_id: id }, { state: "pending", selected: null, takes: 0 });
  const queued = (fields: Partial<Job>) =>
    ["town", "inn"].filter((id) => cellState(at(id), [job({ kind: "run", step: "staging", ...fields })]) === "queued");
  const outputs = (location?: string) => ({ model: "fake/a", outputs: [{ shot: null, effect: null, location }] });
  const inn = { asset_kind: "location", asset_id: "inn" } as const;

  expect(queued({})).toEqual(["town", "inn"]);
  expect(queued(inn)).toEqual(["inn"]);
  expect(queued({ only: outputs("inn") })).toEqual(["inn"]);
  expect(queued({ only: outputs() })).toEqual(["town", "inn"]);
  expect(queued({ kind: "change_take", take: 1, ...inn })).toEqual(["inn"]);
  // A job of a place is of that output, so it isn't left out though what it's made from isn't done.
  const waits = { ...at("inn"), needs: "Something to do first" };
  expect(cellState(waits, [job({ kind: "run", step: "staging", ...inn })])).toBe("queued");
  expect(cellState(waits, [job({ kind: "run", step: "staging" })])).toBe("pending");
});

it("says the place of a job of a scene's staging, and of one it failed at", () => {
  const inn = { asset_kind: "location", asset_id: "inn" } as const;
  const redo = job({ scene: 2, kind: "redo", step: "staging", ...inn });
  expect(describeJob(redo, STAGED, NUMBERING)).toBe("New take of staging · Scene 1, inn");
  expect(describeJob({ ...redo, status: "running", current: [{ step: "staging", scene: 2, ...inn }] }, STAGED, NUMBERING)).toBe(
    "Staging · Scene 1, inn",
  );
  const only = { model: "fake/a", outputs: [{ shot: null, effect: null, location: "inn" }] };
  expect(describeJob(job({ scene: 2, kind: "run", step: "staging", only }), STAGED, NUMBERING)).toBe("Staging · Scene 1, inn");

  const failure = { step: "staging", scene: 2, ...inn, reason: "It's busy", more: 0, rest_made: false };
  expect(describeFailure({ ...redo, failure }, STAGED, NUMBERING)).toBe("failed: It's busy");
  expect(describeFailure(job({ scene: 2, kind: "run", step: "staging", failure }), STAGED, NUMBERING)).toBe(
    "failed at inn: It's busy",
  );
  expect(describeFailure(job({ scene: 2, failure }), STAGED, NUMBERING)).toBe("failed at Staging · inn: It's busy");
});

it("names a reference image in its parts, which read as one name", () => {
  const side = { id: "side", label: "Side view", description: "" };
  const project = apiProject({ characters: [apiEntry({ id: "mara", name: "Mara", extra_images: [side] })] });
  const main: Target = { ...NO_TARGET, scene: null, asset_kind: "character", asset_id: "mara" };

  // The entry's name and an extra image's label are each typed text, shown in its own direction.
  expect(referenceParts(project, main)).toEqual({ name: "Mara", label: null });
  expect(referenceParts(project, { ...main, image: "side" })).toEqual({ name: "Mara", label: "Side view" });
  expect(referenceName(project, main)).toBe("Mara");
  expect(referenceName(project, { ...main, image: "side" })).toBe("Mara: Side view");
  // An image that isn't the entry's any more is called as the entry, and an entry that's gone by its ID.
  expect(referenceParts(project, { ...main, image: "gone" })).toEqual({ name: "Mara", label: null });
  expect(referenceParts(project, { ...main, asset_id: "nobody" })).toEqual({ name: "nobody", label: null });
});
