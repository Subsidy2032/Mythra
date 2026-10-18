import { describe, expect, it } from "vitest";

import type { Voice } from "@/lib/api";
import {
  commonAspectRatios,
  FALLBACK_ASPECT_RATIOS,
  fromFormData,
  idFromName,
  MAX_DOCUMENT_CHARS,
  MAX_IMAGE_BYTES,
  MAX_TRACK_BYTES,
  MAX_VOICE_SAMPLE_BYTES,
  suggestionRequest,
  toFormData,
  validateProject,
  type EntryInput,
  type ProjectInput,
} from "@/lib/project-form";

const entry = (name: string, image: File | null = null): EntryInput => ({ name, description: `${name}, described`, image });

const PROJECT: ProjectInput = {
  title: "Night Signal",
  premise: "A lighthouse keeper receives messages from a ship that sank decades ago.",
  style: "Muted film look",
  aspectRatio: "16:9",
  characters: [],
  locations: [],
  props: [],
  tracks: [],
  documents: [],
  narratorVoice: "",
  narratorVoiceSample: null,
  narratorVoiceConsent: false,
  voicePlatform: "",
};

const file = (name: string, type: string, size = 10) => new File([new Uint8Array(size)], name, { type });

describe("form data", () => {
  it("round-trips the project, keeping the order of characters and locations and their images", () => {
    const portrait = file("mara.png", "image/png");
    const input = {
      ...PROJECT,
      characters: [entry("Mara Voss", portrait), entry("The Captain")],
      locations: [entry("The lighthouse")],
    };
    const result = fromFormData(toFormData(input));
    expect(result).toEqual({ ...input, characters: [entry("Mara Voss", expect.any(File)), entry("The Captain")] });
    expect(result.characters[0].image?.name).toBe("mara.png");
  });

  it("round-trips props, tracks and documents", () => {
    const input = {
      ...PROJECT,
      props: [
        { ...entry("Fizz can", file("can.png", "image/png")), mustMatch: true },
        { ...entry("Old lamp"), mustMatch: false },
      ],
      tracks: [{ name: "Jingle", description: "Upbeat", file: file("jingle.mp3", "audio/mpeg") }],
      documents: [{ name: "Brief", text: "Be bold.\nNever sarcastic." }],
    };
    const result = fromFormData(toFormData(input));
    expect(result).toEqual({
      ...input,
      props: [{ ...input.props[0], image: expect.any(File) }, input.props[1]],
      tracks: [{ ...input.tracks[0], file: expect.any(File) }],
    });
    expect(result.tracks[0].file?.name).toBe("jingle.mp3");
  });

  it("round-trips the voices of characters and the narrator, and their platform", () => {
    const input = {
      ...PROJECT,
      characters: [{ ...entry("Mara Voss"), voice: "deep" }, entry("The Captain")],
      locations: [entry("The lighthouse")],
      narratorVoice: "warm",
      voicePlatform: "mock",
    };
    expect(fromFormData(toFormData(input))).toEqual(input);
  });

  it("round-trips the recordings voices are cloned from, and the consent to clone them", () => {
    const input = {
      ...PROJECT,
      characters: [{ ...entry("Mara Voss"), voiceSample: file("mara.wav", "audio/wav"), voiceConsent: true }],
      narratorVoiceSample: file("narrator.mp3", "audio/mpeg"),
      narratorVoiceConsent: true,
    };
    const result = fromFormData(toFormData(input));
    expect(result).toEqual({
      ...input,
      characters: [{ ...input.characters[0], voiceSample: expect.any(File) }],
      narratorVoiceSample: expect.any(File),
    });
    expect([result.characters[0].voiceSample?.name, result.narratorVoiceSample?.name]).toEqual([
      "mara.wav",
      "narrator.mp3",
    ]);
  });

  it("turns the CRLF line breaks of multipart encoding back into LF", () => {
    const data = toFormData({ ...PROJECT, premise: "One.\nTwo." });
    data.set("premise", "One.\r\nTwo.");
    expect(fromFormData(data).premise).toBe("One.\nTwo.");
  });

  it("orders entries by number, not by the order fields arrive in", () => {
    const data = new FormData();
    for (const index of [10, 2]) {
      data.set(`character.${index}.name`, `Character ${index}`);
      data.set(`character.${index}.description`, "");
    }
    expect(fromFormData(data).characters.map((character) => character.name)).toEqual(["Character 2", "Character 10"]);
  });

  it("treats an empty file input as no image", () => {
    const data = toFormData({ ...PROJECT, characters: [entry("Mara")] });
    data.set("character.0.image", new File([], ""));
    expect(fromFormData(data).characters[0].image).toBeNull();
  });
});

