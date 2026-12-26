import { describe, expect, it } from "vitest";

import type { Model } from "@/lib/api";
import {
  changedSeeds,
  changedStepModels,
  chosenModel,
  commonAspectRatios,
  defaultModelNote,
  FALLBACK_ASPECT_RATIOS,
  formChanged,
  fromFormData,
  initialModels,
  initialSeeds,
  isSeed,
  MAX_IMAGE_BYTES,
  modelKey,
  modelRef,
  modelsByType,
  nameWords,
  randomSeed,
  suggestionRequest,
  toFormData,
  validateProject,
  type EntryInput,
  type ProjectInput,
  type TrackInput,
} from "@/lib/project-form";
import { apiModel } from "@/test/models";
import { RULES } from "@/test/rules";

const entry = (name: string, image: File | null = null): EntryInput => ({ name, description: `${name}, described`, image });
const track = (name: string, audio: File | null, change: Partial<TrackInput> = {}): TrackInput => ({
  name,
  description: "",
  kind: "music",
  owner: null,
  seconds: 30,
  file: audio,
  ...change,
});

const PROJECT: ProjectInput = {
  title: "Night Signal",
  premise: "A lighthouse keeper receives messages from a ship that sank decades ago.",
  style: "Muted film look",
  aspectRatio: "16:9",
  loudness: "web",
  characters: [],
  locations: [],
  props: [],
  tracks: [],
  documents: [],
  rules: [],
  narratorVoice: "",
  narratorVoiceSample: null,
  narratorVoiceConsent: false,
  models: {},
  seeds: {},
  workflow: "film",
  workflowChoices: {},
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

  it("round-trips the models' seeds and entries' own, but not a must-match prop's", () => {
    const input = {
      ...PROJECT,
      seeds: { image: 7, text: 0 },
      characters: [{ ...entry("Mara Voss"), seed: 8 }, entry("The Captain")],
      props: [{ ...entry("Fizz can"), mustMatch: true, seed: 9 }],
    };
    const result = fromFormData(toFormData(input));
    expect(result.seeds).toEqual({ image: 7, text: 0 });
    expect(result.characters.map((character) => character.seed)).toEqual([8, undefined]);
    expect(result.props[0].seed).toBeUndefined();
  });

  it("round-trips props, tracks, documents and rules", () => {
    const input = {
      ...PROJECT,
      props: [
        { ...entry("Fizz can", file("can.png", "image/png")), mustMatch: true },
        { ...entry("Old lamp"), mustMatch: false },
      ],
      tracks: [
        track("Jingle", file("jingle.mp3", "audio/mpeg"), { description: "Upbeat" }),
        track("Whisper", file("w.wav", "audio/wav"), { kind: "effect", owner: { kind: "prop", index: 1 }, seconds: 2 }),
      ],
      documents: [{ name: "Brief", text: "Be bold.\nNever sarcastic." }],
      rules: ["Mara sits at the head of the table.\nThe keeper on her left.", "Nobody smiles."],
    };
    const result = fromFormData(toFormData(input));
    expect(result).toEqual({
      ...input,
      props: [{ ...input.props[0], image: expect.any(File) }, input.props[1]],
      tracks: [
        { ...input.tracks[0], file: expect.any(File) },
        { ...input.tracks[1], file: expect.any(File) },
      ],
    });
    expect(result.tracks[0].file?.name).toBe("jingle.mp3");
  });

  it("round-trips the voices of characters and the narrator", () => {
    const input = {
      ...PROJECT,
      characters: [{ ...entry("Mara Voss"), voice: "deep" }, entry("The Captain")],
      locations: [entry("The lighthouse")],
      narratorVoice: "warm",
    };
    expect(fromFormData(toFormData(input))).toEqual(input);
  });

  it("round-trips the models chosen, by type, even with slashes in their IDs", () => {
    const input = {
      ...PROJECT,
      models: { speech: { platform: "mock", modelId: "mock-speech" }, video: { platform: "fal", modelId: "veo/4" } },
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

  it("round-trips extra images, with or without a file", () => {
    const input = {
      ...PROJECT,
      props: [
        {
          ...entry("Fizz can"),
          mustMatch: false,
          extraImages: [
            { label: "Open can", image: file("open.png", "image/png") },
            { label: "Back", description: "The can's back,\nwith its barcode", image: null },
          ],
        },
      ],
    };
    const result = fromFormData(toFormData(input));
    expect(result.props[0].extraImages).toEqual([
      { label: "Open can", image: expect.any(File) },
      { label: "Back", description: "The can's back,\nwith its barcode", image: null },
    ]);
    expect(result.props[0].extraImages?.[0].image?.name).toBe("open.png");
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

describe("form data of a project being edited", () => {
  it("keeps saved items' IDs, and which saved images there are", async () => {
    const input: ProjectInput = {
      ...PROJECT,
      characters: [
        {
          ...{ id: "mara", name: "Mara", description: "", image: null, hasImage: true },
          extraImages: [
            { id: "side", label: "Side", image: null, hasImage: true },
            { label: "Back", image: null },
          ],
        },
        entry("The Captain"),
      ],
      tracks: [track("Theme", null, { id: "theme" })],
      documents: [{ id: "brief", name: "Brief", text: "Quiet." }, { name: "Notes", text: "More." }],
    };
    expect(fromFormData(toFormData(input))).toEqual(input);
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
    tracks: [],
    documents: [],
    narrator_voice: "",
  };

  it("sends the form's text without images", () => {
    expect(suggestionRequest(input, "premise")).toEqual({
      ...{ field: "premise", draft, models: {} },
      // Whose voices a voice is chosen from.
      ...{ workflow: "film", workflow_choices: {} },
    });
  });

  it("says which character or location the field belongs to", () => {
    expect(suggestionRequest(input, "image", { entry: { kind: "location", index: 0 } })).toEqual({
      field: "image",
      draft,
      entry: { kind: "location", index: 0 },
      models: {},
      ...{ workflow: "film", workflow_choices: {} },
    });
  });

  it("sends the models chosen, as the API names their fields", () => {
    const chosen = { ...input, models: { text: { platform: "kit", modelId: "kit-text" } } };
    expect(suggestionRequest(chosen, "title").models).toEqual({ text: { platform: "kit", model_id: "kit-text" } });
  });

  it("sends what an extra image shows when suggesting it", () => {
    const mara = { kind: "character", index: 0 } as const;
    const side = suggestionRequest(input, "image", { entry: mara, image: { label: " Side view " } });
    expect(side.image_label).toBe("Side view");
    expect(side).not.toHaveProperty("image_description");
    const hooded = { label: "Hooded", description: " Mara, hood up " };
    expect(suggestionRequest(input, "image", { entry: mara, image: hooded })).toMatchObject({
      image_label: "Hooded",
      image_description: "Mara, hood up",
    });
    expect(suggestionRequest(input, "image", { entry: mara })).not.toHaveProperty("image_label");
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
      tracks: [track("Jingle", file("j.mp3", "audio/mpeg"))],
      documents: [{ name: "Brief", text: "Be bold." }],
    };
    const { draft } = suggestionRequest(input, "description", { entry: { kind: "prop", index: 0 } });
    expect(draft.props).toEqual([{ name: "Fizz can", description: "Fizz can, described", must_match: true }]);
    expect(draft.documents).toEqual([{ name: "Brief", text: "Be bold." }]);
  });

  it("sends the tracks without their files, and which one a track's suggestion is for", () => {
    const surf = track("Surf", file("s.mp3", "audio/mpeg"), {
      kind: "ambience",
      owner: { kind: "location", index: 0 },
      seconds: 8,
    });
    const input = { ...PROJECT, locations: [entry("The lighthouse")], tracks: [track("Theme", null), surf] };
    const request = suggestionRequest(input, "audio", { track: 1 });
    expect(request.track).toBe(1);
    expect(request.draft.tracks).toEqual([
      { name: "Theme", description: "", kind: "music", owner: null, seconds: 30 },
      { name: "Surf", description: "", kind: "ambience", owner: { kind: "location", index: 0 }, seconds: 8 },
    ]);
    expect(suggestionRequest(input, "title")).not.toHaveProperty("track");
  });
});

describe("validation", () => {
  it("accepts a complete project", () => {
    expect(validateProject({ ...PROJECT, characters: [entry("Mara", file("m.jpg", "image/jpeg"))] }, RULES)).toBeNull();
  });

  it.each([
    [{ title: "  " }, "Give the project a title"],
    [{ title: "?!" }, "The title needs at least one letter or digit"],
    [{ premise: "" }, "Describe the premise"],
    [{ aspectRatio: "wide" }, "Choose an aspect ratio"],
    [{ loudness: "loud" }, "Choose where it will play"],
    [{ characters: [entry(" ")] }, "Character 1 needs a name"],
    [{ locations: [entry("Harbour"), entry("?!")] }, "Location 2's name needs at least one letter or digit"],
  ])("refuses %o", (change, message) => {
    expect(validateProject({ ...PROJECT, ...change }, RULES)).toBe(message);
  });

  it("refuses rules the API would: empty, too long, given twice or too many", () => {
    const rules = (...each: string[]) => validateProject({ ...PROJECT, rules: each }, RULES);
    expect(rules(" Nobody smiles. ", "Mara sits at the head.")).toBeNull();
    expect(rules("Nobody smiles.", "  ")).toBe("Rule 2 is empty");
    expect(rules("x".repeat(RULES.max_rule_chars + 1))).toBe(`Rule 1 is longer than ${RULES.max_rule_chars} characters`);
    expect(rules("Nobody smiles.", " Nobody smiles.")).toBe("Rule 2 is the same as rule 1");
    const many = Array.from({ length: RULES.max_rules + 1 }, (_, index) => `Rule ${index}`);
    expect(rules(...many)).toBe(`A project can have at most ${RULES.max_rules} rules`);
  });

  it("accepts a title, names and labels in any script", () => {
    const dana = { ...entry("דנה"), extraImages: [{ label: "מהצד", image: null }] };
    const change = { title: "לילה", characters: [dana, entry("יוסי")], locations: [entry("東京")] };
    expect(validateProject({ ...PROJECT, ...change }, RULES)).toBeNull();
  });

  it("refuses names that are the same but for case, spaces and punctuation", () => {
    expect(validateProject({ ...PROJECT, characters: [entry("Anna Lee"), entry("anna-lee!")] }, RULES)).toBe(
      'Characters "Anna Lee" and "anna-lee!" are too alike: give them different names',
    );
    // The second was copied with an invisible mark of its direction.
    expect(validateProject({ ...PROJECT, characters: [entry("דנה"), entry("דנה\u200f")] }, RULES)).toBe(
      'Characters "דנה" and "דנה\u200f" are too alike: give them different names',
    );
    // A character and a location may share a name.
    expect(validateProject({ ...PROJECT, characters: [entry("Harbour")], locations: [entry("Harbour")] }, RULES)).toBeNull();
  });

  it("refuses images that aren't PNG, JPEG or WebP, or are too large", () => {
    expect(validateProject({ ...PROJECT, characters: [entry("Mara", file("m.gif", "image/gif"))] }, RULES)).toBe(
      "m.gif isn't a PNG, JPEG or WebP image",
    );
    const large = file("big.png", "image/png", MAX_IMAGE_BYTES + 1);
    expect(validateProject({ ...PROJECT, characters: [entry("Mara", large)] }, RULES)).toBe("big.png is larger than 10 MB");
  });

  const extras = (...labels: (string | [string, File])[]) =>
    labels.map((label) => (typeof label === "string" ? { label, image: null } : { label: label[0], image: label[1] }));

  it("needs a label for every extra image, each different and not the main image's", () => {
    const mara = (extraImages: { label: string; image: File | null }[]) => ({ ...entry("Mara"), extraImages });
    expect(validateProject({ ...PROJECT, characters: [mara(extras("Side view", "Back"))] }, RULES)).toBeNull();
    expect(validateProject({ ...PROJECT, characters: [mara(extras("Side view", " "))] }, RULES)).toBe(
      'Image 3 of "Mara" needs a label saying what it shows',
    );
    expect(validateProject({ ...PROJECT, characters: [mara(extras("Side view", "side-view!"))] }, RULES)).toBe(
      '"Mara" has more than one image called "side-view!": give them different labels',
    );
    expect(validateProject({ ...PROJECT, characters: [mara(extras("Main"))] }, RULES)).toBe(
      '"Mara" has more than one image called "Main": give them different labels',
    );
    expect(validateProject({ ...PROJECT, characters: [mara(extras("?!"))] }, RULES)).toBe(
      'The label of image 2 of "Mara" needs at least one letter or digit',
    );
    expect(validateProject({ ...PROJECT, characters: [mara(extras(["Side", file("s.gif", "image/gif")]))] }, RULES)).toBe(
      "s.gif isn't a PNG, JPEG or WebP image",
    );
  });

  it("needs photos of every image of a prop that must match, and counts extra images in the total", () => {
    const can = { ...entry("Fizz can", file("c.png", "image/png")), mustMatch: true, extraImages: extras("Open") };
    expect(validateProject({ ...PROJECT, props: [can] }, RULES)).toBe(
      '"Fizz can" must match exactly, so its image "Open" needs a photo of the real thing',
    );
    const big = (name: string) => file(name, "image/png", MAX_IMAGE_BYTES);
    const views = [2, 3, 4, 5, 6].map((n): [string, File] => [`View ${n}`, big(`${n}.png`)]);
    const heavy = { ...entry("Mara", big("1.png")), extraImages: extras(...views) };
    expect(validateProject({ ...PROJECT, characters: [heavy] }, RULES)).toBe("The images add up to more than 50 MB");
  });

  it("needs a photo of props that must match", () => {
    const can = { ...entry("Fizz can"), mustMatch: true };
    expect(validateProject({ ...PROJECT, props: [can] }, RULES)).toBe(
      '"Fizz can" must match exactly, so it needs an image of the real thing',
    );
    expect(validateProject({ ...PROJECT, props: [{ ...can, image: file("c.png", "image/png") }] }, RULES)).toBeNull();
    expect(validateProject({ ...PROJECT, props: [{ ...can, mustMatch: false }] }, RULES)).toBeNull();
  });

  it.each([
    [track("Jingle", null), 'Upload or generate the audio of track "Jingle"'],
    [track("Jingle", file("j.mp3", "audio/mpeg"), { kind: "noise" as TrackInput["kind"] }),
      'Choose whether track "Jingle" is music, a sound effect or ambience'],
    [track("Jingle", file("j.mp3", "audio/mpeg"), { owner: { kind: "character", index: 0 } }),
      'Track "Jingle" belongs to a character that isn\'t in the project'],
    [track("Jingle", file("j.txt", "text/plain")), "j.txt isn't MP3, WAV, M4A, OGG, OPUS or FLAC audio"],
    [track("Jingle", file("j.mp3", "audio/mpeg", RULES.max_track_bytes + 1)), "j.mp3 is larger than 30 MB"],
    [track("", file("j.mp3", "audio/mpeg")), "Track 1 needs a name"],
  ])("refuses tracks %#", (refused, message) => {
    expect(validateProject({ ...PROJECT, tracks: [refused] }, RULES)).toBe(message);
  });

  it("accepts audio by its extension, whatever type the browser gives it", () => {
    const tracks = [track("Jingle", file("J.M4A", ""))];
    expect(validateProject({ ...PROJECT, tracks }, RULES)).toBeNull();
  });

  it.each([
    [[{ name: "Brief", text: "  " }], 'Document "Brief" is empty'],
    [[{ name: "Brief", text: "x".repeat(RULES.max_document_chars + 1) }], 'Document "Brief" is longer than 20000 characters'],
    [
      Array.from({ length: 4 }, (_, index) => ({ name: `Part ${index}`, text: "x".repeat(RULES.max_document_chars) })),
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
    expect(validateProject({ ...PROJECT, documents }, RULES)).toBe(message);
  });

  it("refuses more than 50 MB of images in all", () => {
    const characters = Array.from({ length: 6 }, (_, index) =>
      entry(`Character ${index}`, file(`${index}.png`, "image/png", MAX_IMAGE_BYTES)),
    );
    expect(validateProject({ ...PROJECT, characters }, RULES)).toBe("The images add up to more than 50 MB");
  });
});

describe("validation of a project being edited", () => {
  it("takes a saved image for a must-match prop, and a saved track's audio", () => {
    const can = { ...entry("Fizz can"), mustMatch: true, id: "can", hasImage: true };
    const theme = track("Theme", null, { id: "theme" });
    expect(validateProject({ ...PROJECT, props: [can], tracks: [theme] }, RULES)).toBeNull();
    const side = { label: "Side", image: null, id: "side", hasImage: true };
    expect(validateProject({ ...PROJECT, props: [{ ...can, extraImages: [side] }] }, RULES)).toBeNull();
    expect(validateProject({ ...PROJECT, props: [{ ...can, hasImage: false }] }, RULES)).toBe(
      '"Fizz can" must match exactly, so it needs an image of the real thing',
    );
  });
});

describe("voice validation", () => {
  const required = { voiceRequired: true };
  const mara = (chosen?: string) => ({ ...entry("Mara"), ...(chosen !== undefined && { voice: chosen }) });

  it("leaves speakers to the default voice when the platform has one", () => {
    expect(validateProject({ ...PROJECT, characters: [mara()] }, RULES)).toBeNull();
    expect(validateProject({ ...PROJECT, characters: [mara("")] }, RULES, { voiceRequired: false })).toBeNull();
  });

  it("needs a voice for every speaker when the platform has no default voice", () => {
    expect(validateProject({ ...PROJECT, characters: [mara()] }, RULES, required)).toBe("Choose a voice for Mara");
    expect(validateProject({ ...PROJECT, characters: [mara("warm")] }, RULES, required)).toBe("Choose a voice for the narrator");
    expect(validateProject({ ...PROJECT, characters: [mara("warm")], narratorVoice: "deep" }, RULES, required)).toBeNull();
  });

  const recording = (name = "mara.wav", size = 10) => file(name, "audio/wav", size);

  it("takes a recording instead of a voice, with permission to clone it", () => {
    const cloned = { ...mara(), voiceSample: recording(), voiceConsent: true };
    expect(validateProject({ ...PROJECT, characters: [cloned], narratorVoice: "deep" }, RULES, required)).toBeNull();
    expect(validateProject({ ...PROJECT, characters: [{ ...cloned, voiceConsent: false }] }, RULES)).toBe(
      "Confirm that you have permission to clone the voice of Mara",
    );
    expect(validateProject({ ...PROJECT, narratorVoiceSample: recording("n.wav") }, RULES)).toBe(
      "Confirm that you have permission to clone the voice of the narrator",
    );
  });

  it("refuses recordings that aren't audio or are too large", () => {
    const sample = (narratorVoiceSample: File) => ({ ...PROJECT, narratorVoiceSample, narratorVoiceConsent: true });
    expect(validateProject(sample(file("n.txt", "text/plain")), RULES)).toBe("n.txt isn't MP3, WAV, M4A, OGG, OPUS or FLAC audio");
    expect(validateProject(sample(recording("n.wav", RULES.max_voice_sample_bytes + 1)), RULES)).toBe("n.wav is larger than 10 MB");
    const characters = Array.from({ length: 3 }, (_, index) => ({
      ...entry(`Character ${index}`),
      voiceSample: recording(`${index}.wav`, RULES.max_voice_sample_bytes),
      voiceConsent: true,
    }));
    expect(validateProject({ ...sample(recording()), characters }, RULES)).toBe(
      "The voice recordings add up to more than 30 MB",
    );
  });
});

describe("a saved project's models", () => {
  const STEPS = { script: "text", reference_image: "image", keyframe: "image", voice: "speech" };
  const old = { platform: "fake", model_id: "old" };

  it("are the models its steps use, by type", () => {
    const choices = { script: { platform: "fake", model_id: "writer" }, reference_image: old, keyframe: old };
    expect(modelsByType(choices, STEPS)).toEqual({
      text: { platform: "fake", modelId: "writer" },
      image: { platform: "fake", modelId: "old" },
    });
  });

  const image = (modelId: string) => ({ image: { platform: "fake", modelId } });
  const canRun = [apiModel({ type: "image", id: "old" }), apiModel({ type: "image", id: "new" })];

  it("change on each step of a type that uses another", () => {
    // The keyframe step already uses the new model; voice has none chosen, so it stays.
    const choices = { reference_image: old, keyframe: { platform: "fake", model_id: "new" } };
    expect(changedStepModels(choices, STEPS, image("new"), canRun)).toEqual([
      ["reference_image", { platform: "fake", model_id: "new" }],
    ]);
    // A step without a choice of its own, such as one added since the project was made, is given the type's too.
    expect(changedStepModels(choices, { ...STEPS, plate: "image" }, image("old"), canRun)).toEqual([
      ["keyframe", { platform: "fake", model_id: "old" }],
      ["plate", { platform: "fake", model_id: "old" }],
    ]);
  });

  it("stay as they are when the project's own model can't run now, and nobody chose another", () => {
    const steps = { ...STEPS, plate: "image" };
    const choices = { reference_image: old, keyframe: { platform: "fake", model_id: "new" } };
    const why = { unavailable: "Not installed on this server", unavailable_kind: "not_installed" as const };
    const oldCant = [apiModel({ type: "image", id: "old", ...why }), canRun[1]];
    expect(changedStepModels(choices, steps, image("old"), oldCant)).toEqual([]);
    expect(changedStepModels(choices, steps, image("new"), oldCant).map(([step]) => step)).toEqual([
      "reference_image",
      "plate",
    ]);
    // One chosen here that can't run any more is still sent, for the API to say why.
    const newCant = [canRun[0], apiModel({ type: "image", id: "new", ...why })];
    expect(changedStepModels({ reference_image: old }, { reference_image: "image" }, image("new"), newCant)).toEqual([
      ["reference_image", { platform: "fake", model_id: "new" }],
    ]);
  });
});

describe("models", () => {
  const model = (type: string, id: string, isDefault = false): Model => apiModel({ type, id, is_default: isDefault });
  const models = [model("image", "small"), model("image", "large", true), model("video", "clip"), model("text", "a")];

  it("starts each type with its default model, or else the first one offered", () => {
    expect(initialModels(models, RULES.model_types)).toEqual({
      image: { platform: "fake", modelId: "large" },
      video: { platform: "fake", modelId: "clip" },
      text: { platform: "fake", modelId: "a" },
    });
  });

  const keyless = {
    unavailable: "Kling's API key isn't set. Add it in Settings to use its models.",
    unavailable_kind: "api_key" as const,
  };

  it("doesn't start a type with a model that can't run, even its default", () => {
    const offered = [apiModel({ type: "video", id: "kling", is_default: true, ...keyless }), model("video", "clip")];
    expect(initialModels(offered, ["video"])).toEqual({ video: { platform: "fake", modelId: "clip" } });
    expect(initialModels([offered[0]], ["video"])).toEqual({});
  });

  it("says when a type's default can't run and another is chosen", () => {
    const offered = [apiModel({ type: "video", id: "kling", is_default: true, ...keyless }), model("video", "clip")];
    const clip = { platform: "fake", modelId: "clip" };
    expect(defaultModelNote(offered, "video", clip)).toBe(
      "The default, kling (fake), can't run here, so another is chosen. " +
        "Kling's API key isn't set. Add it in Settings to use its models.",
    );
    expect(defaultModelNote(offered, "video", undefined)).toBeNull();
    expect(defaultModelNote(offered, "video", { platform: "fake", modelId: "kling" })).toBeNull();
    // A default that can run, and a type without one.
    expect(defaultModelNote(models, "image", { platform: "fake", modelId: "small" })).toBeNull();
    expect(defaultModelNote(models, "video", clip)).toBeNull();
  });

  it("finds the model a choice refers to", () => {
    expect(chosenModel(models, { platform: "fake", modelId: "small" })).toBe(models[0]);
    expect(chosenModel(models, { platform: "other", modelId: "small" })).toBeUndefined();
    expect(chosenModel(models, undefined)).toBeUndefined();
  });

  it("draws random seeds across the whole range", () => {
    expect(randomSeed(RULES.max_seed, () => 0)).toBe(0);
    expect(randomSeed(RULES.max_seed, () => 0.5)).toBe(2 ** 30);
    expect(randomSeed(RULES.max_seed, () => 0.9999999999)).toBe(RULES.max_seed);
  });

  it("gives a new project a seed for every model type", () => {
    const seeds = initialSeeds(["text", "image"], RULES.max_seed, () => 0.5);
    expect(seeds).toEqual({ text: 2 ** 30, image: 2 ** 30 });
  });

  it("finds the seeds that changed, unsetting the ones taken out", () => {
    expect(changedSeeds({ image: 7, text: 3 }, { image: 7, video: 5 })).toEqual([
      ["text", null],
      ["video", 5],
    ]);
    expect(changedSeeds({ image: 7 }, { image: 7 })).toEqual([]);
  });

  it("knows a seed: a whole number in range", () => {
    expect([0, RULES.max_seed].every((seed) => isSeed(seed, RULES.max_seed))).toBe(true);
    expect([-1, RULES.max_seed + 1, 1.5, Number.NaN, "3"].some((seed) => isSeed(seed, RULES.max_seed))).toBe(false);
  });

  it("keys models by platform and ID, splitting at the platform's end", () => {
    expect(modelKey({ platform: "fal", modelId: "veo/4" })).toBe("fal/veo/4");
    expect(modelRef("fal/veo/4")).toEqual({ platform: "fal", modelId: "veo/4" });
  });
});

describe("names and aspect ratios", () => {
  it("compares names by their letters and digits, in any script", () => {
    expect(nameWords("  Mara  Voss! ")).toBe("mara voss");
    expect(nameWords("Night-Signal_2")).toBe("night signal 2");
    expect(nameWords("Zoe\u0308")).toBe(nameWords("ZOË"));
    expect(nameWords("Zoë")).not.toBe(nameWords("Zoe"));
    expect(nameWords("\u200fדנה 2")).toBe("דנה 2");
    expect(nameWords("か")).not.toBe(nameWords("が"));
    expect(nameWords("Weiß")).not.toBe(nameWords("Weiss"));
    expect(nameWords("ΝΙΚΟΣ")).toBe(nameWords("Νικοσ"));
    expect(nameWords("Mara ❤\ufe0f")).toBe("mara");
    expect(nameWords("❤\ufe0f")).toBe("");
    expect(nameWords("!!!")).toBe("");
  });

  it("offers the ratios both chosen models can make, in the video model's order", () => {
    expect(commonAspectRatios(["1:1", "16:9", "4:3"], ["16:9", "9:16", "1:1"])).toEqual(["16:9", "1:1"]);
    expect(commonAspectRatios([], ["16:9"])).toEqual(FALLBACK_ASPECT_RATIOS);
  });
});

describe("unsaved changes", () => {
  const portrait = file("mara.png", "image/png");
  const mara: EntryInput = { ...entry("Mara Voss", portrait), extraImages: [{ label: "Side view", image: null }] };
  const STARTED: ProjectInput = {
    ...PROJECT,
    characters: [mara],
    tracks: [track("Theme", null, { owner: { kind: "character", index: 0 } })],
    models: { text: { platform: "openai", modelId: "gpt" } },
    seeds: { image: 7 },
  };

  it.each<[string, Partial<ProjectInput>]>([
    // New objects throughout, as the form makes them when something changes, with the same file.
    [
      "copied whole",
      {
        characters: [{ ...mara, extraImages: [{ label: "Side view", image: null }] }],
        tracks: [track("Theme", null, { owner: { kind: "character", index: 0 } })],
        models: { text: { platform: "openai", modelId: "gpt" } },
        seeds: { image: 7 },
        workflowChoices: {},
      },
    ],
    ["with a title typed and taken back", { title: "Night Signal" }],
    // A new list, empty again.
    ["with an entry added and removed", { locations: [] }],
    ["with a model chosen again", { models: { text: { platform: "openai", modelId: "gpt" } } }],
    ["with a seed left out rather than unset", { seeds: { image: 7, text: undefined } }],
    ["with an entry's seed typed and cleared", { characters: [{ ...mara, seed: null }] }],
  ])("is as it started %s", (_, change) => {
    expect(formChanged(STARTED, { ...STARTED, ...change })).toBe(false);
  });

  it.each<[string, Partial<ProjectInput>]>([
    ["a title", { title: "Night Signals" }],
    ["where it will play", { loudness: "broadcast" }],
    ["an entry added", { locations: [entry("The lighthouse")] }],
    ["an entry removed", { characters: [] }],
    ["an extra image's label", { characters: [{ ...mara, extraImages: [{ label: "Back view", image: null }] }] }],
    ["a track's owner", { tracks: [{ ...STARTED.tracks[0], owner: null }] }],
    ["a seed set", { seeds: { image: 7, text: 3 } }],
    ["a workflow's option", { workflowChoices: { sound: "video" } }],
    ["a file where there was none", { tracks: [{ ...STARTED.tracks[0], file: file("theme.mp3", "audio/mpeg") }] }],
    // Another file is another choice, even with the same name, type and size.
    ["a file replaced by one just like it", { characters: [{ ...mara, image: file("mara.png", "image/png") }] }],
    ["a recording chosen", { narratorVoiceSample: file("voice.wav", "audio/wav") }],
  ])("has changed with %s", (_, change) => {
    expect(formChanged(STARTED, { ...STARTED, ...change })).toBe(true);
  });
});
