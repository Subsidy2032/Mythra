import { beforeEach, expect, it, vi } from "vitest";

import type { ProjectSaveState } from "@/lib/action-errors";
import {
  addBibleEntry,
  addDocument,
  addExtraImage,
  ApiError,
  deleteBibleEntry,
  deleteDocument,
  deleteExtraImage,
  deleteTrack,
  getProject,
  getProjectRules,
  getResolvedWorkflow,
  listModels,
  listUnofferedModels,
  replaceTrackFile,
  setCharacterVoice,
  setEntrySeed,
  setNarratorVoice,
  setProjectSeed,
  setRules,
  setStepModel,
  updateBibleEntry,
  updateDocument,
  updateExtraImage,
  updateProject,
  updateTrack,
  uploadReferenceImage,
  uploadTrack,
  type Project,
} from "@/lib/api";
import { toFormData, type ProjectInput } from "@/lib/project-form";
import { SESSION_COOKIE } from "@/lib/session-cookie";
import { imageFile, isPng } from "@/test/images";
import { apiModel } from "@/test/models";
import { jar, redirectOf } from "@/test/next";
import { apiEntry, apiProject } from "@/test/projects";
import { RULES } from "@/test/rules";
import { FILM } from "@/test/workflows";

import { saveProject } from "./actions";

vi.mock("next/headers", async () => (await import("@/test/next")).headersMock);
vi.mock("next/navigation", async () => (await import("@/test/next")).navigationMock);
vi.mock("@/lib/api", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api")>();
  // Every call to the API mocked; ApiError stays a class.
  const mock = ([name, value]: [string, unknown]) => [name, typeof value === "function" && name !== "ApiError" ? vi.fn() : value];
  return Object.fromEntries(Object.entries(original).map(mock));
});

const SPEECH = { platform: "fake", modelId: "fake-speech" };
const OLD_IMAGE = { platform: "fake", model_id: "old-image" };

// The project as saved: Mara with a side view and a voice, a lighthouse, a theme of Mara's and a brief.
const SAVED: Project = apiProject({
  title: "Night Signal",
  premise: "A keeper hears from a sunken ship.",
  style: "Muted",
  aspect_ratio: "16:9",
  characters: [
    apiEntry({
      ...{ id: "mara", name: "Mara", extra_images: [{ id: "side", label: "Side", description: "" }] },
      voices: { fake: "gravel" },
    }),
  ],
  locations: [apiEntry({ id: "lighthouse", name: "Lighthouse", description: "White tower" })],
  tracks: [
    {
      ...{ id: "theme", name: "Theme", description: "Waltz", kind: "music", duration_seconds: 30 },
      owner: { kind: "character", id: "mara" },
    },
    { id: "surf", name: "Surf", description: "", kind: "ambience", owner: null, duration_seconds: 20 },
  ],
  documents: [
    { id: "brief", name: "Brief", text: "Keep it quiet." },
    { id: "old", name: "Old", text: "Gone." },
  ],
  rules: ["Mara sits at the head of the table."],
  narrator_voices: { fake: "warm" },
  model_choices: {
    reference_image: OLD_IMAGE,
    keyframe: OLD_IMAGE,
    end_frame: OLD_IMAGE,
    voice: { platform: SPEECH.platform, model_id: SPEECH.modelId },
  },
});

// The form as the edit page starts it from SAVED.
const UNCHANGED: ProjectInput = {
  title: "Night Signal",
  premise: "A keeper hears from a sunken ship.",
  style: "Muted",
  aspectRatio: "16:9",
  loudness: "web",
  characters: [
    {
      ...{ id: "mara", name: "Mara", description: "", image: null, hasImage: true, voice: "gravel" },
      extraImages: [{ id: "side", label: "Side", image: null, hasImage: true }],
    },
  ],
  locations: [{ id: "lighthouse", name: "Lighthouse", description: "White tower", image: null }],
  props: [],
  tracks: [
    {
      ...{ id: "theme", name: "Theme", description: "Waltz", kind: "music", seconds: 30, file: null },
      owner: { kind: "character", index: 0 },
    },
    { id: "surf", name: "Surf", description: "", kind: "ambience", owner: null, seconds: 20, file: null },
  ],
  documents: [
    { id: "brief", name: "Brief", text: "Keep it quiet." },
    { id: "old", name: "Old", text: "Gone." },
  ],
  rules: ["Mara sits at the head of the table."],
  openedWith: [
    ...["character/mara", "character/mara/side", "location/lighthouse", "track/theme", "track/surf"],
    ...["document/brief", "document/old", "rule/Mara sits at the head of the table."],
  ],
  narratorVoice: "warm",
  narratorVoiceSample: null,
  narratorVoiceConsent: false,
  models: { image: { platform: "fake", modelId: "old-image" }, speech: SPEECH },
  chosenTypes: [],
  seeds: {},
  workflow: "film",
  workflowChoices: {},
};