describe("suggestion requests", () => {
  const input = {
    ...PROJECT,
    characters: [entry("Mara Voss", file("mara.png", "image/png"))],
    locations: [entry("The lighthouse")],
  };
  const draft = {
    title: "Night Signal",
    premise: PROJECT.premise,
    style: "Muted film look",
    aspect_ratio: "16:9",
    characters: [{ name: "Mara Voss", description: "Mara Voss, described", voice: "" }],
    locations: [{ name: "The lighthouse", description: "The lighthouse, described" }],
    props: [],
    documents: [],
    narrator_voice: "",
  };

  it("sends the form's text without images", () => {
    expect(suggestionRequest(input, "premise")).toEqual({ field: "premise", draft });
  });

  it("says which character or location the field belongs to", () => {
    expect(suggestionRequest(input, "image", { kind: "location", index: 0 })).toEqual({
      field: "image",
      draft,
      entry: { kind: "location", index: 0 },
    });
  });

  it("sends the voices chosen so far, and asks for the narrator's voice without an entry", () => {
    const voiced = { ...input, characters: [{ ...input.characters[0], voice: "deep" }], narratorVoice: "warm" };
    const request = suggestionRequest(voiced, "voice");
    expect(request.entry).toBeUndefined();
    expect(request.draft.characters).toEqual([
      { name: "Mara Voss", description: "Mara Voss, described", voice: "deep" },
    ]);
    expect(request.draft.narrator_voice).toBe("warm");
  });
});

describe("suggestion requests with props and documents", () => {
  it("sends whether props must match, and the documents' text", () => {
    const input = {
      ...PROJECT,
      props: [{ ...entry("Fizz can", file("can.png", "image/png")), mustMatch: true }],
      tracks: [{ name: "Jingle", description: "", file: file("j.mp3", "audio/mpeg") }],
      documents: [{ name: "Brief", text: "Be bold." }],
    };
    const { draft } = suggestionRequest(input, "description", { kind: "prop", index: 0 });
    expect(draft.props).toEqual([{ name: "Fizz can", description: "Fizz can, described", must_match: true }]);
    expect(draft.documents).toEqual([{ name: "Brief", text: "Be bold." }]);
  });
});

