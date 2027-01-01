import { beforeEach, expect, it, vi } from "vitest";

import {
  acceptReference,
  acceptTake,
  ApiError,
  changeReferenceTake,
  changeScript,
  changeTake,
  createScene,
  cropTake,
  deleteProject,
  deleteScene,
  deleteTrashedProject,
  deleteTrashedScene,
  getProject,
  getSceneCosts,
  getSceneStatus,
  listJobs,
  listScenes,
  queueFilm,
  queueReference,
  queueSceneJob,
  restoreTrashedProject,
  restoreTrashedScene,
  saveScript,
  selectReferenceTake,
  selectTake,
  setSceneDirection,
  setSceneEditing,
  setAssetSettings,
  setScenePlace,
  setSceneTargetLength,
  setSlotSeed,
  setSlotSettings,
  uploadReferenceImage,
  uploadTake,
  type Job,
  type Project,
  type SceneCosts,
  type SceneEdit,
  type SceneSummary,
  type Script,
  type SlotStatus,
  type Target,
} from "@/lib/api";
import { SESSION_COOKIE } from "@/lib/session-cookie";
import { imageFile, isPng } from "@/test/images";
import { apiJob } from "@/test/models";
import { formData, jar, redirectOf } from "@/test/next";

import { deleteProjectForGood, restoreProject } from "../_trash/actions";
import {
  applyRules,
  deleteSceneForGood,
  makeFilm,
  makeReferences,
  moveScene,
  newScene,
  removeProject,
  restoreScene,
} from "./actions";
import { removeScene, runScene, saveDirection, saveSceneEdit, writeScriptAgain } from "./scenes/[n]/actions";
import { saveSceneScript } from "./scenes/[n]/script/actions";
import {
  changeOutputTake,
  changeScriptTake,
  chooseTake,
  cropOutputTake,
  keepTake,
  makeTake,
  pinSeed,
  saveSettings,
  uploadOutputTake,
  type Output,
} from "./take-actions";

vi.mock("next/headers", async () => (await import("@/test/next")).headersMock);
vi.mock("next/navigation", async () => (await import("@/test/next")).navigationMock);
vi.mock("@/lib/api", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api")>();
  // Every call to the API mocked; ApiError stays a class.
  const mock = ([name, value]: [string, unknown]) => [name, typeof value === "function" && name !== "ApiError" ? vi.fn() : value];
  return Object.fromEntries(Object.entries(original).map(mock));
});

const NO_TARGET: Target = { scene: 2, shot: null, effect: null, asset_kind: null, asset_id: null, image: null };
const EFFECT = { step: "sound_effect", target: { ...NO_TARGET, shot: "shot_01", effect: "sfx_02" } };
const SIDE_VIEW = { step: "reference_image", target: { ...NO_TARGET, scene: null, asset_kind: "character" as const, asset_id: "mara", image: "side" } };
const SET = { step: "set", target: { ...NO_TARGET, scene: null, asset_kind: "location" as const, asset_id: "bar" } };
// A scene's staging in that set, which is the scene's and not the location's.
const STAGING = { step: "staging", target: { ...NO_TARGET, asset_kind: "location" as const, asset_id: "bar" } };
const BUSY = new ApiError(409, "Job 4 is making the script, and nothing else can be changed until it's done");

const KEYFRAME: Output = { step: "keyframe", target: { ...NO_TARGET, shot: "shot_01" } };
const SCRIPTS = [{ scene: 1, take: 2 }, { scene: 3, take: 1 }];
const FILM: Output = { step: "film", target: { ...NO_TARGET, scene: null } };

beforeEach(() => {
  vi.resetAllMocks();
  jar.clear();
  jar.set(SESSION_COOKIE, "t1");
  // Every call that queues a job answers with it, numbered from 5 on.
  let last = 4;
  for (const queue of [queueSceneJob, queueReference, queueFilm, changeTake, changeReferenceTake, changeScript]) {
    vi.mocked<(...args: never[]) => Promise<Job>>(queue).mockImplementation(async () => apiJob({ id: ++last }));
  }
  // The scripts of scenes 1 and 3 were written before the project's rule.
  vi.mocked(listJobs).mockResolvedValue([]);
  vi.mocked(getProject).mockResolvedValue({ rules: ["Nobody smiles."] } as Project);
  vi.mocked(listScenes).mockResolvedValue(SCRIPTS.map(({ scene, take }) => written(scene, take)));
  // Scene 2 waits for a reference image and a set, made with fake/a, and its sound effects are made with another model.
  vi.mocked(getSceneStatus).mockResolvedValue([toMake(SIDE_VIEW), toMake(SET)]);
  vi.mocked(getSceneCosts).mockResolvedValue({
    outputs: [{ ...EFFECT, model: "fake/sound" }, ...[SIDE_VIEW, SET].map((output) => ({ ...output, model: "fake/a" }))],
  } as SceneCosts);
});

