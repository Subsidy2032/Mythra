import { describe, expect, it } from "vitest";

import type { Model, ProjectRules } from "@/lib/api";
import {
  addedSince,
  changedSeeds,
  changedStepModels,
  chosenModel,
  commonAspectRatios,
  defaultModelNote,
  FALLBACK_ASPECT_RATIOS,
  formatBytes,
  formChanged,
  fromFormData,
  initialModels,
  initialSeeds,
  isSeed,
  keptModels,
  MAX_IMAGE_BYTES,
  modelKey,
  modelOptionText,
  modelRef,
  modelsByType,
  modelsInUse,
  nameWords,
  randomSeed,
  removedItems,
  savedImages,
  savedItems,
  sizeError,
  stepModels,
  suggestionRequest,
  toFormData,
  uploadLimit,
  validateProject,
  withAdded,
  withSavedImages,
  workflowModels,
  type EntryInput,
  type OwnModels,
  type ProjectInput,
  type TrackInput,
} from "@/lib/project-form";
import { apiModel } from "@/test/models";
import { RULES } from "@/test/rules";
import { FILM, SPOKEN_FILM } from "@/test/workflows";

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
  openedWith: [],
  narratorVoice: "",
  narratorVoiceSample: null,
  narratorVoiceConsent: false,
  models: {},
  chosenTypes: [],
  seeds: {},
  workflow: "film",
  workflowChoices: {},
};

const file = (name: string, type: string, size = 10) => new File([new Uint8Array(size)], name, { type });
// A file that says it's as large as a real one would be, without holding that much.
const sized = (name: string, size: number) => Object.defineProperty(new File([], name), "size", { value: size });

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

  it("round-trips the models in use, by type, even with slashes in their IDs, and which were chosen in the form", () => {
    const input = {
      ...PROJECT,
      models: { speech: { platform: "mock", modelId: "mock-speech" }, video: { platform: "fal", modelId: "veo/4" } },
      chosenTypes: ["video"],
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
      openedWith: ["character/mara", "character/mara/side", "rule/Mara sits at the head.\nNobody smiles."],
    };
    expect(fromFormData(toFormData(input))).toEqual(input);
  });
});

