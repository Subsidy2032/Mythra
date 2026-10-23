import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  addBibleEntry,
  addDocument,
  addExtraImage,
  ApiError,
  cloneVoice,
  createProject,
  deleteProject,
  getProjectRules,
  listVoices,
  setCharacterVoice,
  setNarratorVoice,
  speakVoiceSample,
  suggest,
  uploadReferenceImage,
  uploadTrack,
} from "@/lib/api";
import { suggestionRequest, toFormData, type ProjectInput } from "@/lib/project-form";
import { SESSION_COOKIE } from "@/lib/session-cookie";
import { imageFile, isPng } from "@/test/images";
import { jar, redirectOf } from "@/test/next";
import { RULES } from "@/test/rules";

import { createNewProject, speechVoices, suggestField, voiceSample } from "./actions";

vi.mock("next/headers", async () => (await import("@/test/next")).headersMock);
vi.mock("next/navigation", async () => (await import("@/test/next")).navigationMock);
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  createProject: vi.fn(),
  deleteProject: vi.fn(),
  getProjectRules: vi.fn(),
  addBibleEntry: vi.fn(),
  addExtraImage: vi.fn(),
  uploadReferenceImage: vi.fn(),
  uploadTrack: vi.fn(),
  addDocument: vi.fn(),
  setCharacterVoice: vi.fn(),
  cloneVoice: vi.fn(),
  listVoices: vi.fn(),
  setNarratorVoice: vi.fn(),
  speakVoiceSample: vi.fn(),
  suggest: vi.fn(),
}));

const PROJECT: ProjectInput = {
  title: " Night Signal ",
  premise: "A keeper hears from a sunken ship.",
  style: "",
  aspectRatio: "9:16",
  characters: [],
  locations: [],
  props: [],
  tracks: [],
  documents: [],
  narratorVoice: "",
  narratorVoiceSample: null,
  narratorVoiceConsent: false,
  models: { speech: { platform: "mock", modelId: "mock-speech" } },
};