/** A reference image or set of scene 2 that's ready to be made, unless given. */
const toMake = ({ step, target }: Output, fields: Partial<SlotStatus> = {}) =>
  ({ step, target, state: "pending", ready: true, selected: null, refusal: null, waits_for: [], ...fields }) as SlotStatus;

/** A scene whose script in use stands so, written before the project had rules. */
const written = (number: number, take: number, state: "done" | "stale" = "done") =>
  ({ number, script: { take, state, rules: [] } }) as unknown as SceneSummary;

it.each([
  ["runScene", () => runScene("night-signal", 2, { action: "run_all" }), [5]],
  ["writeScriptAgain", () => writeScriptAgain("night-signal", 2, "redo", "30", null), [5]],
  ["saveSceneEdit", () => saveSceneEdit("night-signal", 2, {} as SceneEdit, ["subtitles", "assemble"]), [5, 6]],
  ["makeReferences", () => makeReferences("night-signal", 2, "fake/a", [SIDE_VIEW, SET]), [5, 6]],
  ["applyRules", () => applyRules("night-signal", SCRIPTS), [5, 6]],
  ["makeFilm", () => makeFilm("night-signal"), [5]],
  ["makeTake of a scene's output", () => makeTake("night-signal", EFFECT, true), [5]],
  ["makeTake of a reference image", () => makeTake("night-signal", SIDE_VIEW, false), [5]],
  ["makeTake of the film", () => makeTake("night-signal", FILM, false), [5]],
  ["changeOutputTake of a scene's output", () => changeOutputTake("night-signal", KEYFRAME, 1, "More fog"), [5]],
  ["changeOutputTake of a reference image", () => changeOutputTake("night-signal", SIDE_VIEW, 1, "A hat"), [5]],
  ["changeScriptTake", () => changeScriptTake("night-signal", 2, 1, "More rain", null, false), [5]],
])("says which jobs it queued, for the page to follow: %s", async (_name, action, queued) => {
  expect(await action()).toEqual({ queued });
});

it("says which jobs were queued before one was refused", async () => {
  vi.mocked(queueReference).mockResolvedValueOnce(apiJob({ id: 5 })).mockRejectedValueOnce(BUSY);
  expect(await makeReferences("night-signal", 2, "fake/a", [SIDE_VIEW, SET])).toEqual({ error: BUSY.message, queued: [5] });
  expect(queueReference).toHaveBeenCalledTimes(2);
});

it("applies the rules to each script's take without words, for every shot", async () => {
  await applyRules("night-signal", SCRIPTS);
  expect(vi.mocked(changeScript).mock.calls).toEqual([
    ["t1", "night-signal", 1, 2, "", null, false, true],
    ["t1", "night-signal", 3, 1, "", null, false, true],
  ]);
});

it("applies the rules to no script that went out of date, got another take or a job since the page was opened", async () => {
  vi.mocked(listScenes).mockResolvedValue([written(1, 2), written(2, 1, "stale"), written(3, 2), written(4, 1), written(5, 1)]);
  vi.mocked(listJobs).mockResolvedValue([apiJob({ kind: "change_take", step: "script", scene: 4 })]);
  const shown = [{ scene: 1, take: 2 }, ...[2, 3, 4].map((scene) => ({ scene, take: 1 }))];
  expect(await applyRules("night-signal", shown)).toEqual({ queued: [5] });
  expect(vi.mocked(changeScript).mock.calls).toEqual([["t1", "night-signal", 1, 2, "", null, false, true]]);
  vi.mocked(listScenes).mockRejectedValue(new ApiError(404, "No project 'night-signal'"));
  expect(await applyRules("night-signal", shown)).toEqual({ error: "No project 'night-signal'" });
});

