import { beforeEach, expect, it, vi } from "vitest";

import {
  addBibleEntry,
  addDocument,
  addExtraImage,
  ApiError,
  cloneVoice,
  createProject,
  deleteProject,
  deleteTrashedProject,
  getProjectRules,
  getResolvedWorkflow,
  setCharacterVoice,
  setEntrySeed,
  setNarratorVoice,
  setRules,
  uploadReferenceImage,
  uploadTrack,
} from "@/lib/api";
import { toFormData, type ProjectInput } from "@/lib/project-form";
import { SESSION_COOKIE } from "@/lib/session-cookie";
import { imageFile, isPng } from "@/test/images";
import { jar, redirectOf } from "@/test/next";
import { apiEntry, apiProject } from "@/test/projects";
import { RULES } from "@/test/rules";
import { FILM, SPOKEN_FILM } from "@/test/workflows";

import { createNewProject } from "./actions";

vi.mock("next/headers", async () => (await import("@/test/next")).headersMock);
vi.mock("next/navigation", async () => (await import("@/test/next")).navigationMock);
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  createProject: vi.fn(),
  deleteProject: vi.fn(),
  deleteTrashedProject: vi.fn(),
  getProjectRules: vi.fn(),
  getResolvedWorkflow: vi.fn(),
  addBibleEntry: vi.fn(),
  addExtraImage: vi.fn(),
  uploadReferenceImage: vi.fn(),
  uploadTrack: vi.fn(),
  addDocument: vi.fn(),
  setCharacterVoice: vi.fn(),
  cloneVoice: vi.fn(),
  setNarratorVoice: vi.fn(),
  setEntrySeed: vi.fn(),
  setRules: vi.fn(),
}));

const PROJECT: ProjectInput = {
  title: " Night Signal ",
  premise: "A keeper hears from a sunken ship.",
  style: "",
  aspectRatio: "9:16",
  loudness: "web",
  characters: [],
  locations: [],
  props: [],
  tracks: [],
  documents: [],
  rules: [],
  openedWith: [],
  narratorVoice: "",
  narratorVoiceSample: null,
  narratorVoiceConsent: false,
  models: { speech: { platform: "mock", modelId: "mock-speech" } },
  chosenTypes: [],
  seeds: {},
  workflow: "film",
  workflowChoices: {},
};

beforeEach(() => {
  vi.resetAllMocks();
  jar.clear();
  jar.set(SESSION_COOKIE, "t1");
  vi.mocked(createProject).mockImplementation(async (_token, { title, premise, style, aspect_ratio }) =>
    apiProject({ title, premise, style, aspect_ratio }),
  );
  vi.mocked(addBibleEntry).mockImplementation(async (_token, _project, _kind, entry) =>
    apiEntry({ id: entry.name.toLowerCase().replace(/ /g, "_"), ...entry }),
  );
  vi.mocked(deleteProject).mockResolvedValue(undefined);
  vi.mocked(deleteTrashedProject).mockResolvedValue(undefined);
  vi.mocked(getProjectRules).mockResolvedValue(RULES);
  vi.mocked(getResolvedWorkflow).mockResolvedValue(FILM);
});

const submit = (input: ProjectInput) => createNewProject(undefined, toFormData(input));

it("creates the project, then its bible in order with PNG images, then goes home", async () => {
  const input: ProjectInput = {
    ...PROJECT,
    characters: [
      { name: "Mara Voss", description: " A keeper ", image: await imageFile("mara.jpg", "jpeg") },
      { name: "The Captain", description: "", image: null },
    ],
    locations: [{ name: "Lighthouse", description: "White tower", image: await imageFile("tower.webp", "webp") }],
  };
  expect(await redirectOf(submit(input))).toBe("/projects/night-signal");

  expect(createProject).toHaveBeenCalledWith("t1", {
    title: "Night Signal",
    premise: "A keeper hears from a sunken ship.",
    style: "",
    aspect_ratio: "9:16",
    loudness: "web",
    models: { speech: { platform: "mock", model_id: "mock-speech" } },
    seeds: {},
    workflow: "film",
    workflow_choices: {},
  });
  expect(setEntrySeed).not.toHaveBeenCalled();
  expect(vi.mocked(addBibleEntry).mock.calls).toEqual([
    ["t1", "night-signal", "character", { name: "Mara Voss", description: "A keeper" }],
    ["t1", "night-signal", "character", { name: "The Captain", description: "" }],
    ["t1", "night-signal", "location", { name: "Lighthouse", description: "White tower" }],
  ]);
  const uploads = vi.mocked(uploadReferenceImage).mock.calls;
  expect(uploads.map(([token, project, kind, id]) => [token, project, kind, id])).toEqual([
    ["t1", "night-signal", "character", "mara_voss"],
    ["t1", "night-signal", "location", "lighthouse"],
  ]);
  expect(uploads.every(([, , , , png]) => isPng(png))).toBe(true);
  expect(deleteProject).not.toHaveBeenCalled();
  // No voices were chosen, so the platform's default voice is used.
  expect(setCharacterVoice).not.toHaveBeenCalled();
  expect(setNarratorVoice).not.toHaveBeenCalled();
});