beforeEach(() => {
  vi.resetAllMocks();
  jar.clear();
  jar.set(SESSION_COOKIE, "t1");
  vi.mocked(getProjectRules).mockResolvedValue(RULES);
  vi.mocked(listModels).mockResolvedValue([]);
  vi.mocked(listUnofferedModels).mockResolvedValue([]);
  vi.mocked(getResolvedWorkflow).mockResolvedValue(FILM);
  vi.mocked(getProject).mockResolvedValue(SAVED);
  vi.mocked(addBibleEntry).mockImplementation(async (_token, _project, _kind, entry) =>
    apiEntry({ id: entry.name.toLowerCase().replace(/ /g, "_"), ...entry }),
  );
  vi.mocked(updateBibleEntry).mockImplementation(async (_token, _project, _kind, id, fields) =>
    apiEntry({ id, name: "", ...fields }),
  );
  vi.mocked(addExtraImage).mockImplementation(async (_token, _project, _kind, _entry, label, description = "") => ({
    id: label.toLowerCase(),
    label,
    description,
  }));
  vi.mocked(uploadTrack).mockImplementation(async (_token, _project, { name, description, kind, owner }) => ({
    ...{ id: name.toLowerCase(), name, description, kind, owner, duration_seconds: 1 },
  }));
  vi.mocked(addDocument).mockImplementation(async (_token, _project, { name, text }) => ({
    ...{ id: name.toLowerCase(), name, text },
  }));
});

const save = (input: ProjectInput, state?: ProjectSaveState) => saveProject("night-signal", state, toFormData(input));

it("changes nothing when nothing changed, and goes home", async () => {
  expect(await redirectOf(save(UNCHANGED))).toBe("/projects/night-signal");
  for (const write of [updateProject, setStepModel, updateBibleEntry, addBibleEntry, uploadReferenceImage]) {
    expect(write).not.toHaveBeenCalled();
  }
  for (const write of [setCharacterVoice, setNarratorVoice, updateTrack, deleteTrack, updateDocument, addDocument]) {
    expect(write).not.toHaveBeenCalled();
  }
  for (const write of [deleteBibleEntry, deleteExtraImage, replaceTrackFile]) expect(write).not.toHaveBeenCalled();
  for (const write of [setProjectSeed, setEntrySeed]) expect(write).not.toHaveBeenCalled();
  // Only the document removed from the form.
  expect(deleteDocument).not.toHaveBeenCalledWith("t1", "night-signal", "brief");
});

it("sends only the project's fields that changed", async () => {
  await redirectOf(save({ ...UNCHANGED, title: " Night Signals ", aspectRatio: "1:1", loudness: "ebu_r128" }));
  expect(updateProject).toHaveBeenCalledWith("t1", "night-signal", {
    title: "Night Signals",
    aspect_ratio: "1:1",
    loudness: "ebu_r128",
  });
});

it("leaves the models of a type nobody chose one for, whatever its steps have", async () => {
  const choices: Project["model_choices"] = {
    ...SAVED.model_choices,
    keyframe: { platform: "fake", model_id: "other-image" },
  };
  delete choices.end_frame;
  vi.mocked(getProject).mockResolvedValue({ ...SAVED, model_choices: choices });
  await redirectOf(save({ ...UNCHANGED, title: "Night Signals", seeds: { image: 7 } }));
  expect(updateProject).toHaveBeenCalledWith("t1", "night-signal", { title: "Night Signals" });
  expect(setStepModel).not.toHaveBeenCalled();
  expect(setProjectSeed).toHaveBeenCalledWith("t1", "night-signal", "image", 7);
});