it("puts the scene together again only once its edit is saved", async () => {
  const edit = {} as SceneEdit;
  expect(await saveSceneEdit("night-signal", 2, edit, [])).toEqual({ queued: [] });
  expect(setSceneEditing).toHaveBeenCalledWith("t1", "night-signal", 2, edit);
  vi.mocked(setSceneEditing).mockRejectedValue(BUSY);
  expect(await saveSceneEdit("night-signal", 2, edit, ["subtitles", "assemble"])).toEqual({ error: BUSY.message });
  expect(queueSceneJob).not.toHaveBeenCalled();
});

it("adds a scene and opens it; an empty direction lets the story go on", async () => {
  vi.mocked(createScene).mockResolvedValue(3);
  expect(await redirectOf(newScene("night-signal", undefined, formData({ direction: "  " })))).toBe(
    "/projects/night-signal/scenes/3",
  );
  expect(createScene).toHaveBeenCalledWith("t1", "night-signal", null, null, undefined);
  await redirectOf(newScene("night-signal", undefined, formData({ direction: "Rain", target_seconds: " 20 " })));
  expect(createScene).toHaveBeenLastCalledWith("t1", "night-signal", "Rain", 20, undefined);
  await redirectOf(newScene("night-signal", undefined, formData({ direction: "Rain", after: "3" })));
  expect(createScene).toHaveBeenLastCalledWith("t1", "night-signal", "Rain", null, 3);
  // First, and at the end, as the field says them.
  await redirectOf(newScene("night-signal", undefined, formData({ after: "" })));
  expect(createScene).toHaveBeenLastCalledWith("t1", "night-signal", null, null, null);
  await redirectOf(newScene("night-signal", undefined, formData({ after: "end" })));
  expect(createScene).toHaveBeenLastCalledWith("t1", "night-signal", null, null, undefined);
  expect(await newScene("night-signal", undefined, formData({ target_seconds: "soon" }))).toEqual({
    error: "Give the length as a whole number of seconds, or leave it empty",
  });
  expect(createScene).toHaveBeenCalledTimes(5);
  vi.mocked(createScene).mockRejectedValue(BUSY);
  expect(await newScene("night-signal", undefined, formData({ direction: "Rain" }))).toEqual({ error: BUSY.message });
});

it("queues the scene's runs, and a job for each reference image and set", async () => {
  expect(await runScene("night-signal", 2, { action: "run_all" })).toEqual({ queued: [5] });
  expect(queueSceneJob).toHaveBeenCalledWith("t1", "night-signal", 2, { action: "run_all" });
  await makeReferences("night-signal", 2, "fake/a", [SIDE_VIEW, SET]);
  expect(vi.mocked(queueReference).mock.calls).toEqual([
    ["t1", "night-signal", "character", "mara", "side", "reference_image"],
    ["t1", "night-signal", "location", "bar", null, "set"],
  ]);
});

it("makes no reference image that was made, or that a job has, since the page was opened", async () => {
  vi.mocked(getSceneStatus).mockResolvedValue([toMake(SIDE_VIEW, { state: "done", selected: 1 }), toMake(SET)]);
  expect(await makeReferences("night-signal", 2, "fake/a", [SIDE_VIEW, SET])).toEqual({ queued: [5] });
  expect(vi.mocked(queueReference).mock.calls.map((each) => each[5])).toEqual(["set"]);

  vi.mocked(getSceneStatus).mockResolvedValue([toMake(SIDE_VIEW), toMake(SET)]);
  const making = apiJob({ kind: "generate_asset", scene: null, step: "set", asset_kind: "location", asset_id: "bar" });
  vi.mocked(listJobs).mockResolvedValue([making]);
  expect(await makeReferences("night-signal", 2, "fake/a", [SET])).toEqual({ queued: [] });
  vi.mocked(getSceneStatus).mockRejectedValue(new ApiError(404, "No scene 2"));
  expect(await makeReferences("night-signal", 2, "fake/a", [SET])).toEqual({ error: "No scene 2" });
  expect(queueReference).toHaveBeenCalledTimes(1);
});