describe("what a project has saved", () => {
  const lists = {
    ...{ props: [], tracks: [], documents: [{ id: "brief", name: "Brief" }], rules: ["Nobody smiles."] },
    characters: [
      { id: "mara", name: "Mara", extraImages: [{ id: "side", label: "Side" }, { label: "Back" }] },
      { name: "The Captain" },
    ],
    locations: [{ id: "pier", name: "Pier" }],
  };

  it("names the saved items, not the form's new ones", () => {
    expect([...savedItems(lists)]).toEqual([
      ["character/mara", "Mara"],
      ["character/mara/side", 'Mara\'s image "Side"'],
      ["location/pier", "Pier"],
      ["document/brief", "Brief"],
      ["rule/Nobody smiles.", "Nobody smiles."],
    ]);
  });

  it("names what was added since, an added entry without its images", () => {
    const known = [...savedItems(lists).keys()];
    const none = new Set<string>();
    expect(addedSince(lists, known, none)).toEqual([]);
    const [mara] = lists.characters;
    const jonah = { id: "jonah", name: "Jonah", extraImages: [{ id: "wet", label: "Wet" }] };
    const behind = { ...mara, extraImages: [...mara.extraImages!, { id: "behind", label: "Behind" }] };
    const now = { ...lists, characters: [behind, jonah] };
    expect(addedSince(now, known, none)).toEqual(['Mara\'s image "Behind"', "Jonah"]);
    // Mara was removed from the form, so saving it deletes the image with her.
    expect(addedSince(now, known, new Set(["character/mara"]))).toEqual(["Jonah"]);
  });

  it("takes what a failed save added as the form's own, by name", () => {
    const none = { characters: [], locations: [], props: [], tracks: [], documents: [], rules: [] };
    const image = (label: string, id?: string) => ({ ...(id && { id }), label });
    const project = {
      ...none,
      characters: [
        { id: "mara", name: "Mara", extraImages: [image("Back", "back")] },
        { id: "jonah", name: "Jonah", extraImages: [image("Wet", "wet"), image("Behind", "behind")] },
        { id: "kane", name: "Kane", extraImages: [] },
        { id: "wren", name: "Wren", extraImages: [] },
      ],
      props: [{ id: "lamp", name: "Lamp", extraImages: [] }],
      documents: [{ id: "notes", name: "Notes" }],
    };
    const form = {
      ...none,
      characters: [
        { id: "mara", name: "Mara", extraImages: [image("back")] },
        { name: "jonah ", extraImages: [image("Wet")] },
        { name: "Kane", extraImages: [] },
        // One renamed, and a new one of its old name.
        { id: "wren", name: "Wren the elder", extraImages: [] },
        { name: "Wren", extraImages: [] },
      ],
      props: [{ name: "Lamp", extraImages: [] }],
      documents: [{ name: "Notes, again" }],
    };
    const jonahs = ["character/jonah", "character/jonah/wet"];
    const added = ["character/mara/back", ...jonahs, "character/wren", "prop/lamp", "document/notes"];
    const { characters, props, documents } = withAdded(form, project, added);
    expect(characters.map(({ id, extraImages }) => [id, extraImages.map((each) => each.id)])).toEqual([
      ["mara", ["back"]],
      ["jonah", ["wet"]],
      // Another tab's, not the form's.
      [undefined, []],
      ["wren", []],
      // Its ID is the renamed one's, in the form already.
      [undefined, []],
    ]);
    expect(props).toEqual([{ id: "lamp", name: "Lamp", extraImages: [] }]);
    // Renamed since, so it's a new one, and what the failed save added goes.
    expect(documents).toEqual([{ name: "Notes, again" }]);
    expect([...removedItems(withAdded(form, project, added), ["character/mara"], added)]).toEqual(["document/notes"]);
  });

  it("gives the images in use by what they're of, leaving out those without one", () => {
    const [main, side] = ["/files/mara/file?take=2", "/files/mara/file?image=side&take=1"];
    const extraImages = [
      { id: "side", image: side },
      { id: "back", image: null },
    ];
    const characters = [{ id: "mara", image: main, extraImages }];
    const locations = [{ id: "pier", image: null, extraImages: [] }];
    expect([...savedImages({ characters, locations, props: [] })]).toEqual([
      ["character/mara", main],
      ["character/mara/side", side],
    ]);
  });

  it("marks the saved entries and extra images that have an image now, not the form's new ones", () => {
    const chosen = file("mara.png", "image/png");
    const extraImages = [
      { id: "side", label: "Side", image: null },
      { id: "back", label: "Back", image: null },
      { label: "New", image: null },
    ];
    const mara = { ...entry("Mara", chosen), id: "mara", description: "A weary keeper", extraImages };
    const pier = { ...entry("Pier"), id: "pier" };
    const input = { ...PROJECT, characters: [mara, entry("The Captain")], locations: [pier] };
    const marked = withSavedImages(input, new Map([["character/mara", "/main"], ["character/mara/side", "/side"]]));
    expect(marked.characters.map((character) => character.hasImage)).toEqual([true, false]);
    expect(marked.characters[0].extraImages!.map((extra) => extra.hasImage)).toEqual([true, false, false]);
    expect(marked.locations[0].hasImage).toBe(false);
    expect(marked.characters[0]).toMatchObject({ image: chosen, description: "A weary keeper" });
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

  it("says how large a file can be when it's larger, and takes one exactly that large", () => {
    const MB = 1024 * 1024;
    expect(sizeError(file("clip.mov", "video/quicktime", MB + 1), MB)).toBe("clip.mov is larger than 1 MB");
    expect(sizeError(file("clip.mov", "video/quicktime", MB), MB)).toBeNull();
    // A limit that isn't a whole number of megabytes is said rounded down, in a unit it can be read in.
    expect(sizeError(sized("film.mov", 150 * MB + 2), 150 * MB + 1)).toBe("film.mov is larger than 150 MB");
    expect(sizeError(file("subs.vtt", "text/vtt", 1001), 1000)).toBe("subs.vtt is larger than 0.9 KB");
  });

  it("says a size in the largest unit it has a tenth of, rounded down to one decimal", () => {
    const said = (sizes: number[]) => sizes.map(formatBytes);
    expect(said([157286400, 157286401, 31457280, 10485760, 2097152, 1572864, 1048576])).toEqual(
      ["150 MB", "150 MB", "30 MB", "10 MB", "2 MB", "1.5 MB", "1 MB"],
    );
    expect(said([1048575, 524288, 104858, 104857, 51200, 1024, 1000, 103])).toEqual(
      ["0.9 MB", "0.5 MB", "0.1 MB", "102.3 KB", "50 KB", "1 KB", "0.9 KB", "0.1 KB"],
    );
    expect(said([102, 1, 0])).toEqual(["102 bytes", "1 byte", "0 bytes"]);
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

describe("what a file uploaded as a take can be", () => {
  const MEDIA = ["script", "image", "audio", "video", "captions", "layout"] as const;

  it("is the API's largest upload, or captions' own, said with how much sound a sound can hold", () => {
    const upload = { maxBytes: 157286400, hint: "The file can be up to 150 MB." };
    expect(uploadLimit(RULES, "image")).toEqual(upload);
    expect(uploadLimit(RULES, "video")).toEqual(upload);
    expect(uploadLimit(RULES, "audio")).toEqual({
      maxBytes: 157286400,
      hint: "The file can be up to 150 MB and hold up to 60 minutes of sound.",
    });
    expect(uploadLimit(RULES, "captions")).toEqual({ maxBytes: 2097152, hint: "The file can be up to 2 MB." });
  });

  it("says the longest sound in minutes, or in seconds when it's under one", () => {
    const longest = (seconds: number) => uploadLimit({ ...RULES, max_sound_seconds: seconds }, "audio").hint;
    expect([5400, 90, 60, 45, 1].map(longest)).toEqual([
      "The file can be up to 150 MB and hold up to 90 minutes of sound.",
      "The file can be up to 150 MB and hold up to 1.5 minutes of sound.",
      "The file can be up to 150 MB and hold up to 1 minute of sound.",
      "The file can be up to 150 MB and hold up to 45 seconds of sound.",
      "The file can be up to 150 MB and hold up to 1 second of sound.",
    ]);
  });

  it("checks and says nothing an API older than the client doesn't say", () => {
    const without = (...missing: (keyof ProjectRules)[]) =>
      ({ ...RULES, ...Object.fromEntries(missing.map((name) => [name, undefined])) }) as ProjectRules;
    const older = without("max_upload_bytes", "max_caption_bytes", "max_sound_seconds");
    for (const media of MEDIA) expect(uploadLimit(older, media)).toEqual({ maxBytes: null, hint: null });

    // Captions without a limit of their own aren't held to the larger one, which the API wouldn't take them at.
    const noCaptions = without("max_caption_bytes");
    expect(uploadLimit(noCaptions, "captions")).toEqual({ maxBytes: null, hint: null });
    expect(uploadLimit(noCaptions, "video")).toEqual({ maxBytes: 157286400, hint: "The file can be up to 150 MB." });

    expect(uploadLimit(without("max_sound_seconds"), "audio")).toEqual({
      maxBytes: 157286400,
      hint: "The file can be up to 150 MB.",
    });
    // The longest sound alone is still said.
    expect(uploadLimit(without("max_upload_bytes"), "audio")).toEqual({
      maxBytes: null,
      hint: "The file can hold up to 60 minutes of sound.",
    });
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

describe("validation of a project whose images changed while its form was open", () => {
  it("takes a must-match prop's image uploaded since", () => {
    const input = { ...PROJECT, props: [{ ...entry("Fizz can"), mustMatch: true, id: "can" }] };
    expect(validateProject(withSavedImages(input, new Map()), RULES)).toBe(
      '"Fizz can" must match exactly, so it needs an image of the real thing',
    );
    expect(validateProject(withSavedImages(input, new Map([["prop/can", "/can"]])), RULES)).toBeNull();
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
  const RULED = {
    model_steps: {
      ...{ script: "text", reference_image: "image", plate: "image", keyframe: "image" },
      ...{ voice: "speech", lipsync: "lipsync" },
    },
    steps: [...RULES.steps, { ...RULES.steps[0], name: "plate", label: "Plate" }],
  };
  const FAKE = [
    apiModel({ type: "text", id: "writer", is_default: true }),
    apiModel({ type: "image", id: "small", is_default: true }),
    apiModel({ type: "image", id: "large" }),
  ];
  const chosen = (model_id: string) => ({ platform: "fake", model_id });
  const ref = (modelId: string) => ({ platform: "fake", modelId });

  it("are the models its workflow's steps use, by type, each with its steps", () => {
    const choices = {
      ...{ script: chosen("writer"), reference_image: chosen("small"), plate: chosen("old"), keyframe: chosen("large") },
      ...{ end_frame: chosen("small"), voice: chosen("reader"), lipsync: chosen("mouth") },
    };
    const rules = { ...RULED, model_steps: { ...RULED.model_steps, end_frame: "image" } };
    // The film as it's set here doesn't run the plate step.
    expect(stepModels(choices, rules, FILM, FAKE)).toEqual({
      text: [{ model: ref("writer"), steps: ["Script"] }],
      image: [
        { model: ref("small"), steps: ["Reference images", "End frame"] },
        { model: ref("large"), steps: ["Keyframe"] },
      ],
      speech: [{ model: ref("reader"), steps: ["Voice"] }],
      lipsync: [{ model: ref("mouth"), steps: ["Lip sync"] }],
    });
    // A workflow that runs no step of a type: all of the type's.
    const own = stepModels(choices, rules, SPOKEN_FILM, FAKE);
    expect(own.speech).toEqual([{ model: ref("reader"), steps: ["Voice"] }]);
    expect(own.lipsync).toEqual([{ model: ref("mouth"), steps: ["Lip sync"] }]);
  });

  it("are the default for a step without one saved, which isn't known once it isn't offered", () => {
    const staged = { ...FILM, steps: [...FILM.steps, "plate"] };
    const choices = { reference_image: chosen("large"), keyframe: chosen("large") };
    expect(stepModels(choices, RULED, staged, FAKE).image).toEqual([
      { model: ref("large"), steps: ["Reference images", "Keyframe"] },
      { model: ref("small"), steps: ["Plate"] },
    ]);
    expect(stepModels(choices, RULED, staged, [FAKE[2]]).image).toEqual([
      { model: ref("large"), steps: ["Reference images", "Keyframe"] },
      { model: null, steps: ["Plate"] },
    ]);
  });

  const own: OwnModels = {
    text: [{ model: null, steps: ["Script"] }],
    image: [
      { model: ref("small"), steps: ["Reference images"] },
      { model: ref("large"), steps: ["Keyframe"] },
    ],
  };

  it("are in use until another is chosen, the first step's standing for its type", () => {
    expect(modelsByType(own)).toEqual({ text: undefined, image: ref("small") });
    expect(modelsInUse(own, {}, "image")).toEqual([ref("small"), ref("large")]);
    expect(modelsInUse(own, { image: ref("large") }, "image")).toEqual([ref("large")]);
    expect(modelsInUse(own, {}, "text")).toEqual([undefined]);
    expect(modelsInUse(undefined, {}, "image")).toEqual([]);
  });

  it("change only for a type chosen in the form, on each step that uses another or has none", () => {
    const choices = { reference_image: chosen("small"), keyframe: chosen("large") };
    const models = { image: ref("large"), text: ref("writer") };
    expect(changedStepModels(choices, RULED.model_steps, { models, chosenTypes: [] })).toEqual([]);
    expect(changedStepModels(choices, RULED.model_steps, { models, chosenTypes: ["image"] })).toEqual([
      ["reference_image", chosen("large")],
      ["plate", chosen("large")],
    ]);
  });

  it("are kept by an option of their own where the steps use different ones, with a note listing them", () => {
    const used = [
      { model: ref("small"), steps: ["Reference images", "End frame"] },
      { model: ref("old"), steps: ["Keyframe"] },
      { model: null, steps: ["Plate"] },
    ];
    const list =
      "Reference images, End frame: small (fake); Keyframe: old (fake), not offered any more; " +
      "Plate: the default, not offered any more.";
    expect(keptModels(FAKE, used, undefined)).toEqual({
      option: "Each step keeps its own",
      note: `Its steps use different models. ${list} A model chosen here is set for all of them.`,
    });
    expect(keptModels(FAKE, used, ref("small"))).toEqual({
      option: "Each step keeps its own",
      note: `Saving sets this model for all its steps, which use different ones now. ${list}`,
    });
  });

  it("are kept by an option of their own where one isn't offered any more", () => {
    const used = [{ model: ref("old"), steps: ["Keyframe"] }];
    expect(keptModels(FAKE, used, undefined)).toEqual({
      option: "old (fake), not offered any more",
      note: "old (fake) isn't offered any more. The project keeps it until you choose another.",
    });
    expect(keptModels(FAKE, used, ref("small"))).toEqual({
      option: "old (fake), not offered any more",
      note: "Saving replaces old (fake), which isn't offered any more, so it can't be chosen again.",
    });
    const unknown = [{ model: null, steps: ["Script"] }];
    expect(keptModels(FAKE, unknown, undefined)).toEqual({
      option: "The default, not offered any more",
      note: "The default isn't offered any more. The project goes by the default until you choose a model.",
    });
    expect(keptModels(FAKE, unknown, ref("writer"))?.note).toBe(
      "Saving replaces the default, which isn't offered any more, so it can't be chosen again.",
    );
  });

  it("are listed with which of them can't run here", () => {
    const why = { unavailable: "Fake's API key isn't set", unavailable_kind: "api_key" as const };
    const models = [apiModel({ type: "image", id: "small" }), apiModel({ type: "image", id: "large", ...why })];
    const used = [{ model: ref("small"), steps: ["Reference images"] }, { model: ref("large"), steps: ["Keyframe"] }];
    expect(keptModels(models, used, undefined)?.note).toContain(
      "Reference images: small (fake); Keyframe: large (fake), can't run here.",
    );
    // Each stays among the others, where it can't be chosen: one chosen there is set for all the steps.
    expect(keptModels(models, used, undefined)?.listed).toBeUndefined();
  });

  it("are kept by an option of their own where the one they use can't run here, in the list's words", () => {
    const why = {
      unavailable: "Fake's API key isn't set. Add it in Settings to use its models.",
      unavailable_kind: "api_key" as const,
    };
    const large = apiModel({ type: "image", id: "large", ...why });
    const models = [apiModel({ type: "image", id: "small", is_default: true }), large];
    const used = [{ model: ref("large"), steps: ["Reference images", "Keyframe"] }];
    const kept = keptModels(models, used, undefined);
    expect(kept).toEqual({
      option: "large (fake), needs an API key",
      note:
        "large (fake) can't run here. Fake's API key isn't set. Add it in Settings to use its models. " +
        "The project keeps it until you choose another.",
      listed: large,
    });
    // The very one of the models given, which the select leaves out of the others.
    expect(kept?.listed).toBe(large);
    expect(keptModels(models, used, ref("small"))).toEqual({
      option: "large (fake), needs an API key",
      note: "Saving replaces large (fake), which can't run here, so it can't be chosen again until it can run.",
      listed: large,
    });
    // A default without its libraries, whose reason has no full stop of its own.
    const missing = apiModel({
      ...{ type: "image", id: "large", is_default: true },
      ...{ unavailable: "Not installed on this server", unavailable_kind: "not_installed" as const },
    });
    expect(keptModels([missing], used, undefined)).toEqual({
      option: "large (fake), default, not installed here",
      note: "large (fake) can't run here. Not installed on this server. The project keeps it until you choose another.",
      listed: missing,
    });
  });

  it("need no option of their own where the steps use one that can be chosen", () => {
    const used = [{ model: ref("large"), steps: ["Keyframe"] }];
    expect(keptModels(FAKE, used, undefined)).toBeNull();
    expect(keptModels(FAKE, used, ref("small"))).toBeNull();
    // A new project has none.
    expect(keptModels(FAKE, [], ref("small"))).toBeNull();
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

  it("says in a model's option that it's the default, and why it can't run in a few words", () => {
    expect(modelOptionText(model("video", "clip"))).toBe("clip (fake)");
    expect(modelOptionText(model("image", "large", true))).toBe("large (fake), default");
    const kling = apiModel({ type: "video", id: "kling", is_default: true, ...keyless });
    expect(modelOptionText(kling)).toBe("kling (fake), default, needs an API key");
    const cant = (kind: Model["unavailable_kind"]) =>
      modelOptionText(apiModel({ type: "video", id: "clip", unavailable: "Why", unavailable_kind: kind }));
    expect(cant("not_installed")).toBe("clip (fake), not installed here");
    expect(cant("not_run")).toBe("clip (fake), not in this demo");
    // A kind without words of its own.
    expect(cant("no_client")).toBe("clip (fake), can't run");
  });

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
    // One its client dropped, whose reason has no full stop of its own.
    const dropped = apiModel({
      ...{ type: "video", platform: "gone", id: "old-video", is_default: true },
      ...{ unavailable: "No client runs gone/old-video any more", unavailable_kind: "no_client" as const },
    });
    expect(defaultModelNote([model("video", "clip"), dropped], "video", clip)).toBe(
      "The default, old-video (gone), can't run here, so another is chosen. No client runs gone/old-video any more.",
    );
    // A default that can run, and a type without one.
    expect(defaultModelNote(models, "image", { platform: "fake", modelId: "small" })).toBeNull();
    expect(defaultModelNote(models, "video", clip)).toBeNull();
  });

  it("saves a new project with the models of the types its workflow uses, which are those the form shows", () => {
    // The default lip sync model has no key, so the form holds another, and says so only where it shows it.
    const offered = [
      model("video", "clip", true),
      apiModel({ type: "lipsync", id: "mouth", is_default: true, ...keyless }),
      model("lipsync", "paid-mouth"),
    ];
    const held = initialModels(offered, RULES.model_types);
    expect(held.lipsync).toEqual({ platform: "fake", modelId: "paid-mouth" });
    // Spoken in the video: no lip sync, so no model is sent for it, and the API gives the step its default.
    expect(workflowModels(held, SPOKEN_FILM)).toEqual({ video: { platform: "fake", modelId: "clip" } });
    // Voiced on their own, from the start or chosen in the form afterwards: the one the form shows, with its note.
    expect(workflowModels(held, FILM)).toEqual(held);
    expect(defaultModelNote(offered, "lipsync", workflowModels(held, FILM).lipsync)).toContain("so another is chosen");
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

  it("offers the ratios all the models in use can make, in the first one's order", () => {
    expect(commonAspectRatios([["16:9", "9:16", "1:1"], ["1:1", "16:9", "4:3"]])).toEqual(["16:9", "1:1"]);
    expect(commonAspectRatios([["16:9", "9:16", "1:1"], ["1:1", "16:9", "4:3"], ["1:1"]])).toEqual(["1:1"]);
    expect(commonAspectRatios([["16:9", "9:16"]])).toEqual(["16:9", "9:16"]);
    expect(commonAspectRatios([["16:9"], []])).toEqual(FALLBACK_ASPECT_RATIOS);
    expect(commonAspectRatios([])).toEqual(FALLBACK_ASPECT_RATIOS);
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
    ["a model chosen", { models: { text: { platform: "openai", modelId: "gpt-2" } } }],
    ["the same model chosen for all of a type's steps", { chosenTypes: ["text"] }],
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