it("sends no model for a type whose own, which can't run any more, was chosen back", async () => {
  // As the form sends it then: the type's own model and no choice. The video's was changed elsewhere meanwhile.
  const why = { unavailable: "Keyed's API key isn't set", unavailable_kind: "api_key" as const };
  vi.mocked(listModels).mockResolvedValue([apiModel({ type: "video", platform: "keyed", id: "keyed-video", ...why })]);
  const choices = { ...SAVED.model_choices, video: { platform: "fake", model_id: "fake-video" } };
  vi.mocked(getProject).mockResolvedValue({ ...SAVED, model_choices: choices });
  const video = { platform: "keyed", modelId: "keyed-video" };
  await redirectOf(save({ ...UNCHANGED, title: "Night Signals", models: { ...UNCHANGED.models, video } }));
  expect(updateProject).toHaveBeenCalledWith("t1", "night-signal", { title: "Night Signals" });
  expect(setStepModel).not.toHaveBeenCalled();
});

it("sets a type's new model on each of its steps", async () => {
  const image = { platform: "fake", modelId: "new-image" };
  await redirectOf(save({ ...UNCHANGED, models: { ...UNCHANGED.models, image }, chosenTypes: ["image"] }));
  const model = { platform: "fake", model_id: "new-image" };
  expect(vi.mocked(setStepModel).mock.calls).toEqual([
    ["t1", "night-signal", "reference_image", model],
    ["t1", "night-signal", "keyframe", model],
    ["t1", "night-signal", "end_frame", model],
  ]);
});

it("finishes a model's change that stopped halfway", async () => {
  const model = { platform: "fake", model_id: "new-image" };
  const choices = { ...SAVED.model_choices, reference_image: model };
  vi.mocked(getProject).mockResolvedValue({ ...SAVED, model_choices: choices });
  const image = { platform: "fake", modelId: "new-image" };
  await redirectOf(save({ ...UNCHANGED, models: { ...UNCHANGED.models, image }, chosenTypes: ["image"] }));
  expect(vi.mocked(setStepModel).mock.calls).toEqual([
    ["t1", "night-signal", "keyframe", model],
    ["t1", "night-signal", "end_frame", model],
  ]);
});

it("says why a model whose change stopped halfway can't be set any more", async () => {
  // The save that stopped set the reference images' model; since then the model can't run.
  const model = { platform: "fake", model_id: "new-image" };
  const choices = { ...SAVED.model_choices, reference_image: model };
  vi.mocked(getProject).mockResolvedValue({ ...SAVED, model_choices: choices });
  const why = { unavailable: "Fake's API key isn't set", unavailable_kind: "api_key" as const };
  vi.mocked(listModels).mockResolvedValue([apiModel({ type: "image", id: "new-image", ...why })]);
  vi.mocked(setStepModel).mockRejectedValue(new ApiError(400, "fake/new-image can't run: Fake's API key isn't set"));
  const image = { platform: "fake", modelId: "new-image" };
  const state = await save({ ...UNCHANGED, models: { ...UNCHANGED.models, image }, chosenTypes: ["image"] });
  expect(vi.mocked(setStepModel).mock.calls).toEqual([["t1", "night-signal", "keyframe", model]]);
  expect(state).toEqual({ error: "fake/new-image can't run: Fake's API key isn't set" });
});

it("sets the seeds that changed, of the models and the entries", async () => {
  const [mara] = SAVED.characters;
  vi.mocked(getProject).mockResolvedValue({ ...SAVED, seeds: { image: 7, text: 3 }, characters: [{ ...mara, seed: 8 }] });
  const input: ProjectInput = {
    ...UNCHANGED,
    seeds: { image: 7, video: 5 },
    characters: [{ ...UNCHANGED.characters[0], seed: null }],
    locations: [{ ...UNCHANGED.locations[0], seed: 9 }],
  };
  expect(await redirectOf(save(input))).toBe("/projects/night-signal");

  expect(vi.mocked(setProjectSeed).mock.calls).toEqual([
    ["t1", "night-signal", "text", null],
    ["t1", "night-signal", "video", 5],
  ]);
  expect(vi.mocked(setEntrySeed).mock.calls).toEqual([
    ["t1", "night-signal", "character", "mara", null],
    ["t1", "night-signal", "location", "lighthouse", 9],
  ]);
});