it("creates the project with its models' seeds, and sets entries' own", async () => {
  const input: ProjectInput = {
    ...PROJECT,
    seeds: { image: 7, text: 0 },
    characters: [
      { name: "Mara Voss", description: "", image: null, seed: 8 },
      { name: "The Captain", description: "", image: null, seed: null },
    ],
    // A must-match prop's images are never generated, so its seed isn't sent.
    props: [{ name: "Fizz", description: "", image: await imageFile("fizz.png", "png"), mustMatch: true, seed: 9 }],
  };
  expect(await redirectOf(submit(input))).toBe("/projects/night-signal");

  expect(vi.mocked(createProject).mock.calls[0][1].seeds).toEqual({ image: 7, text: 0 });
  expect(vi.mocked(setEntrySeed).mock.calls).toEqual([["t1", "night-signal", "character", "mara_voss", 8]]);
});

it("refuses seeds out of range", async () => {
  const tooBig = RULES.max_seed + 1;
  const result = await submit({ ...PROJECT, characters: [{ name: "Mara", description: "", image: null, seed: tooBig }] });
  expect(result).toEqual({ error: `A seed is a whole number from 0 to ${RULES.max_seed}` });
  expect(createProject).not.toHaveBeenCalled();
});

it("sets the chosen voices on the speech platform", async () => {
  const input: ProjectInput = {
    ...PROJECT,
    characters: [
      { name: "Mara Voss", description: "", image: null, voice: "deep" },
      { name: "The Captain", description: "", image: null },
    ],
    narratorVoice: "warm",
  };
  expect(await redirectOf(submit(input))).toBe("/projects/night-signal");

  expect(vi.mocked(setCharacterVoice).mock.calls).toEqual([["t1", "night-signal", "mara_voss", "mock", "deep"]]);
  expect(setNarratorVoice).toHaveBeenCalledWith("t1", "night-signal", "mock", "warm");
});

it("sets the voices on the video model's platform when the video speaks the lines", async () => {
  vi.mocked(getResolvedWorkflow).mockResolvedValue(SPOKEN_FILM);
  const input = {
    ...PROJECT,
    workflowChoices: { lines: "video" },
    models: { ...PROJECT.models, video: { platform: "kling", modelId: "kling-4.0" } },
    characters: [{ name: "Mara", description: "", image: null, voice: "v-mara" }],
    narratorVoice: "v-narrator",
  };
  await redirectOf(submit(input));

  expect(vi.mocked(createProject).mock.calls[0][1]).toMatchObject({ workflow: "film", workflow_choices: { lines: "video" } });
  expect(vi.mocked(setCharacterVoice).mock.calls).toEqual([["t1", "night-signal", "mara", "kling", "v-mara"]]);
  expect(vi.mocked(setNarratorVoice).mock.calls).toEqual([["t1", "night-signal", "kling", "v-narrator"]]);
});