describe("validation", () => {
  it("accepts a complete project", () => {
    expect(validateProject({ ...PROJECT, characters: [entry("Mara", file("m.jpg", "image/jpeg"))] })).toBeNull();
  });

  it.each([
    [{ title: "  " }, "Give the project a title"],
    [{ title: "לילה" }, "The title needs at least one Latin letter or digit, to make the project's ID"],
    [{ premise: "" }, "Describe the premise"],
    [{ aspectRatio: "wide" }, "Choose an aspect ratio"],
    [{ characters: [entry(" ")] }, "Character 1 needs a name"],
    [{ locations: [entry("Harbour"), entry("?!")] }, "Location 2's name needs at least one Latin letter or digit"],
  ])("refuses %o", (change, message) => {
    expect(validateProject({ ...PROJECT, ...change })).toBe(message);
  });

  it("refuses names the API would turn into the same ID", () => {
    expect(validateProject({ ...PROJECT, characters: [entry("Anna Lee"), entry("anna-lee!")] })).toBe(
      'Characters "Anna Lee" and "anna-lee!" are too alike: give them different names',
    );
    // A character and a location may share a name.
    expect(validateProject({ ...PROJECT, characters: [entry("Harbour")], locations: [entry("Harbour")] })).toBeNull();
  });

  it("refuses images that aren't PNG, JPEG or WebP, or are too large", () => {
    expect(validateProject({ ...PROJECT, characters: [entry("Mara", file("m.gif", "image/gif"))] })).toBe(
      "m.gif isn't a PNG, JPEG or WebP image",
    );
    const large = file("big.png", "image/png", MAX_IMAGE_BYTES + 1);
    expect(validateProject({ ...PROJECT, characters: [entry("Mara", large)] })).toBe("big.png is larger than 10 MB");
  });

  it("needs a photo of props that must match", () => {
    const can = { ...entry("Fizz can"), mustMatch: true };
    expect(validateProject({ ...PROJECT, props: [can] })).toBe(
      '"Fizz can" must match exactly, so it needs an image of the real thing',
    );
    expect(validateProject({ ...PROJECT, props: [{ ...can, image: file("c.png", "image/png") }] })).toBeNull();
    expect(validateProject({ ...PROJECT, props: [{ ...can, mustMatch: false }] })).toBeNull();
  });

  const track = (name: string, audio: File | null) => ({ name, description: "", file: audio });

  it.each([
    [track("Jingle", null), 'Choose the audio file of track "Jingle"'],
    [track("Jingle", file("j.txt", "text/plain")), "j.txt isn't an MP3, WAV, M4A, Ogg or FLAC file"],
    [track("Jingle", file("j.mp3", "audio/mpeg", MAX_TRACK_BYTES + 1)), "j.mp3 is larger than 30 MB"],
    [track("", file("j.mp3", "audio/mpeg")), "Track 1 needs a name"],
  ])("refuses tracks %#", (refused, message) => {
    expect(validateProject({ ...PROJECT, tracks: [refused] })).toBe(message);
  });

  it("accepts audio by its extension, whatever type the browser gives it", () => {
    const tracks = [{ name: "Jingle", description: "", file: file("J.M4A", "") }];
    expect(validateProject({ ...PROJECT, tracks })).toBeNull();
  });

  it.each([
    [[{ name: "Brief", text: "  " }], 'Document "Brief" is empty'],
    [[{ name: "Brief", text: "x".repeat(MAX_DOCUMENT_CHARS + 1) }], 'Document "Brief" is longer than 20000 characters'],
    [
      Array.from({ length: 4 }, (_, index) => ({ name: `Part ${index}`, text: "x".repeat(MAX_DOCUMENT_CHARS) })),
      "The documents add up to more than 60000 characters",
    ],
    [
      [
        { name: "Brief", text: "a" },
        { name: "brief!", text: "b" },
      ],
      'Documents "Brief" and "brief!" are too alike: give them different names',
    ],
  ])("refuses documents %#", (documents, message) => {
    expect(validateProject({ ...PROJECT, documents })).toBe(message);
  });

  it("refuses more than 50 MB of images in all", () => {
    const characters = Array.from({ length: 6 }, (_, index) =>
      entry(`Character ${index}`, file(`${index}.png`, "image/png", MAX_IMAGE_BYTES)),
    );
    expect(validateProject({ ...PROJECT, characters })).toBe("The images add up to more than 50 MB");
  });
});