it("changes saved entries, adds new ones, and uploads the images chosen as PNG", async () => {
  const [mara] = UNCHANGED.characters;
  const input: ProjectInput = {
    ...UNCHANGED,
    characters: [
      {
        ...mara,
        name: "Mara Voss",
        image: await imageFile("mara.jpg", "jpeg"),
        extraImages: [
          { id: "side", label: "Side view", image: null, hasImage: true },
          { label: "Back", description: " Mara from behind ", image: await imageFile("back.png", "png") },
        ],
      },
      { name: "The Captain", description: "Drowned", image: null, voice: "" },
    ],
  };
  expect(await redirectOf(save(input))).toBe("/projects/night-signal");
  expect(updateBibleEntry).toHaveBeenCalledWith("t1", "night-signal", "character", "mara", { name: "Mara Voss" });
  expect(addBibleEntry).toHaveBeenCalledWith("t1", "night-signal", "character", {
    name: "The Captain",
    description: "Drowned",
  });
  // Only what changed: the side view's label, not its description.
  expect(updateExtraImage).toHaveBeenCalledWith("t1", "night-signal", "character", "mara", "side", {
    label: "Side view",
  });
  expect(addExtraImage).toHaveBeenCalledWith("t1", "night-signal", "character", "mara", "Back", "Mara from behind");
  const uploads = vi.mocked(uploadReferenceImage).mock.calls;
  expect(uploads.map(([, , kind, entry, , image]) => [kind, entry, image])).toEqual([
    ["character", "mara", undefined],
    ["character", "mara", "back"],
  ]);
  expect(uploads.every(([, , , , png]) => isPng(png))).toBe(true);
});

it("sends a saved image's description when only it changed", async () => {
  const [mara] = UNCHANGED.characters;
  const side = { id: "side", label: "Side", description: "Mara in profile", image: null, hasImage: true };
  await redirectOf(save({ ...UNCHANGED, characters: [{ ...mara, extraImages: [side] }] }));
  expect(updateExtraImage).toHaveBeenCalledWith("t1", "night-signal", "character", "mara", "side", {
    description: "Mara in profile",
  });
});

it("sets voices that changed, and the platform's default when it's chosen instead of a saved voice", async () => {
  vi.mocked(listModels).mockResolvedValue([
    apiModel({ id: "fake-speech", type: "speech", default_voice: "plain" }),
  ]);
  const [mara] = UNCHANGED.characters;
  await redirectOf(save({ ...UNCHANGED, characters: [{ ...mara, voice: "bright" }], narratorVoice: "" }));
  expect(setCharacterVoice).toHaveBeenCalledWith("t1", "night-signal", "mara", "fake", "bright");
  expect(setNarratorVoice).toHaveBeenCalledWith("t1", "night-signal", "fake", "plain");

  // Also of a default that its client dropped, which the project goes on using.
  vi.mocked(setNarratorVoice).mockClear();
  vi.mocked(listModels).mockResolvedValue([]);
  vi.mocked(listUnofferedModels).mockResolvedValue([apiModel({ id: "fake-speech", type: "speech", default_voice: "plain" })]);
  await redirectOf(save({ ...UNCHANGED, narratorVoice: "" }));
  expect(setNarratorVoice).toHaveBeenCalledWith("t1", "night-signal", "fake", "plain");
});

it("deletes the tracks and documents removed first, then changes and adds the others", async () => {
  const [theme] = UNCHANGED.tracks;
  const file = new File(["ID3"], "surf.mp3", { type: "audio/mpeg" });
  const input: ProjectInput = {
    ...UNCHANGED,
    tracks: [
      { ...theme, owner: null, description: "A slow waltz" },
      // Surf removed, and another added with its name.
      { name: "Surf", description: "", kind: "ambience", owner: { kind: "location", index: 0 }, seconds: 20, file },
    ],
    documents: [{ id: "brief", name: "Brief", text: "Keep it quieter." }, { name: "Notes", text: "More." }],
  };
  expect(await redirectOf(save(input))).toBe("/projects/night-signal");
  expect(deleteTrack).toHaveBeenCalledWith("t1", "night-signal", "surf");
  expect(vi.mocked(deleteTrack).mock.invocationCallOrder[0]).toBeLessThan(
    vi.mocked(uploadTrack).mock.invocationCallOrder[0],
  );
  expect(updateTrack).toHaveBeenCalledWith("t1", "night-signal", "theme", { description: "A slow waltz", owner: null });
  expect(uploadTrack).toHaveBeenCalledWith(
    "t1",
    "night-signal",
    { name: "Surf", description: "", kind: "ambience", owner: { kind: "location", id: "lighthouse" } },
    expect.any(File),
    "surf.mp3",
  );
  expect(deleteDocument).toHaveBeenCalledWith("t1", "night-signal", "old");
  expect(updateDocument).toHaveBeenCalledWith("t1", "night-signal", "brief", { text: "Keep it quieter." });
  expect(addDocument).toHaveBeenCalledWith("t1", "night-signal", { name: "Notes", text: "More." });
});