beforeEach(() => {
  vi.resetAllMocks();
  jar.clear();
  jar.set(SESSION_COOKIE, "t1");
  vi.mocked(createProject).mockImplementation(async (_token, project) => ({ id: "night-signal", ...project }));
  vi.mocked(addBibleEntry).mockImplementation(async (_token, _project, _kind, entry) => ({
    id: entry.name.toLowerCase().replace(/ /g, "_"),
    ...entry,
  }));
  vi.mocked(deleteProject).mockResolvedValue(undefined);
  vi.mocked(getProjectRules).mockResolvedValue(RULES);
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
  expect(await redirectOf(submit(input))).toBe("/");

  expect(createProject).toHaveBeenCalledWith("t1", {
    title: "Night Signal",
    premise: "A keeper hears from a sunken ship.",
    style: "",
    aspect_ratio: "9:16",
    models: { speech: { platform: "mock", model_id: "mock-speech" } },
  });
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

it("sets the chosen voices on the speech platform", async () => {
  const input: ProjectInput = {
    ...PROJECT,
    characters: [
      { name: "Mara Voss", description: "", image: null, voice: "deep" },
      { name: "The Captain", description: "", image: null },
    ],
    narratorVoice: "warm",
  };
  expect(await redirectOf(submit(input))).toBe("/");

  expect(vi.mocked(setCharacterVoice).mock.calls).toEqual([["t1", "night-signal", "mara_voss", "mock", "deep"]]);
  expect(setNarratorVoice).toHaveBeenCalledWith("t1", "night-signal", "mock", "warm");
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
  expect(await redirectOf(submit(input))).toBe("/");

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
  vi.mocked(addExtraImage).mockImplementation(async (_token, _project, _kind, _id, label) => ({
    id: label.toLowerCase().replace(/ /g, "_"),
    label,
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
          { label: "Back", image: null },
        ],
      },
    ],
  };
  expect(await redirectOf(submit(input))).toBe("/");

  expect(vi.mocked(addExtraImage).mock.calls).toEqual([
    ["t1", "night-signal", "character", "mara_voss", "Side view"],
    ["t1", "night-signal", "character", "mara_voss", "Back"],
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
  expect(await redirectOf(submit(input))).toBe("/");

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
  vi.mocked(createProject).mockRejectedValue(new ApiError(400, "Project 'night-signal' already exists"));
  expect(await submit(PROJECT)).toEqual({ error: "Project 'night-signal' already exists" });
  expect(deleteProject).not.toHaveBeenCalled();
});

it("removes the project when part of its bible fails, and says why", async () => {
  vi.mocked(uploadReferenceImage).mockRejectedValue(new ApiError(409, "Can't upload reference_image yet"));
  const input = { ...PROJECT, characters: [{ name: "Mara", description: "", image: await imageFile("m.png", "png") }] };
  expect(await submit(input)).toEqual({ error: "Can't upload reference_image yet" });
  expect(deleteProject).toHaveBeenCalledWith("t1", "night-signal");
});

it("says so when the half-made project couldn't be removed", async () => {
  vi.mocked(addBibleEntry).mockRejectedValue(new ApiError(400, "Character 'mara' already exists"));
  vi.mocked(deleteProject).mockRejectedValue(new ApiError(500, "Internal Server Error"));
  const input = { ...PROJECT, characters: [{ name: "Mara", description: "", image: null }] };
  expect(await submit(input)).toEqual({
    error: `Character 'mara' already exists. The project "night-signal" was created but couldn't be removed.`,
  });
});

it.each([
  [401, "/login"],
  [403, "/change-password"],
])("sends the user away when the API answers %i", async (status, url) => {
  vi.mocked(createProject).mockRejectedValue(new ApiError(status, "No"));
  expect(await redirectOf(submit(PROJECT))).toBe(url);
});

it("sends visitors without a session to the login page", async () => {
  jar.clear();
  expect(await redirectOf(submit(PROJECT))).toBe("/login");
  expect(createProject).not.toHaveBeenCalled();
});

it("lets unexpected API errors through to the error page, after removing the project", async () => {
  vi.mocked(addBibleEntry).mockRejectedValue(new ApiError(500, "Internal Server Error"));
  await expect(submit({ ...PROJECT, locations: [{ name: "Harbour", description: "", image: null }] })).rejects.toThrow(
    "Internal Server Error",
  );
  expect(deleteProject).toHaveBeenCalledWith("t1", "night-signal");
});

describe("suggestions", () => {
  const request = suggestionRequest(PROJECT, "title");
  const suggestion = { field: "title" as const, text: null, image_base64: null };

  it("asks the API with the session's token and returns the text", async () => {
    vi.mocked(suggest).mockResolvedValue({ ...suggestion, text: "The Last Light" });
    expect(await suggestField(request)).toEqual({ text: "The Last Light" });
    expect(suggest).toHaveBeenCalledWith("t1", request);
  });

  it("returns the seed a suggestion was made with", async () => {
    vi.mocked(suggest).mockResolvedValue({ ...suggestion, text: "The Last Light", seed: 42 });
    expect(await suggestField({ ...request, seed: 42 })).toEqual({ text: "The Last Light", seed: 42 });
    expect(suggest).toHaveBeenCalledWith("t1", { ...request, seed: 42 });
    const jpeg = new Uint8Array(await (await imageFile("s.jpg", "jpeg")).arrayBuffer());
    vi.mocked(suggest).mockResolvedValue({ ...suggestion, image_base64: Buffer.from(jpeg).toString("base64"), seed: 7 });
    expect(await suggestField(request)).toEqual({ image: expect.any(String), seed: 7 });
  });

  it("returns a suggested voice with its ID", async () => {
    const voice = { id: "deep", name: "Deep", description: "Low", sample_url: null };
    vi.mocked(suggest).mockResolvedValue({ ...suggestion, field: "voice", text: "deep", voice });
    expect(await suggestField(suggestionRequest(PROJECT, "voice"))).toEqual({ text: "deep", voice });
  });

  it("returns images as PNG, whatever format the model made", async () => {
    const jpeg = new Uint8Array(await (await imageFile("s.jpg", "jpeg")).arrayBuffer());
    vi.mocked(suggest).mockResolvedValue({ ...suggestion, image_base64: Buffer.from(jpeg).toString("base64") });
    const result = await suggestField(suggestionRequest(PROJECT, "image", { entry: { kind: "character", index: 0 } }));
    expect(result).toEqual({ image: expect.any(String) });
    expect(isPng(Buffer.from((result as { image: string }).image, "base64"))).toBe(true);
  });

  it("returns generated audio as it is, with its format", async () => {
    const audio = Buffer.from("ID3 audio").toString("base64");
    const generated = { ...suggestion, field: "audio" as const, audio_base64: audio, audio_extension: ".wav" };
    vi.mocked(suggest).mockResolvedValue(generated);
    expect(await suggestField(request)).toEqual({ audio, extension: ".wav" });
  });

  it("says so when the suggested image can't be read", async () => {
    vi.mocked(suggest).mockResolvedValue({ ...suggestion, image_base64: Buffer.from("nope").toString("base64") });
    expect(await suggestField(request)).toEqual({ error: "The suggested image can't be read" });
  });

  it.each([
    [new ApiError(409, "The model's suggestion is empty"), "The model's suggestion is empty"],
    [new ApiError(500, "Internal Server Error"), "The model couldn't make a suggestion. Try again in a moment."],
    // Such as an API older than the suggestions route.
    [new ApiError(404, "Not Found"), "Couldn't get a suggestion: Not Found"],
  ])("shows why there's no suggestion", async (error, message) => {
    vi.mocked(suggest).mockRejectedValue(error);
    expect(await suggestField(request)).toEqual({ error: message });
  });

  it("sends visitors without a session to the login page", async () => {
    jar.clear();
    expect(await redirectOf(suggestField(request))).toBe("/login");
    expect(suggest).not.toHaveBeenCalled();
  });
});

describe("voices", () => {
  const model = { platform: "mock", modelId: "mock-speech" };

  it("lists one speech model's voices, when asked", async () => {
    const voices = [{ id: "deep", name: "Deep", description: "", sample_url: null, is_default: false }];
    vi.mocked(listVoices).mockResolvedValue(voices);
    expect(await speechVoices(model)).toEqual({ voices });
    expect(listVoices).toHaveBeenCalledWith("t1", "mock", "mock-speech");
  });

  it.each([
    [new ApiError(500, "Internal Server Error"), "The voices couldn't be listed. Try again in a moment."],
    [new ApiError(404, "mock has no model 'x'"), "Couldn't list the voices: mock has no model 'x'"],
    [new ApiError(400, "It isn't a speech model, so it has no voices"), "It isn't a speech model, so it has no voices"],
  ])("shows why the voices can't be listed", async (error, message) => {
    vi.mocked(listVoices).mockRejectedValue(error);
    expect(await speechVoices(model)).toEqual({ error: message });
  });

  it("sends visitors without a session to the login page", async () => {
    jar.clear();
    expect(await redirectOf(speechVoices(model))).toBe("/login");
    expect(listVoices).not.toHaveBeenCalled();
  });
});

describe("voice samples", () => {
  const model = { platform: "local", modelId: "kokoro-82m" };

  it("has the model speak a line in the voice", async () => {
    vi.mocked(speakVoiceSample).mockResolvedValue({ audio_base64: "SUQz", duration_seconds: 3.5 });
    expect(await voiceSample(model, "af_heart")).toEqual({ audio: "SUQz" });
    expect(speakVoiceSample).toHaveBeenCalledWith("t1", "local", "kokoro-82m", "af_heart");
  });

  it.each([
    [new ApiError(500, "Internal Server Error"), "The voice couldn't be played. Try again in a moment."],
    [new ApiError(404, "local/kokoro-82m has no voice 'nobody'"), "Couldn't play the voice: local/kokoro-82m has no voice 'nobody'"],
    [new ApiError(400, "A voice sample needs a speech model, not text"), "A voice sample needs a speech model, not text"],
  ])("shows why the voice can't be played", async (error, message) => {
    vi.mocked(speakVoiceSample).mockRejectedValue(error);
    expect(await voiceSample(model, "nobody")).toEqual({ error: message });
  });

  it("sends visitors without a session to the login page", async () => {
    jar.clear();
    expect(await redirectOf(voiceSample(model, "af_heart"))).toBe("/login");
    expect(speakVoiceSample).not.toHaveBeenCalled();
  });
});