describe("voice validation", () => {
  const voice = (id: string, isDefault = false): Voice => ({
    id,
    name: id,
    description: "",
    sample_url: null,
    is_default: isDefault,
  });
  const withDefault = [voice("default", true), voice("deep")];
  const withoutDefault = [voice("deep"), voice("warm")];
  const mara = (chosen?: string) => ({ ...entry("Mara"), ...(chosen !== undefined && { voice: chosen }) });

  it("leaves speakers to the default voice when there is one", () => {
    expect(validateProject({ ...PROJECT, characters: [mara()] }, withDefault)).toBeNull();
    expect(validateProject({ ...PROJECT, characters: [mara("")] }, withDefault)).toBeNull();
    const chosen = { ...PROJECT, characters: [mara("deep")], narratorVoice: "default" };
    expect(validateProject(chosen, withDefault)).toBeNull();
  });

  it("needs a voice for every speaker when there's no default voice", () => {
    expect(validateProject({ ...PROJECT, characters: [mara()] }, withoutDefault)).toBe("Choose a voice for Mara");
    expect(validateProject({ ...PROJECT, characters: [mara("warm")] }, withoutDefault)).toBe(
      "Choose a voice for the narrator",
    );
    const chosen = { ...PROJECT, characters: [mara("warm")], narratorVoice: "deep" };
    expect(validateProject(chosen, withoutDefault)).toBeNull();
  });

  it("refuses voices that aren't offered", () => {
    expect(validateProject({ ...PROJECT, characters: [mara("hush")] }, withDefault)).toBe("Choose a voice for Mara");
    expect(validateProject({ ...PROJECT, narratorVoice: "hush" }, withDefault)).toBe(
      "Choose a voice for the narrator",
    );
  });

  const recording = (name = "mara.wav", size = 10) => file(name, "audio/wav", size);

  it("takes a recording instead of a voice, with permission to clone it", () => {
    const cloned = { ...mara(), voiceSample: recording(), voiceConsent: true };
    expect(validateProject({ ...PROJECT, characters: [cloned], narratorVoice: "deep" }, withoutDefault)).toBeNull();
    expect(validateProject({ ...PROJECT, characters: [{ ...cloned, voiceConsent: false }] })).toBe(
      "Confirm that you have permission to clone the voice of Mara",
    );
    expect(validateProject({ ...PROJECT, narratorVoiceSample: recording("n.wav") })).toBe(
      "Confirm that you have permission to clone the voice of the narrator",
    );
  });

  it("refuses recordings that aren't audio or are too large", () => {
    const sample = (narratorVoiceSample: File) => ({ ...PROJECT, narratorVoiceSample, narratorVoiceConsent: true });
    expect(validateProject(sample(file("n.txt", "text/plain")))).toBe("n.txt isn't an MP3, WAV, M4A, Ogg or FLAC file");
    expect(validateProject(sample(recording("n.wav", MAX_VOICE_SAMPLE_BYTES + 1)))).toBe("n.wav is larger than 10 MB");
    const characters = Array.from({ length: 3 }, (_, index) => ({
      ...entry(`Character ${index}`),
      voiceSample: recording(`${index}.wav`, MAX_VOICE_SAMPLE_BYTES),
      voiceConsent: true,
    }));
    expect(validateProject({ ...sample(recording()), characters })).toBe(
      "The voice recordings add up to more than 30 MB",
    );
  });

  it("doesn't check voices when none are offered", () => {
    expect(validateProject({ ...PROJECT, characters: [mara("anything")] })).toBeNull();
    expect(validateProject({ ...PROJECT, characters: [mara()] }, [])).toBeNull();
  });
});

describe("IDs and aspect ratios", () => {
  it("makes IDs like the API", () => {
    expect(idFromName("  Mara  Voss! ", "_")).toBe("mara_voss");
    expect(idFromName("Night Signal 2", "-")).toBe("night-signal-2");
    expect(idFromName("Zoë", "_")).toBe("zo");
    expect(idFromName("!!!", "_")).toBe("");
  });

  it("offers the ratios both default models can make, in the video model's order", () => {
    expect(commonAspectRatios(["1:1", "16:9", "4:3"], ["16:9", "9:16", "1:1"])).toEqual(["16:9", "1:1"]);
    expect(commonAspectRatios([], ["16:9"])).toEqual(FALLBACK_ASPECT_RATIOS);
  });
});