it("replaces the rules only when they changed, as the API keeps them", async () => {
  expect(await redirectOf(save({ ...UNCHANGED, rules: [" Mara sits at the head of the table. "] }))).toBe(
    "/projects/night-signal",
  );
  expect(setRules).not.toHaveBeenCalled();

  const rules = ["Mara sits at the head of the table.", " The keeper never smiles."];
  expect(await redirectOf(save({ ...UNCHANGED, rules }))).toBe("/projects/night-signal");
  expect(setRules).toHaveBeenCalledWith("t1", "night-signal", [
    "Mara sits at the head of the table.",
    "The keeper never smiles.",
  ]);
});

it("deletes the entries and extra images removed, before adding others", async () => {
  const [mara] = UNCHANGED.characters;
  const input: ProjectInput = {
    ...UNCHANGED,
    // Mara without her side view; the lighthouse removed, and another location added with its name.
    characters: [{ ...mara, extraImages: [] }],
    locations: [{ name: "Lighthouse", description: "Rebuilt", image: null }],
  };
  expect(await redirectOf(save(input))).toBe("/projects/night-signal");
  expect(deleteExtraImage).toHaveBeenCalledWith("t1", "night-signal", "character", "mara", "side");
  expect(deleteBibleEntry).toHaveBeenCalledWith("t1", "night-signal", "location", "lighthouse");
  expect(deleteBibleEntry).not.toHaveBeenCalledWith("t1", "night-signal", "character", "mara");
  expect(vi.mocked(deleteBibleEntry).mock.invocationCallOrder[0]).toBeLessThan(
    vi.mocked(addBibleEntry).mock.invocationCallOrder[0],
  );
});

it("keeps what was added since the form was opened", async () => {
  const [mara] = SAVED.characters;
  vi.mocked(getProject).mockResolvedValue({
    ...SAVED,
    characters: [
      { ...mara, extra_images: [...mara.extra_images, { id: "behind", label: "Behind", description: "" }] },
      apiEntry({ id: "jonah", name: "Jonah" }),
    ],
    locations: [...SAVED.locations, apiEntry({ id: "pier", name: "Pier" })],
    props: [apiEntry({ id: "lamp", name: "Lamp" })],
    tracks: [
      ...SAVED.tracks,
      { id: "bell", name: "Bell", description: "", kind: "effect", owner: null, duration_seconds: 2 },
    ],
    documents: [...SAVED.documents, { id: "notes", name: "Notes", text: "More." }],
    rules: [...SAVED.rules, "Nobody smiles."],
  });
  expect(await redirectOf(save(UNCHANGED))).toBe("/projects/night-signal");
  for (const remove of [deleteBibleEntry, deleteExtraImage, deleteTrack, deleteDocument]) {
    expect(remove).not.toHaveBeenCalled();
  }
  expect(setRules).not.toHaveBeenCalled();

  // What was removed from the form still goes, and only that. The new rule comes after the form's.
  const rules = ["Mara sits at the head of the table.", "The sea is never calm."];
  await redirectOf(save({ ...UNCHANGED, documents: [UNCHANGED.documents[0]], rules }));
  expect(vi.mocked(deleteDocument).mock.calls).toEqual([["t1", "night-signal", "old"]]);
  for (const remove of [deleteBibleEntry, deleteExtraImage, deleteTrack]) expect(remove).not.toHaveBeenCalled();
  expect(vi.mocked(setRules).mock.calls).toEqual([["t1", "night-signal", [...rules, "Nobody smiles."]]]);

  // A rule removed from the form goes too.
  await redirectOf(save({ ...UNCHANGED, rules: [] }));
  expect(setRules).toHaveBeenLastCalledWith("t1", "night-signal", ["Nobody smiles."]);
});