it("makes no reference image with another model than the page showed", async () => {
  expect(await makeReferences("night-signal", 2, "local/own", [SIDE_VIEW, SET])).toEqual({
    error: "The model was changed to fake/a since, so nothing was made. Look again at what it costs.",
  });
  expect(queueReference).not.toHaveBeenCalled();
});

it("sets the direction and length and deletes the scene, saying why it can't while a job runs", async () => {
  await saveDirection("night-signal", 2, "  ", "");
  expect(setSceneDirection).toHaveBeenCalledWith("t1", "night-signal", 2, null);
  expect(setSceneTargetLength).toHaveBeenCalledWith("t1", "night-signal", 2, null);
  await saveDirection("night-signal", 2, "Rain", "30");
  expect(setSceneTargetLength).toHaveBeenLastCalledWith("t1", "night-signal", 2, 30);
  expect(await saveDirection("night-signal", 2, "Rain", "0")).toEqual({
    error: "Give the length as a whole number of seconds, or leave it empty",
  });
  expect(setSceneDirection).toHaveBeenCalledTimes(2);
  expect(await redirectOf(removeScene("night-signal", 2))).toBe("/projects/night-signal");
  vi.mocked(deleteScene).mockRejectedValue(BUSY);
  expect(await removeScene("night-signal", 2)).toEqual({ error: BUSY.message });
});

it("moves a scene, saying why it can't", async () => {
  expect(await moveScene("night-signal", 3, 1)).toBeUndefined();
  expect(setScenePlace).toHaveBeenLastCalledWith("t1", "night-signal", 3, 1);
  await moveScene("night-signal", 3, null);
  expect(setScenePlace).toHaveBeenLastCalledWith("t1", "night-signal", 3, null);
  vi.mocked(setScenePlace).mockRejectedValue(BUSY);
  expect(await moveScene("night-signal", 3, 1)).toEqual({ error: BUSY.message });
});

it.each([
  { what: "restores a scene from the trash", action: restoreScene, asks: () => restoreTrashedScene },
  { what: "deletes a scene in the trash for good", action: deleteSceneForGood, asks: () => deleteTrashedScene },
])("$what, saying why it can't", async ({ action, asks }) => {
  expect(await action("night-signal", 2)).toBeUndefined();
  expect(asks()).toHaveBeenCalledExactlyOnceWith("t1", "night-signal", 2);
  // Restored elsewhere, or deleted for good since the page was loaded.
  vi.mocked(asks()).mockRejectedValue(new ApiError(404, "That scene isn't in the trash"));
  expect(await action("night-signal", 2)).toEqual({ error: "That scene isn't in the trash" });
});

it("writes a script again to the length asked, setting it only when it changed", async () => {
  await writeScriptAgain("night-signal", 2, "redo", " 30 ", 30);
  expect(setSceneTargetLength).not.toHaveBeenCalled();
  expect(queueSceneJob).toHaveBeenLastCalledWith("t1", "night-signal", 2, { action: "redo", step: "script" });
  await writeScriptAgain("night-signal", 2, "run", "", 30);
  expect(setSceneTargetLength).toHaveBeenCalledWith("t1", "night-signal", 2, null);
  expect(queueSceneJob).toHaveBeenLastCalledWith("t1", "night-signal", 2, { action: "run", step: "script" });
  expect(await writeScriptAgain("night-signal", 2, "redo", "soon", null)).toEqual({
    error: "Give the length as a whole number of seconds, or leave it empty",
  });
  expect(queueSceneJob).toHaveBeenCalledTimes(2);
});