it("creates the project with models only for the types its workflow uses", async () => {
  const models = {
    ...PROJECT.models,
    video: { platform: "kling", modelId: "kling-4.0" },
    lipsync: { platform: "fake", modelId: "paid-mouth" },
  };
  const input = { ...PROJECT, models, narratorVoice: "v-narrator" };
  // Spoken in the video: the form shows no speech or lip sync model, so neither is sent, whatever it holds for them.
  vi.mocked(getResolvedWorkflow).mockResolvedValue(SPOKEN_FILM);
  await redirectOf(submit({ ...input, workflowChoices: { lines: "video" } }));
  expect(getResolvedWorkflow).toHaveBeenCalledWith("t1", "film", { lines: "video" });
  expect(vi.mocked(createProject).mock.calls[0][1].models).toEqual({ video: { platform: "kling", model_id: "kling-4.0" } });
  // The video model speaks the lines, and its type is one the workflow uses: the voices are still its platform's.
  expect(vi.mocked(setNarratorVoice).mock.calls).toEqual([["t1", "night-signal", "kling", "v-narrator"]]);

  // Voiced on their own: both are shown, and sent.
  vi.mocked(getResolvedWorkflow).mockResolvedValue(FILM);
  await redirectOf(submit(input));
  expect(vi.mocked(createProject).mock.calls[1][1].models).toEqual({
    speech: { platform: "mock", model_id: "mock-speech" },
    video: { platform: "kling", model_id: "kling-4.0" },
    lipsync: { platform: "fake", model_id: "paid-mouth" },
  });
  expect(vi.mocked(setNarratorVoice).mock.calls[1]).toEqual(["t1", "night-signal", "mock", "v-narrator"]);
});

it("clones voices from recordings instead of choosing them", async () => {
  const recording = new File(["RIFF audio"], "mara.wav", { type: "audio/wav" });
  const input: ProjectInput = {
    ...PROJECT,
    characters: [
      { name: "Mara Voss", description: "", image: null, voice: "deep", voiceSample: recording, voiceConsent: true },
    ],
    narratorVoiceSample: new File(["ID3 audio"], "narrator.mp3", { type: "audio/mpeg" }),
    narratorVoiceConsent: true,
  };
  expect(await redirectOf(submit(input))).toBe("/projects/night-signal");

  const calls = vi.mocked(cloneVoice).mock.calls;
  // A recording wins over a voice chosen before it.
  const sent = calls.map(([token, project, character, , fileName, consent]) => [token, project, character, fileName, consent]);
  expect(sent).toEqual([
    ["t1", "night-signal", "mara_voss", "mara.wav", true],
    ["t1", "night-signal", null, "narrator.mp3", true],
  ]);
  expect(await (calls[0][3] as Blob).text()).toBe("RIFF audio");
  expect(setCharacterVoice).not.toHaveBeenCalled();
  expect(setNarratorVoice).not.toHaveBeenCalled();
});

it("removes the project when a voice is refused", async () => {
  vi.mocked(setNarratorVoice).mockRejectedValue(new ApiError(409, "project is busy"));
  expect(await submit({ ...PROJECT, narratorVoice: "warm" })).toEqual({ error: "project is busy" });
  expect(deleteProject).toHaveBeenCalledWith("t1", "night-signal");
});

it("adds extra images after the main one, uploading those that have a file", async () => {
  vi.mocked(addExtraImage).mockImplementation(async (_token, _project, _kind, _id, label, description = "") => ({
    id: label.toLowerCase().replace(/ /g, "_"),
    label,
    description,
  }));
  const input: ProjectInput = {
    ...PROJECT,
    characters: [
      {
        name: "Mara Voss",
        description: "",
        image: await imageFile("mara.png", "png"),
        extraImages: [
          { label: " Side view ", image: await imageFile("side.jpg", "jpeg") },
          { label: "Back", description: " Mara from behind ", image: null },
        ],
      },
    ],
  };
  expect(await redirectOf(submit(input))).toBe("/projects/night-signal");

  expect(vi.mocked(addExtraImage).mock.calls).toEqual([
    ["t1", "night-signal", "character", "mara_voss", "Side view", ""],
    ["t1", "night-signal", "character", "mara_voss", "Back", "Mara from behind"],
  ]);
  const uploads = vi.mocked(uploadReferenceImage).mock.calls;
  expect(uploads.map(([, , kind, id, png, image]) => [kind, id, isPng(png), image])).toEqual([
    ["character", "mara_voss", true, undefined],
    ["character", "mara_voss", true, "side_view"],
  ]);
});

it("refuses unreadable extra images before creating anything", async () => {
  const fake = new File(["not an image"], "side.png", { type: "image/png" });
  const mara = { name: "Mara", description: "", image: null, extraImages: [{ label: "Side", image: fake }] };
  expect(await submit({ ...PROJECT, characters: [mara] })).toEqual({
    error: 'The image "Side" of character "Mara" can\'t be read',
  });
  expect(createProject).not.toHaveBeenCalled();
});