it("goes on with what a save that stopped halfway added, and keeps what was added in between", async () => {
  const [mara] = UNCHANGED.characters;
  const file = new File(["ID3"], "bell.mp3", { type: "audio/mpeg" });
  const HARBOUR_AT_NIGHT = apiEntry({
    id: "harbour",
    name: "Harbour",
    extra_images: [{ id: "night", label: "Night", description: "" }],
  });
  const input: ProjectInput = {
    ...UNCHANGED,
    characters: [{ ...mara, extraImages: [...mara.extraImages!, { label: "Back", image: null }] }],
    locations: [...UNCHANGED.locations, { name: "Harbour", description: "", image: null }],
    tracks: [...UNCHANGED.tracks, { name: "Bell", description: "", kind: "effect", owner: null, seconds: 2, file }],
    documents: [...UNCHANGED.documents, { name: "Notes", text: "More." }],
    rules: [...UNCHANGED.rules, "Nobody smiles."],
  };
  vi.mocked(setRules).mockRejectedValueOnce(new ApiError(409, "Project is busy"));
  const added = ["character/mara/back", "location/harbour", "track/bell", "document/notes"];
  const stopped = await save(input);
  expect(stopped).toEqual({ error: "Project is busy", added });

  // The project as that left it, with what a script added since: Jonah, and the harbour at night.
  const [saved] = SAVED.characters;
  vi.mocked(getProject).mockResolvedValue({
    ...SAVED,
    characters: [
      { ...saved, extra_images: [...saved.extra_images, { id: "back", label: "Back", description: "" }] },
      apiEntry({ id: "jonah", name: "Jonah" }),
    ],
    locations: [...SAVED.locations, HARBOUR_AT_NIGHT],
    tracks: [
      ...SAVED.tracks,
      { id: "bell", name: "Bell", description: "", kind: "effect", owner: null, duration_seconds: 2 },
    ],
    documents: [...SAVED.documents, { id: "notes", name: "Notes", text: "More." }],
  });
  // A save refused before it changes anything still knows of them.
  const refused = await save({ ...input, premise: " " }, stopped);
  expect(refused).toEqual({ error: "Describe the premise", added });

  expect(await redirectOf(save(input, refused))).toBe("/projects/night-signal");
  // Nothing is deleted, nor added again: the harbour is the one a picture was made of meanwhile.
  for (const remove of [deleteExtraImage, deleteBibleEntry, deleteTrack, deleteDocument]) {
    expect(remove).not.toHaveBeenCalled();
  }
  for (const add of [addExtraImage, addBibleEntry, uploadTrack, addDocument]) expect(add).toHaveBeenCalledTimes(1);
  expect(setRules).toHaveBeenLastCalledWith("t1", "night-signal", input.rules);
});

it("deletes what a failed save added and the form no longer has, never what it still has", async () => {
  // The failed save added the harbour, which was then removed from the form, and put Mara back, deleted elsewhere.
  vi.mocked(getProject).mockResolvedValue({
    ...SAVED,
    locations: [...SAVED.locations, apiEntry({ id: "harbour", name: "Harbour" })],
  });
  const state = { error: "Project is busy", added: ["location/harbour", "character/mara"] };
  expect(await redirectOf(save(UNCHANGED, state))).toBe("/projects/night-signal");
  expect(vi.mocked(deleteBibleEntry).mock.calls).toEqual([["t1", "night-signal", "location", "harbour"]]);
  expect(addBibleEntry).not.toHaveBeenCalled();
});

it("gives a saved track another kind and new audio, keeping it", async () => {
  const [theme, surf] = UNCHANGED.tracks;
  const file = new File(["ID3"], "theme.mp3", { type: "audio/mpeg" });
  await redirectOf(save({ ...UNCHANGED, tracks: [{ ...theme, kind: "ambience", file }, surf] }));
  expect(updateTrack).toHaveBeenCalledWith("t1", "night-signal", "theme", { kind: "ambience" });
  expect(replaceTrackFile).toHaveBeenCalledWith("t1", "night-signal", "theme", expect.any(File), "theme.mp3");
  expect(uploadTrack).not.toHaveBeenCalled();
  expect(deleteTrack).not.toHaveBeenCalled();
});

