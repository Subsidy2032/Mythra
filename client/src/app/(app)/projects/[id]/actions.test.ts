import { beforeEach, expect, it, vi } from "vitest";

import {
  acceptReference,
  acceptTake,
  ApiError,
  cancelJob,
  changeReferenceTake,
  changeScript,
  changeTake,
  createScene,
  cropTake,
  deleteScene,
  queueFilm,
  queueReference,
  queueSceneJob,
  saveScript,
  selectReferenceTake,
  selectTake,
  setSceneDirection,
  setSceneEditing,
  setAssetSettings,
  setSceneTargetLength,
  setSlotSeed,
  setSlotSettings,
  uploadReferenceImage,
  uploadTake,
  type Job,
  type SceneEdit,
  type Script,
  type Target,
} from "@/lib/api";
import { SESSION_COOKIE } from "@/lib/session-cookie";
import { imageFile, isPng } from "@/test/images";
import { apiJob } from "@/test/models";
import { formData, jar, redirectOf } from "@/test/next";

import { makeFilm, makeReferences, newScene, stopJobs } from "./actions";
import { removeScene, runScene, runTargets, saveDirection, saveSceneEdit, writeScriptAgain } from "./scenes/[n]/actions";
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
const BUSY = new ApiError(409, "Job 4 is making the script, and nothing else can be changed until it's done");

const KEYFRAME: Output = { step: "keyframe", target: { ...NO_TARGET, shot: "shot_01" } };
const SHOTS = ["shot_01", "shot_02", "shot_03"].map((shot) => ({ shot, effect: null }));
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
});