it("creates props, then tracks, then documents", async () => {
  const jingle = new File(["ID3 audio"], "jingle.mp3", { type: "audio/mpeg" });
  const fizz = new File(["ID3 fizz"], "generated.mp3", { type: "audio/mpeg" });
  const input: ProjectInput = {
    ...PROJECT,
    props: [{ name: "Fizz can", description: "Red", image: await imageFile("can.jpg", "jpeg"), mustMatch: true }],
    tracks: [
      { name: " Jingle ", description: " Upbeat ", kind: "music", owner: null, seconds: 30, file: jingle },
      { name: "Fizz", description: "", kind: "effect", owner: { kind: "prop", index: 0 }, seconds: 2, file: fizz },
    ],
    documents: [{ name: "Brief ", text: "  Be bold.\n" }],
  };
  expect(await redirectOf(submit(input))).toBe("/projects/night-signal");

  expect(addBibleEntry).toHaveBeenCalledWith("t1", "night-signal", "prop", {
    name: "Fizz can",
    description: "Red",
    must_match: true,
  });
  const [[, , kind, id, png]] = vi.mocked(uploadReferenceImage).mock.calls;
  expect([kind, id, isPng(png)]).toEqual(["prop", "fizz_can", true]);
  const [[token, project, track, file, fileName], [, , effect, , effectName]] = vi.mocked(uploadTrack).mock.calls;
  expect([token, project, fileName]).toEqual(["t1", "night-signal", "jingle.mp3"]);
  expect(track).toEqual({ name: "Jingle", description: "Upbeat", kind: "music", owner: null });
  expect(await (file as Blob).text()).toBe("ID3 audio");
  // The track belongs to the prop by the ID the API gave it.
  expect(effect).toEqual({ name: "Fizz", description: "", kind: "effect", owner: { kind: "prop", id: "fizz_can" } });
  expect(effectName).toBe("generated.mp3");
  // The text goes as it is: whitespace can matter in Markdown.
  expect(addDocument).toHaveBeenCalledWith("t1", "night-signal", { name: "Brief", text: "  Be bold.\n" });
});

it("sets the rules last, and none when there are none", async () => {
  expect(await redirectOf(submit(PROJECT))).toBe("/projects/night-signal");
  expect(setRules).not.toHaveBeenCalled();

  const rules = ["Mara sits at the head of the table.", "The keeper never smiles."];
  expect(await redirectOf(submit({ ...PROJECT, rules }))).toBe("/projects/night-signal");
  expect(setRules).toHaveBeenCalledWith("t1", "night-signal", rules);
});

it("removes the project when a track is refused", async () => {
  vi.mocked(uploadTrack).mockRejectedValue(new ApiError(400, "The file isn't MP3, WAV, M4A, Ogg or FLAC audio"));
  const jingle = new File(["?"], "jingle.mp3", { type: "audio/mpeg" });
  const tracks = [{ name: "Jingle", description: "", kind: "music" as const, owner: null, seconds: 30, file: jingle }];
  const result = await submit({ ...PROJECT, tracks });
  expect(result).toEqual({ error: "The file isn't MP3, WAV, M4A, Ogg or FLAC audio" });
  expect(deleteProject).toHaveBeenCalledWith("t1", "night-signal");
});

it("checks the form again before creating anything", async () => {
  expect(await submit({ ...PROJECT, title: "" })).toEqual({ error: "Give the project a title" });
  expect(createProject).not.toHaveBeenCalled();
});

it("refuses unreadable images before creating anything", async () => {
  const fake = new File(["not an image"], "mara.png", { type: "image/png" });
  const result = await submit({ ...PROJECT, characters: [{ name: "Mara", description: "", image: fake }] });
  expect(result).toEqual({ error: 'The image of character "Mara" can\'t be read' });
  expect(createProject).not.toHaveBeenCalled();
});

it("shows why the API refused the project", async () => {
  vi.mocked(createProject).mockRejectedValue(new ApiError(400, "Project 'Night Signal' already exists"));
  expect(await submit(PROJECT)).toEqual({ error: "Project 'Night Signal' already exists" });
  expect(deleteProject).not.toHaveBeenCalled();
});