it("keeps a saved must-match prop's image and a saved track's audio without new files", async () => {
  vi.mocked(getProject).mockResolvedValue({
    ...SAVED,
    props: [apiEntry({ id: "can", name: "Fizz can", must_match: true })],
  });
  const props = [{ id: "can", name: "Fizz can", description: "", image: null, hasImage: true, mustMatch: true }];
  expect(await redirectOf(save({ ...UNCHANGED, props }))).toBe("/projects/night-signal");
  expect(updateBibleEntry).not.toHaveBeenCalled();
});

it("says when changes before a failure were saved", async () => {
  vi.mocked(addDocument).mockRejectedValue(new ApiError(409, "Project is busy"));
  vi.mocked(getProject).mockResolvedValueOnce(SAVED).mockResolvedValueOnce({ ...SAVED, version: SAVED.version + 1 });
  const input = { ...UNCHANGED, title: "Night Signals", documents: [{ name: "Notes", text: "More." }] };
  expect(await save(input)).toEqual({
    error: "Project is busy. Changes before it were saved: reload the page to see the project as it is now.",
  });
});

it("says only why when nothing was saved", async () => {
  vi.mocked(updateProject).mockRejectedValue(new ApiError(409, "Project is busy"));
  expect(await save({ ...UNCHANGED, title: "Night Signals" })).toEqual({ error: "Project is busy" });
});

it("checks the form before changing anything", async () => {
  expect(await save({ ...UNCHANGED, premise: " " })).toEqual({ error: "Describe the premise" });
  expect(getProject).not.toHaveBeenCalled();
});

it("says that there's no session, with what earlier saves added", async () => {
  jar.clear();
  expect(await save(UNCHANGED)).toEqual({ refusal: "/login" });
  expect(await save(UNCHANGED, { error: "Earlier", added: ["document/new"] })).toEqual({
    refusal: "/login",
    added: ["document/new"],
  });
  expect(getProject).not.toHaveBeenCalled();
});

const SERVER_ERROR = new ApiError(500, "Internal Server Error");
const WRONG = "Something went wrong in Mythra, so this may not be saved. Try again in a moment.";

it.each([
  ["a session that ends", new ApiError(401, "Session ended"), 2, { refusal: "/login", error: "Changes before it were saved; saving again goes on from there." }],
  ["a failure of the API's own", SERVER_ERROR, 2, { error: `${WRONG} Changes before it were saved; saving again goes on from there.` }],
  ["one that goes on", SERVER_ERROR, null, { error: `${WRONG} Changes before it may have been saved; saving again goes on from there.` }],
])("says what was saved before %s, and keeps what it added for the next save", async (_what, error, version, told) => {
  const logged = vi.spyOn(console, "error").mockImplementation(() => {});
  vi.mocked(addDocument).mockResolvedValueOnce({ id: "new", name: "New", text: "One" }).mockRejectedValueOnce(error);
  vi.mocked(getProject).mockResolvedValueOnce(SAVED);
  if (version === null) vi.mocked(getProject).mockRejectedValueOnce(SERVER_ERROR);
  else vi.mocked(getProject).mockResolvedValueOnce({ ...SAVED, version });
  const documents = [...UNCHANGED.documents, { name: "New", text: "One" }, { name: "Newer", text: "Two" }];
  const state = await save({ ...UNCHANGED, documents });
  expect(state).toEqual({ ...told, added: [expect.stringContaining("new")] });
  logged.mockRestore();
});

it("keeps what earlier saves added when the rules, the workflow or the project can't be read", async () => {
  const logged = vi.spyOn(console, "error").mockImplementation(() => {});
  const added = ["document/new"];
  for (const read of [getProjectRules, getResolvedWorkflow, getProject]) {
    vi.mocked(read).mockRejectedValueOnce(SERVER_ERROR);
    expect(await save(UNCHANGED, { error: "Earlier", added })).toEqual({ error: WRONG, added });
  }
  vi.mocked(getResolvedWorkflow).mockRejectedValueOnce(new ApiError(404, "No workflow"));
  expect(await save(UNCHANGED, { error: "Earlier", added })).toEqual({ error: "Choose a workflow", added });
  logged.mockRestore();
});
