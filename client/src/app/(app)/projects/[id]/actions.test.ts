import { beforeEach, expect, it, vi } from "vitest";

import {
  acceptReference,
  acceptTake,
  ApiError,
  cancelJob,
  changeReferenceTake,
  changeTake,
  createScene,
  cropTake,
  deleteScene,
  queueReference,
  queueSceneJob,
  saveScript,
  selectReferenceTake,
  selectTake,
  setSceneDirection,
  setAssetSettings,
  setSceneTargetLength,
  setSlotSeed,
  setSlotSettings,
  uploadReferenceImage,
  uploadTake,
  type Job,
  type Script,
  type Target,
} from "@/lib/api";
import { SESSION_COOKIE } from "@/lib/session-cookie";
import { imageFile, isPng } from "@/test/images";
import { formData, jar, redirectOf } from "@/test/next";

import { makeReferences, newScene, stopJobs } from "./actions";
import { removeScene, runScene, runTargets, saveDirection, writeScriptAgain } from "./scenes/[n]/actions";
import { saveSceneScript } from "./scenes/[n]/script/actions";
import {
  changeOutputTake,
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
const BUSY = new ApiError(409, "Job 4 is making the script, and nothing else can be changed until it's done");

beforeEach(() => {
  vi.clearAllMocks();
  jar.clear();
  jar.set(SESSION_COOKIE, "t1");
});

it("adds a scene and opens it; an empty direction lets the story go on", async () => {
  vi.mocked(createScene).mockResolvedValue(3);
  expect(await redirectOf(newScene("night-signal", undefined, formData({ direction: "  " })))).toBe(
    "/projects/night-signal/scenes/3",
  );
  expect(createScene).toHaveBeenCalledWith("t1", "night-signal", null, null);
  await redirectOf(newScene("night-signal", undefined, formData({ direction: "Rain", target_seconds: " 20 " })));
  expect(createScene).toHaveBeenLastCalledWith("t1", "night-signal", "Rain", 20);
  expect(await newScene("night-signal", undefined, formData({ target_seconds: "soon" }))).toEqual({
    error: "Give the length as a whole number of seconds, or leave it empty",
  });
  expect(createScene).toHaveBeenCalledTimes(2);
  vi.mocked(createScene).mockRejectedValue(BUSY);
  expect(await newScene("night-signal", undefined, formData({ direction: "Rain" }))).toEqual({ error: BUSY.message });
});

it("stops jobs, leaving those that finished meanwhile", async () => {
  vi.mocked(cancelJob).mockResolvedValue({} as Job);
  vi.mocked(cancelJob).mockRejectedValueOnce(new ApiError(409, "Job 1 already finished (succeeded)"));
  expect(await stopJobs([1, 2])).toBeUndefined();
  expect(vi.mocked(cancelJob).mock.calls).toEqual([
    ["t1", 1],
    ["t1", 2],
  ]);
});

it("queues the scene's runs: everything, a step, or a step for each target that can run", async () => {
  expect(await runScene("night-signal", 2, { action: "run_all" })).toBeUndefined();
  await runTargets("night-signal", 2, "video", [
    { shot: "shot_01", effect: null },
    { shot: "shot_03", effect: null },
  ]);
  expect(vi.mocked(queueSceneJob).mock.calls).toEqual([
    ["t1", "night-signal", 2, { action: "run_all" }],
    ["t1", "night-signal", 2, { action: "run", step: "video", shot: "shot_01", effect: undefined }],
    ["t1", "night-signal", 2, { action: "run", step: "video", shot: "shot_03", effect: undefined }],
  ]);
  await makeReferences("night-signal", [{ step: "reference_image", target: SIDE_VIEW.target }]);
  expect(queueReference).toHaveBeenCalledWith("t1", "night-signal", "character", "mara", "side", "reference_image");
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

it("queues a change of a take, of a scene's output or a reference image", async () => {
  const keyframe: Output = { step: "keyframe", target: { ...NO_TARGET, shot: "shot_01" } };
  expect(await changeOutputTake("night-signal", keyframe, 2, "  Remove the water ")).toBeUndefined();
  expect(changeTake).toHaveBeenCalledWith("t1", "night-signal", { scene: 2, step: "keyframe", shot: "shot_01", effect: null }, 2, "Remove the water", []);
  const hat = [{ output: "reference_image/prop/hat", take: 1 }];
  await changeOutputTake("night-signal", SIDE_VIEW, 1, "Give her a hat", hat);
  expect(changeReferenceTake).toHaveBeenCalledWith(
    "t1", "night-signal", "character", "mara", "side", 1, "Give her a hat", hat, "reference_image",
  );

  // Words are needed, and the API's refusal comes back as the error.
  expect(await changeOutputTake("night-signal", keyframe, 2, "   ")).toEqual({ error: "Describe the change to make" });
  vi.mocked(changeTake).mockRejectedValue(new ApiError(400, "fake/plain can't take an image to change"));
  expect(await changeOutputTake("night-signal", keyframe, 2, "More fog")).toEqual({
    error: "fake/plain can't take an image to change",
  });
});

it("crops a take of a shot's keyframe, saying why the API refused one", async () => {
  const keyframe: Output = { step: "keyframe", target: { ...NO_TARGET, shot: "shot_01" } };
  const box = { x: 0.25, y: 0.1, width: 0.5 };
  expect(await cropOutputTake("night-signal", keyframe, 2, box)).toBeUndefined();
  expect(cropTake).toHaveBeenCalledWith("t1", "night-signal", { scene: 2, step: "keyframe", shot: "shot_01", effect: null }, 2, box);

  vi.mocked(cropTake).mockRejectedValue(new ApiError(404, "keyframe for shot 1 has no take 9"));
  expect(await cropOutputTake("night-signal", keyframe, 9, box)).toEqual({ error: "keyframe for shot 1 has no take 9" });
});

it("uploads takes, images as PNG", async () => {
  const keyframe: Output = { step: "keyframe", target: { ...NO_TARGET, shot: "shot_01" } };
  const upload = (output: Output, media: string, file: File | string) => {
    const data = new FormData();
    data.set("file", file);
    return uploadOutputTake("night-signal", output, media, data);
  };

  expect(await upload(keyframe, "image", await imageFile("frame.jpg", "jpeg"))).toBeUndefined();
  const [, , slot, image, name] = vi.mocked(uploadTake).mock.calls[0];
  expect([slot, name]).toEqual([{ scene: 2, step: "keyframe", shot: "shot_01", effect: null }, "frame.png"]);
  expect(isPng(new Uint8Array(await image.arrayBuffer()))).toBe(true);

  await upload(SIDE_VIEW, "image", await imageFile("mara.webp", "webp"));
  const [, , kind, id, png, extra] = vi.mocked(uploadReferenceImage).mock.calls[0];
  expect([kind, id, extra, isPng(png)]).toEqual(["character", "mara", "side", true]);

  const voice = { step: "voice", target: { ...NO_TARGET, shot: "shot_01" } };
  await upload(voice, "audio", new File(["ID3"], "line.mp3"));
  expect(vi.mocked(uploadTake).mock.calls[1][4]).toBe("line.mp3");
  expect(await upload(keyframe, "image", new File(["not an image"], "frame.png"))).toEqual({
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
