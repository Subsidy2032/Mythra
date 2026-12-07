import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, listVoices, speakVoiceSample, suggest } from "@/lib/api";
import { suggestionRequest, type ProjectInput } from "@/lib/project-form";
import { SESSION_COOKIE } from "@/lib/session-cookie";
import { imageFile, isPng } from "@/test/images";
import { jar, redirectOf } from "@/test/next";

import { speechVoices, suggestField, voiceSample } from "./actions";

vi.mock("next/headers", async () => (await import("@/test/next")).headersMock);
vi.mock(
  "next/navigation",
  async () => (await import("@/test/next")).navigationMock,
);
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  listVoices: vi.fn(),
  speakVoiceSample: vi.fn(),
  suggest: vi.fn(),
}));

const PROJECT: ProjectInput = {
  title: "Night Signal",
  premise: "A keeper hears from a sunken ship.",
  style: "",
  aspectRatio: "9:16",
  loudness: "web",
  characters: [],
  locations: [],
  props: [],
  tracks: [],
  documents: [],
  narratorVoice: "",
  narratorVoiceSample: null,
  narratorVoiceConsent: false,
  models: { speech: { platform: "mock", modelId: "mock-speech" } },
  seeds: {},
  workflow: "film",
  workflowChoices: {},
};

beforeEach(() => {
  vi.resetAllMocks();
  jar.clear();
  jar.set(SESSION_COOKIE, "t1");
});

describe("suggestions", () => {
  const request = suggestionRequest(PROJECT, "title");
  const suggestion = {
    field: "title" as const,
    text: null,
    image_base64: null,
  };

  it("asks the API with the session's token and returns the text", async () => {
    vi.mocked(suggest).mockResolvedValue({
      ...suggestion,
      text: "The Last Light",
    });
    expect(await suggestField(request)).toEqual({ text: "The Last Light" });
    expect(suggest).toHaveBeenCalledWith("t1", request);
  });

  it("returns the seed a suggestion was made with", async () => {
    vi.mocked(suggest).mockResolvedValue({
      ...suggestion,
      text: "The Last Light",
      seed: 42,
    });
    expect(await suggestField({ ...request, seed: 42 })).toEqual({
      text: "The Last Light",
      seed: 42,
    });
    expect(suggest).toHaveBeenCalledWith("t1", { ...request, seed: 42 });
    const jpeg = new Uint8Array(
      await (await imageFile("s.jpg", "jpeg")).arrayBuffer(),
    );
    vi.mocked(suggest).mockResolvedValue({
      ...suggestion,
      image_base64: Buffer.from(jpeg).toString("base64"),
      seed: 7,
    });
    expect(await suggestField(request)).toEqual({
      image: expect.any(String),
      seed: 7,
    });
  });

  it("returns a suggested voice with its ID", async () => {
    const voice = {
      id: "deep",
      name: "Deep",
      description: "Low",
      sample_url: null,
    };
    vi.mocked(suggest).mockResolvedValue({
      ...suggestion,
      field: "voice",
      text: "deep",
      voice,
    });
    expect(await suggestField(suggestionRequest(PROJECT, "voice"))).toEqual({
      text: "deep",
      voice,
    });
  });

  it("returns images as PNG, whatever format the model made", async () => {
    const jpeg = new Uint8Array(
      await (await imageFile("s.jpg", "jpeg")).arrayBuffer(),
    );
    vi.mocked(suggest).mockResolvedValue({
      ...suggestion,
      image_base64: Buffer.from(jpeg).toString("base64"),
    });
    const result = await suggestField(
      suggestionRequest(PROJECT, "image", {
        entry: { kind: "character", index: 0 },
      }),
    );
    expect(result).toEqual({ image: expect.any(String) });
    expect(
      isPng(Buffer.from((result as { image: string }).image, "base64")),
    ).toBe(true);
  });

  it("returns generated audio as it is, with its format", async () => {
    const audio = Buffer.from("ID3 audio").toString("base64");
    const generated = {
      ...suggestion,
      field: "audio" as const,
      audio_base64: audio,
      audio_extension: ".wav",
    };
    vi.mocked(suggest).mockResolvedValue(generated);
    expect(await suggestField(request)).toEqual({ audio, extension: ".wav" });
  });

  it("says so when the suggested image can't be read", async () => {
    vi.mocked(suggest).mockResolvedValue({
      ...suggestion,
      image_base64: Buffer.from("nope").toString("base64"),
    });
    expect(await suggestField(request)).toEqual({
      error: "The suggested image can't be read",
    });
  });

  it.each([
    [
      new ApiError(409, "The model's suggestion is empty"),
      "The model's suggestion is empty",
    ],
    [
      new ApiError(500, "Internal Server Error"),
      "The model couldn't make a suggestion. Try again in a moment.",
    ],
    // A provider that couldn't make it: the API says what to do.
    [
      new ApiError(502, "Kling is busy. Try again in a few minutes.", {
        kind: "busy",
      }),
      "Kling is busy. Try again in a few minutes.",
    ],
    // A page from before the API changed.
    [
      new ApiError(422, "Unprocessable Content", {
        ref: "ab12cd",
        outdated: true,
      }),
      "Mythra has been updated since this page was opened, so it can't save from it. Reload the page and try again.",
    ],
    [
      new ApiError(422, "Unprocessable Content", {
        ref: "ab12cd",
        outdated: false,
      }),
      "Mythra couldn't take what this page sent (ref ab12cd). This is a problem in Mythra, not in what you entered.",
    ],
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
    const voices = [
      {
        id: "deep",
        name: "Deep",
        description: "",
        sample_url: null,
        is_default: false,
      },
    ];
    vi.mocked(listVoices).mockResolvedValue(voices);
    expect(await speechVoices(model)).toEqual({ voices });
    expect(listVoices).toHaveBeenCalledWith("t1", "mock", "mock-speech");
  });

  it.each([
    [
      new ApiError(500, "Internal Server Error"),
      "The voices couldn't be listed. Try again in a moment.",
    ],
    [
      new ApiError(404, "mock has no model 'x'"),
      "Couldn't list the voices: mock has no model 'x'",
    ],
    [
      new ApiError(400, "It isn't a speech model, so it has no voices"),
      "It isn't a speech model, so it has no voices",
    ],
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
    vi.mocked(speakVoiceSample).mockResolvedValue({
      audio_base64: "SUQz",
      duration_seconds: 3.5,
    });
    expect(await voiceSample(model, "af_heart")).toEqual({ audio: "SUQz" });
    expect(speakVoiceSample).toHaveBeenCalledWith(
      "t1",
      "local",
      "kokoro-82m",
      "af_heart",
    );
  });

  it.each([
    [
      new ApiError(500, "Internal Server Error"),
      "The voice couldn't be played. Try again in a moment.",
    ],
    [
      new ApiError(404, "local/kokoro-82m has no voice 'nobody'"),
      "Couldn't play the voice: local/kokoro-82m has no voice 'nobody'",
    ],
    [
      new ApiError(400, "A voice sample needs a speech model, not text"),
      "A voice sample needs a speech model, not text",
    ],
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