it("removes the project when part of its bible fails, and says why", async () => {
  vi.mocked(uploadReferenceImage).mockRejectedValue(new ApiError(409, "Can't upload reference_image yet"));
  const input = { ...PROJECT, characters: [{ name: "Mara", description: "", image: await imageFile("m.png", "png") }] };
  expect(await submit(input)).toEqual({ error: "Can't upload reference_image yet" });
  expect(deleteProject).toHaveBeenCalledWith("t1", "night-signal");
  // From the trash too, where it was moved first.
  expect(deleteTrashedProject).toHaveBeenCalledWith("t1", "night-signal");
  expect(vi.mocked(deleteProject).mock.invocationCallOrder[0]).toBeLessThan(
    vi.mocked(deleteTrashedProject).mock.invocationCallOrder[0],
  );
});

it("says only why the project wasn't created when it's left in the trash", async () => {
  vi.mocked(addBibleEntry).mockRejectedValue(new ApiError(400, "Character 'Mara' already exists"));
  vi.mocked(deleteTrashedProject).mockRejectedValue(new ApiError(404, "That project isn't in the trash"));
  const input = { ...PROJECT, characters: [{ name: "Mara", description: "", image: null }] };
  expect(await submit(input)).toEqual({ error: "Character 'Mara' already exists" });
});

it("says so when the half-made project couldn't be removed", async () => {
  vi.mocked(addBibleEntry).mockRejectedValue(new ApiError(400, "Character 'Mara' already exists"));
  vi.mocked(deleteProject).mockRejectedValue(new ApiError(500, "Internal Server Error"));
  const input = { ...PROJECT, characters: [{ name: "Mara", description: "", image: null }] };
  expect(await submit(input)).toEqual({
    error: `Character 'Mara' already exists. The project "night-signal" was created but couldn't be removed: delete it before you create it again.`,
  });
  expect(deleteTrashedProject).not.toHaveBeenCalled();
});

it.each([
  [401, "/login"],
  [403, "/change-password"],
])("says where to go first when the API answers %i, rather than leaving with the form", async (status, refusal) => {
  vi.mocked(createProject).mockRejectedValue(new ApiError(status, "No"));
  expect(await submit(PROJECT)).toEqual({ refusal });
});

it("says that there's no session before anything is created", async () => {
  jar.clear();
  expect(await submit(PROJECT)).toEqual({ refusal: "/login" });
  expect(createProject).not.toHaveBeenCalled();
});

it.each([["an API error", new ApiError(500, "Internal Server Error")], ["no answer", new TypeError("fetch failed")]])(
  "keeps the form after %s, and removes the project",
  async (_what, error) => {
    const logged = vi.spyOn(console, "error").mockImplementation(() => {});
    vi.mocked(addBibleEntry).mockRejectedValue(error);
    const sent = submit({ ...PROJECT, locations: [{ name: "Harbour", description: "", image: null }] });
    // Not in the API's words, which go to the log.
    expect(await sent).toEqual({ error: "Something went wrong in Mythra, so this may not be saved. Try again in a moment." });
    expect(logged).toHaveBeenCalledWith(error);
    expect(deleteProject).toHaveBeenCalledWith("t1", "night-signal");
    logged.mockRestore();
  },
);

it("asks for a workflow only when the API doesn't have the one chosen", async () => {
  const logged = vi.spyOn(console, "error").mockImplementation(() => {});
  vi.mocked(getResolvedWorkflow).mockRejectedValueOnce(new ApiError(404, "No workflow"));
  expect(await submit(PROJECT)).toEqual({ error: "Choose a workflow" });
  vi.mocked(getResolvedWorkflow).mockRejectedValueOnce(new ApiError(500, "Internal Server Error"));
  expect(await submit(PROJECT)).toEqual({ error: expect.stringContaining("Something went wrong in Mythra") });
  logged.mockRestore();
});

it("says that a half-made project is there when the session ended too", async () => {
  vi.mocked(addBibleEntry).mockRejectedValue(new ApiError(401, "Session ended"));
  vi.mocked(deleteProject).mockRejectedValue(new ApiError(401, "Session ended"));
  const input = { ...PROJECT, characters: [{ name: "Mara", description: "", image: null }] };
  expect(await submit(input)).toEqual({
    refusal: "/login",
    error: expect.stringContaining('The project "night-signal" was created but couldn\'t be removed: delete it before you create it again.'),
  });
});

it("keeps the form when the API can't say what a project can have", async () => {
  vi.mocked(getProjectRules).mockRejectedValueOnce(new ApiError(401, "Session ended"));
  expect(await submit(PROJECT)).toEqual({ refusal: "/login" });
  expect(createProject).not.toHaveBeenCalled();
});