it.each([
  ["runScene", () => runScene("night-signal", 2, { action: "run_all" }), [5]],
  ["runTargets", () => runTargets("night-signal", 2, "video", SHOTS.slice(0, 2)), [5, 6]],
  ["writeScriptAgain", () => writeScriptAgain("night-signal", 2, "redo", "30", null), [5]],
  ["saveSceneEdit", () => saveSceneEdit("night-signal", 2, {} as SceneEdit, ["subtitles", "assemble"]), [5, 6]],
  ["makeReferences", () => makeReferences("night-signal", [SIDE_VIEW, SET]), [5, 6]],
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
  vi.mocked(queueSceneJob).mockResolvedValueOnce(apiJob({ id: 5 })).mockRejectedValueOnce(BUSY);
  expect(await runTargets("night-signal", 2, "video", SHOTS)).toEqual({ error: BUSY.message, queued: [5] });
  expect(queueSceneJob).toHaveBeenCalledTimes(2);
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

it("stops jobs, passing over those that finished meanwhile or are gone", async () => {
  vi.mocked(cancelJob).mockImplementation(async (_token, id) => {
    if (id === 1) throw new ApiError(409, "Job 1 already finished (succeeded)");
    if (id === 2) throw new ApiError(404, "No job 2");
    return apiJob({ id });
  });
  expect(await stopJobs([1, 2, 3])).toBeUndefined();
  expect(vi.mocked(cancelJob).mock.calls).toEqual([
    ["t1", 1],
    ["t1", 2],
    ["t1", 3],
  ]);
});

it("asks every job to stop whatever the others answer, then says how many the API failed to answer for", async () => {
  const down = new ApiError(500, "Internal Server Error");
  vi.mocked(cancelJob).mockImplementation(async (_token, id) => {
    if (id === 2) throw down;
    return apiJob({ id });
  });
  expect(await stopJobs([1, 2, 3])).toEqual({ error: "1 of 3 jobs couldn't be asked to stop. Try again in a moment." });
  expect(vi.mocked(cancelJob).mock.calls).toEqual([
    ["t1", 1],
    ["t1", 2],
    ["t1", 3],
  ]);
  vi.mocked(cancelJob).mockClear();
  vi.mocked(cancelJob).mockRejectedValue(new ApiError(401, "Not logged in"));
  expect(await redirectOf(stopJobs([1, 2, 3]))).toBe("/login");
  expect(cancelJob).toHaveBeenCalledTimes(3);
});

const MANY_JOBS = Array.from({ length: 45 }, (_, at) => at + 1);

it("asks at most twenty jobs at a time", async () => {
  let beingAsked = 0;
  let mostAtOnce = 0;
  vi.mocked(cancelJob).mockImplementation(async (_token, id) => {
    mostAtOnce = Math.max(mostAtOnce, ++beingAsked);
    // It answers a few turns later, by when every job asked along with it has been asked.
    for (let turn = 0; turn < 3; turn++) await Promise.resolve();
    beingAsked--;
    return apiJob({ id });
  });
  expect(await stopJobs(MANY_JOBS)).toBeUndefined();
  expect(vi.mocked(cancelJob).mock.calls).toEqual(MANY_JOBS.map((id) => ["t1", id]));
  expect(mostAtOnce).toBe(20);
});

it("goes on asking the jobs after twenty when one of the first failed otherwise, and tells it at the end", async () => {
  const down = new ApiError(500, "Internal Server Error");
  vi.mocked(cancelJob).mockImplementation(async (_token, id) => {
    if (id === 3) throw down;
    return apiJob({ id });
  });
  expect(await stopJobs(MANY_JOBS)).toEqual({
    error: "1 of 45 jobs couldn't be asked to stop. Try again in a moment.",
  });
  expect(cancelJob).toHaveBeenCalledTimes(45);

  // A session that ends further on ends the asking after its own twenty, and is what's acted on.
  vi.mocked(cancelJob).mockReset();
  vi.mocked(cancelJob).mockImplementation(async (_token, id) => {
    if (id === 3) throw down;
    if (id === 25) throw new ApiError(401, "Not logged in");
    return apiJob({ id });
  });
  expect(await redirectOf(stopJobs(MANY_JOBS))).toBe("/login");
  expect(cancelJob).toHaveBeenCalledTimes(40);
});

it("stops asking when the session has ended", async () => {
  vi.mocked(cancelJob).mockRejectedValue(new ApiError(401, "Not logged in"));
  expect(await redirectOf(stopJobs(MANY_JOBS))).toBe("/login");
  expect(cancelJob).toHaveBeenCalledTimes(20);

  // The session's end is acted on though another job, earlier in the list, failed otherwise.
  vi.mocked(cancelJob).mockReset();
  vi.mocked(cancelJob).mockImplementation(async (_token, id) => {
    if (id === 3) throw new ApiError(500, "Internal Server Error");
    if (id === 5) throw new ApiError(401, "Not logged in");
    return apiJob({ id });
  });
  expect(await redirectOf(stopJobs(MANY_JOBS))).toBe("/login");
  expect(cancelJob).toHaveBeenCalledTimes(20);

  // A password that has to be changed first is refused for every job as well.
  vi.mocked(cancelJob).mockReset();
  vi.mocked(cancelJob).mockRejectedValue(new ApiError(403, "alice has to change their password first"));
  expect(await redirectOf(stopJobs(MANY_JOBS))).toBe("/change-password");
  expect(cancelJob).toHaveBeenCalledTimes(20);
});

it("tells the first thing that went wrong, in the jobs' order, once all were asked", async () => {
  const everyJobAsked = [
    ["t1", 1],
    ["t1", 2],
    ["t1", 3],
  ];
  const stale = new ApiError(422, "Unprocessable Content", { ref: "ab12cd" });
  // The later a job is in the list, the sooner it answers.
  const answerAfter = async (id: number) => {
    for (let turn = id; turn < 3; turn++) await Promise.resolve();
  };
  vi.mocked(cancelJob).mockImplementation(async (_token, id) => {
    await answerAfter(id);
    if (id === 2) throw stale;
    if (id === 3) throw new ApiError(400, "Job 3 can't be stopped");
    return apiJob({ id });
  });
  expect(await stopJobs([1, 2, 3])).toEqual({
    error: "Mythra couldn't take what this page sent (ref ab12cd). This is a problem in Mythra, not in what you entered.",
  });
  expect(vi.mocked(cancelJob).mock.calls).toEqual(everyJobAsked);

  // A failure that isn't the API's answer is counted, not thrown.
  vi.mocked(cancelJob).mockClear();
  vi.mocked(cancelJob).mockImplementation(async (_token, id) => {
    await answerAfter(id);
    if (id === 2) throw new TypeError("fetch failed");
    return apiJob({ id });
  });
  expect(await stopJobs([1, 2, 3])).toEqual({ error: "1 of 3 jobs couldn't be asked to stop. Try again in a moment." });
  expect(vi.mocked(cancelJob).mock.calls).toEqual(everyJobAsked);
});

it.each([
  ["some of them", [1, 2, 3, 4, 5], [2, 4], "2 of 5 jobs couldn't be asked to stop. Try again in a moment."],
  ["all of them", [1, 2, 3], [1, 2, 3], "The jobs couldn't be asked to stop. Try again in a moment."],
  ["the only one", [7], [7], "The job couldn't be asked to stop. Try again in a moment."],
  // A gateway's 502, which names no kind of failure, and an answer no action expects are counted as well.
  ["all, however it failed", [1, 2, 3, 4], [1, 2, 3, 4], "The jobs couldn't be asked to stop. Try again in a moment."],
])("says how many jobs the API failed to answer for, in the client's words: %s", async (_of, jobs, failing, told) => {
  // What each failing job is answered with, in turn: none of it is for the person.
  const failures = [
    new ApiError(500, "Internal Server Error"),
    new TypeError("fetch failed"),
    new ApiError(502, "Bad Gateway"),
    new ApiError(405, "Method Not Allowed"),
  ];
  vi.mocked(cancelJob).mockImplementation(async (_token, id) => {
    if (failing.includes(id)) throw failures[failing.indexOf(id)];
    return apiJob({ id });
  });
  expect(await stopJobs(jobs)).toEqual({ error: told });
  expect(vi.mocked(cancelJob).mock.calls).toEqual(jobs.map((id) => ["t1", id]));
});

it("tries every job though the API can't be reached", async () => {
  // Only a session the API refuses ends the asking.
  vi.mocked(cancelJob).mockRejectedValue(new TypeError("fetch failed"));
  expect(await stopJobs(MANY_JOBS)).toEqual({ error: "The jobs couldn't be asked to stop. Try again in a moment." });
  expect(cancelJob).toHaveBeenCalledTimes(45);
});

it("tells what the API refused in words before how many it failed to answer for", async () => {
  vi.mocked(cancelJob).mockImplementation(async (_token, id) => {
    if (id === 1) throw new ApiError(500, "Internal Server Error");
    if (id === 2) throw new ApiError(400, "Job 2 can't be stopped");
    return apiJob({ id });
  });
  expect(await stopJobs([1, 2, 3])).toEqual({ error: "Job 2 can't be stopped" });

  // Those with nothing to stop count among the jobs asked, not among those it failed to answer for.
  vi.mocked(cancelJob).mockImplementation(async (_token, id) => {
    if (id === 1) throw new ApiError(409, "Job 1 already finished (succeeded)");
    if (id === 2) throw new ApiError(404, "No job 2");
    throw new ApiError(500, "Internal Server Error");
  });
  expect(await stopJobs([1, 2, 3])).toEqual({ error: "1 of 3 jobs couldn't be asked to stop. Try again in a moment." });
});

it("queues the scene's runs: everything, a step, or a step for each target that can run", async () => {
  expect(await runScene("night-signal", 2, { action: "run_all" })).toEqual({ queued: [5] });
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