it("acts on a scene's output by its slot, and on a reference image by its entry", async () => {
  const slot = { scene: 2, step: "sound_effect", shot: "shot_01", effect: "sfx_02" };
  await chooseTake("night-signal", EFFECT, 3);
  await keepTake("night-signal", EFFECT);
  await pinSeed("night-signal", EFFECT, 42);
  await makeTake("night-signal", EFFECT, true);
  expect(selectTake).toHaveBeenCalledWith("t1", "night-signal", slot, 3);
  expect(acceptTake).toHaveBeenCalledWith("t1", "night-signal", slot);
  expect(setSlotSeed).toHaveBeenCalledWith("t1", "night-signal", slot, 42);
  expect(queueSceneJob).toHaveBeenCalledWith("t1", "night-signal", 2, {
    ...{ action: "redo", step: "sound_effect", shot: "shot_01", effect: "sfx_02" },
  });

  await chooseTake("night-signal", SIDE_VIEW, 2);
  await keepTake("night-signal", SIDE_VIEW);
  await pinSeed("night-signal", SIDE_VIEW, null);
  await makeTake("night-signal", SIDE_VIEW, false);
  expect(selectReferenceTake).toHaveBeenCalledWith("t1", "night-signal", "character", "mara", "side", 2, "reference_image");
  expect(acceptReference).toHaveBeenCalledWith("t1", "night-signal", "character", "mara", "side", "reference_image");
  expect(queueReference).toHaveBeenCalledWith("t1", "night-signal", "character", "mara", "side", "reference_image");

  // A location's set is the location's too, by its step; so are its settings.
  await chooseTake("night-signal", SET, 2);
  await makeTake("night-signal", SET, false);
  await saveSettings("night-signal", SET, { needed: false });
  expect(selectReferenceTake).toHaveBeenLastCalledWith("t1", "night-signal", "location", "bar", null, 2, "set");
  expect(queueReference).toHaveBeenLastCalledWith("t1", "night-signal", "location", "bar", null, "set");
  expect(setAssetSettings).toHaveBeenCalledWith("t1", "night-signal", "location", "bar", "set", { needed: false });
  expect(setSlotSettings).not.toHaveBeenCalled();
});

it("acts on a scene's staging by its slot, with its place, and never on the location", async () => {
  const slot = { scene: 2, step: "staging", shot: null, effect: null, location: "bar" };
  await chooseTake("night-signal", STAGING, 3);
  await keepTake("night-signal", STAGING);
  await pinSeed("night-signal", STAGING, 42);
  await saveSettings("night-signal", STAGING, {});
  await makeTake("night-signal", STAGING, true);
  await changeOutputTake("night-signal", STAGING, 3, "Sal sits down");
  expect(selectTake).toHaveBeenCalledWith("t1", "night-signal", slot, 3);
  expect(acceptTake).toHaveBeenCalledWith("t1", "night-signal", slot);
  expect(setSlotSeed).toHaveBeenCalledWith("t1", "night-signal", slot, 42);
  expect(setSlotSettings).toHaveBeenCalledWith("t1", "night-signal", slot, {});
  expect(queueSceneJob).toHaveBeenCalledWith("t1", "night-signal", 2, { action: "redo", step: "staging", location: "bar" });
  expect(changeTake).toHaveBeenCalledWith("t1", "night-signal", slot, 3, "Sal sits down", []);
  for (const ofTheLocation of [selectReferenceTake, acceptReference, setAssetSettings, queueReference, changeReferenceTake]) {
    expect(ofTheLocation).not.toHaveBeenCalled();
  }
});

it("queues a change of a take, of a scene's output or a reference image", async () => {
  expect(await changeOutputTake("night-signal", KEYFRAME, 2, "  Remove the water ")).toEqual({ queued: [5] });
  expect(changeTake).toHaveBeenCalledWith("t1", "night-signal", { scene: 2, step: "keyframe", shot: "shot_01", effect: null }, 2, "Remove the water", []);
  const hat = [{ output: "reference_image/prop/hat", take: 1 }];
  await changeOutputTake("night-signal", SIDE_VIEW, 1, "Give her a hat", hat);
  expect(changeReferenceTake).toHaveBeenCalledWith(
    "t1", "night-signal", "character", "mara", "side", 1, "Give her a hat", hat, "reference_image",
  );

  // Words are needed, and the API's refusal comes back as the error.
  expect(await changeOutputTake("night-signal", KEYFRAME, 2, "   ")).toEqual({ error: "Describe the change to make" });
  vi.mocked(changeTake).mockRejectedValue(new ApiError(400, "fake/plain can't take an image to change"));
  expect(await changeOutputTake("night-signal", KEYFRAME, 2, "More fog")).toEqual({
    error: "fake/plain can't take an image to change",
    queued: [],
  });
});

it("crops a take of a shot's keyframe, saying why the API refused one", async () => {
  const box = { x: 0.25, y: 0.1, width: 0.5 };
  expect(await cropOutputTake("night-signal", KEYFRAME, 2, box)).toBeUndefined();
  expect(cropTake).toHaveBeenCalledWith("t1", "night-signal", { scene: 2, step: "keyframe", shot: "shot_01", effect: null }, 2, box);

  vi.mocked(cropTake).mockRejectedValue(new ApiError(404, "keyframe for shot 1 has no take 9"));
  expect(await cropOutputTake("night-signal", KEYFRAME, 9, box)).toEqual({ error: "keyframe for shot 1 has no take 9" });
});

it("uploads takes, images as PNG", async () => {
  const upload = (output: Output, media: string, file: File | string) => {
    const data = new FormData();
    data.set("file", file);
    return uploadOutputTake("night-signal", output, media, data);
  };

  expect(await upload(KEYFRAME, "image", await imageFile("frame.jpg", "jpeg"))).toBeUndefined();
  const [, , slot, image, name] = vi.mocked(uploadTake).mock.calls[0];
  expect([slot, name]).toEqual([{ scene: 2, step: "keyframe", shot: "shot_01", effect: null }, "frame.png"]);
  expect(isPng(new Uint8Array(await image.arrayBuffer()))).toBe(true);

  await upload(SIDE_VIEW, "image", await imageFile("mara.webp", "webp"));
  const [, , kind, id, png, extra] = vi.mocked(uploadReferenceImage).mock.calls[0];
  expect([kind, id, extra, isPng(png)]).toEqual(["character", "mara", "side", true]);

  const voice = { step: "voice", target: { ...NO_TARGET, shot: "shot_01" } };
  await upload(voice, "audio", new File(["ID3"], "line.mp3"));
  expect(vi.mocked(uploadTake).mock.calls[1][4]).toBe("line.mp3");
  expect(await upload(KEYFRAME, "image", new File(["not an image"], "frame.png"))).toEqual({
    error: "frame.png can't be read as an image",
  });
  expect(await upload(voice, "audio", "")).toEqual({ error: "Choose a file to upload" });

  // What the API finds wrong with a file comes back as the error.
  const refusal = "The file isn't MP3, WAV, M4A, Ogg or FLAC audio";
  vi.mocked(uploadTake).mockRejectedValue(new ApiError(400, refusal));
  expect(await upload(voice, "audio", new File(["text"], "line.mp3"))).toEqual({ error: refusal });
});

it("saves an edited script, then goes back to the scene", async () => {
  const script = { summary: "S", shots: [] } as unknown as Script;
  expect(await redirectOf(saveSceneScript("night-signal", 2, undefined, script))).toBe("/projects/night-signal/scenes/2");
  expect(saveScript).toHaveBeenCalledWith("t1", "night-signal", 2, script);
  vi.mocked(saveScript).mockRejectedValue(new ApiError(400, "shot_02 is dialogue, so it needs a speaker"));
  expect(await saveSceneScript("night-signal", 2, undefined, script)).toEqual({
    error: "shot_02 is dialogue, so it needs a speaker",
  });
});

it("sends a visitor whose session ended to log in", async () => {
  jar.clear();
  expect(await redirectOf(runScene("night-signal", 2, { action: "run_all" }))).toBe("/login");
  expect(await redirectOf(chooseTake("night-signal", EFFECT, 1))).toBe("/login");
});

it("deletes the project and goes home, or says why it can't", async () => {
  expect(await redirectOf(removeProject("night-signal"))).toBe("/");
  expect(deleteProject).toHaveBeenCalledWith("t1", "night-signal");
  vi.mocked(deleteProject).mockRejectedValue(BUSY);
  expect(await removeProject("night-signal")).toEqual({ error: BUSY.message });
});

it.each([
  { what: "restores a project from the trash", action: restoreProject, asks: () => restoreTrashedProject },
  { what: "deletes a project in the trash for good", action: deleteProjectForGood, asks: () => deleteTrashedProject },
])("$what, saying why it can't", async ({ action, asks }) => {
  expect(await action("night-signal")).toBeUndefined();
  expect(asks()).toHaveBeenCalledWith("t1", "night-signal");
  vi.mocked(asks()).mockRejectedValue(new ApiError(404, "That project isn't in the trash"));
  expect(await action("night-signal")).toEqual({ error: "That project isn't in the trash" });
});
