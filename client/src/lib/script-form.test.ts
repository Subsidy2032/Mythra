import { describe, expect, it } from "vitest";

import type { ReferenceLimit, Script, ShotReference } from "@/lib/api";
import {
  blankShot,
  blankSound,
  framesNote,
  fromScriptInput,
  referenceEntries,
  referenceNote,
  scriptChanged,
  shotEntries,
  toggled,
  toScriptInput,
  validateScript,
  type ScriptInput,
  type ShotInput,
} from "@/lib/script-form";

const SCRIPT: Script = {
  summary: "Mara hears the signal.",
  music: { needed: true, description: "", track: "theme", variation_of: null, caption: "The theme" },
  ambience: { needed: true, description: "Surf and wind", caption: "Surf" },
  shots: [
    {
      id: "shot_01",
      visual: "The lighthouse at dusk",
      first_frame: "The lighthouse dark against the sky",
      last_frame: "The lamp lit",
      keyframe: true,
      match_shot: null,
      crop: false,
      camera: "Wide",
      seconds: 6,
      location: "lighthouse",
      characters: [],
      props: [],
      images: {},
      line: "Nobody had lit the lamp in years.",
      delivery: "hushed",
      line_start_seconds: 1.5,
      speaker: null,
      line_kind: "narration",
      sounds: [{ id: "sfx_01", description: "A gull cries", start_seconds: 0.5, duration_seconds: 1.5, track: null }],
    },
    {
      id: "shot_02",
      visual: "Mara looks up",
      camera: "Close-up",
      seconds: null,
      location: "lighthouse",
      characters: ["mara"],
      props: [],
      images: { mara: ["side"] },
      line: "Who's there?",
      delivery: "",
      line_start_seconds: 0,
      speaker: "mara",
      line_kind: "dialogue",
      sounds: [],
    },
  ],
  new_characters: [{ id: "kane", name: "Kane", description: "A sailor" }],
  new_locations: [],
  new_props: [],
  new_images: [],
};

it("goes back to the script it came from, IDs and what the script added included", () => {
  const input = toScriptInput(SCRIPT);
  expect(input.music).toEqual({ mode: "track", description: "", track: "theme", caption: "The theme" });
  expect(input.ambience.mode).toBe("new");
  expect(input.shots.map((shot) => shot.key)).toEqual([-1, -3]);
  expect(input.shots[0].sounds[0]).toMatchObject({ key: -2, id: "sfx_01", start: "0.5", duration: "1.5", track: "" });
  expect(input.shots.map((shot) => shot.seconds)).toEqual(["6", ""]);
  expect(input.shots.map((shot) => shot.lineStart)).toEqual(["1.5", "0"]);
  // The second shot is from before shots had first frames, end frames, matches and crops.
  expect(input.shots.map((shot) => shot.firstFrame)).toEqual(["The lighthouse dark against the sky", ""]);
  expect(input.shots.map(({ endFrame, lastFrame, keyframe }) => [endFrame, lastFrame, keyframe])).toEqual([
    [true, "The lamp lit", true],
    [false, "", true],
  ]);
  const [first, second] = SCRIPT.shots;
  expect(fromScriptInput(input)).toEqual({
    ...SCRIPT,
    ambience: { ...SCRIPT.ambience, track: null },
    shots: [first, { ...second, first_frame: "", last_frame: "", keyframe: true, match_shot: null, crop: false }],
  });
});

it("starts a new script with one empty shot, and no music or ambience", () => {
  const input = toScriptInput(null);
  expect(input.shots).toHaveLength(1);
  expect([input.music.mode, input.ambience.mode]).toEqual(["none", "none"]);
  expect(validateScript(input)).toBe("Give the script a summary: later scenes are written from it");
});

it("sends only what each choice uses", () => {
  const input = toScriptInput(SCRIPT);
  const [first, second] = input.shots;
  const edited: ScriptInput = {
    ...input,
    music: { mode: "variation", description: " Slower ", track: "theme", caption: " Slow theme " },
    ambience: { mode: "none", description: "Surf", track: "", caption: "Surf" },
    shots: [
      // Narration has no speaker, even if one was chosen before; a track's effect lasts as long as the track.
      { ...first, speaker: "mara", sounds: [{ ...first.sounds[0], track: "creak", description: "" }] },
      // Images of entries the shot no longer shows are dropped.
      { ...second, characters: [], images: { mara: ["side"] } },
    ],
  };
  const script = fromScriptInput(edited);
  expect(script.music).toEqual({ needed: true, description: "Slower", track: null, variation_of: "theme", caption: "Slow theme" });
  expect(script.ambience).toEqual({ needed: false, description: "", track: null, caption: "" });
  expect(script.shots[0].speaker).toBeNull();
  expect(script.shots[0].sounds[0]).toMatchObject({ track: "creak", duration_seconds: 1 });
  expect(script.shots[1].images).toEqual({});
  // New shots and effects have no ID yet: the API gives them one.
  const added = fromScriptInput({ ...input, shots: [{ ...blankShot(), visual: "Waves", sounds: [blankSound()] }] });
  expect([added.shots[0].id, added.shots[0].sounds[0].id]).toEqual([null, null]);
});

it("says what's missing or wrong, by shot", () => {
  const input = toScriptInput(SCRIPT);
  const [first, second] = input.shots;
  const check = (change: Partial<ScriptInput>) => validateScript({ ...input, ...change });

  expect(check({})).toBeNull();
  expect(check({ music: { mode: "track", description: "", track: "", caption: "" } })).toBe("Choose the track the music uses");
  expect(check({ ambience: { mode: "new", description: " ", track: "", caption: "" } })).toBe("Describe the ambience, or choose none");
  expect(check({ shots: [] })).toBe("A script needs at least one shot");
  expect(check({ shots: [{ ...first, lineStart: "-1" }, second] })).toBe("Shot 1: start its line at 0 seconds or later");
  expect(check({ shots: [{ ...first, lineStart: " " }, second] })).toBe("Shot 1: start its line at 0 seconds or later");
  expect(check({ shots: [{ ...first, line: "", lineStart: "-1" }, second] })).toBeNull();
  expect(check({ shots: [first, { ...second, visual: "" }] })).toBe("Shot 2: describe what happens in it");
  expect(check({ shots: [first, { ...second, seconds: "0" }] })).toBe("Shot 2: give its length in seconds, or leave it empty");
  expect(check({ shots: [first, { ...second, seconds: "soon" }] })).toBe("Shot 2: give its length in seconds, or leave it empty");
  expect(fromScriptInput({ ...input, shots: [{ ...first, seconds: " 4.5 " }] }).shots[0].seconds).toBe(4.5);
  expect(check({ shots: [first, { ...second, speaker: "" }] })).toBe("Shot 2: choose who speaks the line");
  expect(check({ shots: [first, { ...second, line: " " }] })).toBe("Shot 2: write the line, or make it narration");
  const sound = first.sounds[0];
  const withSound = (change: Partial<typeof sound>) => check({ shots: [{ ...first, sounds: [{ ...sound, ...change }] }] });
  expect(withSound({ description: "" })).toBe("Shot 1, sound effect 1: describe it, or choose a track");
  expect(withSound({ start: "-1" })).toBe("Shot 1, sound effect 1: start at 0 seconds or later");
  expect(withSound({ start: "" })).toBe("Shot 1, sound effect 1: start at 0 seconds or later");
  expect(withSound({ duration: "0" })).toBe("Shot 1, sound effect 1: give it a length in seconds");
  expect(withSound({ duration: "", track: "creak" })).toBeNull();
});

it("sends what a shot shows to find its reference images", () => {
  const [, second] = toScriptInput(SCRIPT).shots;
  expect(shotEntries(second)).toEqual({ location: "lighthouse", characters: ["mara"], props: [], images: { mara: ["side"] } });
  expect(shotEntries({ ...second, location: "", characters: [] })).toEqual({ location: null, characters: [], props: [], images: {} });
});

it("says how many reference images a shot has, and what a model that takes fewer leaves out", () => {
  const limits: ReferenceLimit[] = [
    { step: "keyframe", label: "Keyframe", max_reference_images: 3 },
    { step: "video", label: "Video", max_reference_images: 2 },
  ];
  const both = ["keyframe", "video"];
  const reference = (id: string, image: string | null, steps: string[]): ShotReference => ({ kind: "character", id, image, steps });
  const nameOf = ({ id, image }: ShotReference) => (image ? `${id} (${image})` : id);

  expect(referenceNote([reference("Mara", null, both)], limits, nameOf)).toEqual({
    summary: "1 reference image for this shot: the keyframe takes up to 3 and the video takes up to 2.",
    leftOut: [],
  });
  const crowded = [
    ...[reference("Mara", null, both), reference("Mara", "side", [])],
    ...[reference("Kane", null, both), reference("Ada", null, ["keyframe"])],
  ];
  expect(referenceNote(crowded, limits, nameOf)).toEqual({
    summary: "4 reference images for this shot: the keyframe takes up to 3 and the video takes up to 2.",
    leftOut: [
      "The keyframe takes only 3, so it leaves out Mara (side).",
      "The video takes only 2, so it leaves out Mara (side) and Ada.",
    ],
  });
  // An entry's main image is told from its others.
  expect(referenceNote([reference("Mara", null, []), reference("Mara", "side", ["keyframe"])], limits.slice(0, 1), nameOf)).toEqual({
    summary: "2 reference images for this shot: the keyframe takes up to 3.",
    leftOut: ["The keyframe takes only 3, so it leaves out Mara (main)."],
  });
  // A model that takes none leaves nothing out: it never took any.
  const none = [{ ...limits[0], max_reference_images: 0 }];
  expect(referenceNote([reference("Mara", null, [])], none, nameOf)).toEqual({
    summary: "1 reference image for this shot: the keyframe takes none.",
    leftOut: [],
  });
  expect(referenceNote([], limits, nameOf)).toBeNull();
});

it("says only what the steps that picture the shot leave out, a matched keyframe included", () => {
  const limits: ReferenceLimit[] = [
    { step: "keyframe", label: "Keyframe", max_reference_images: 2 },
    { step: "end_frame", label: "End frame", max_reference_images: 2 },
    { step: "video", label: "Video", max_reference_images: 2 },
  ];
  const references: ShotReference[] = [
    { kind: "character", id: "Mara", image: null, steps: ["keyframe", "video"] },
    { kind: "location", id: "Hall", image: null, steps: ["keyframe", "video"] },
    { kind: "shot", id: "shot_01", image: null, steps: [] },
  ];
  const nameOf = ({ kind, id }: ShotReference) => (kind === "shot" ? "Shot 1's keyframe" : id);

  // Without an end frame, the end frame's limit isn't the shot's.
  expect(referenceNote(references, limits, nameOf, ["keyframe", "video"])).toEqual({
    summary: "3 reference images for this shot: the keyframe takes up to 2 and the video takes up to 2.",
    leftOut: ["The keyframe takes only 2, so it leaves out Shot 1's keyframe.", "The video takes only 2, so it leaves out Shot 1's keyframe."],
  });
});

it("asks about a shot's stills by whether it has them, not by their words", () => {
  const shot = { ...blankShot(), id: "shot_02", endFrame: true, lastFrame: "At the window", matchShot: "shot_01" };
  expect(referenceEntries(shot)).toMatchObject({ keyframe: true, last_frame: "yes", match_shot: "shot_01" });
  expect(referenceEntries({ ...shot, lastFrame: "At the door" })).toEqual(referenceEntries(shot));
  // A shot without a keyframe has neither.
  expect(referenceEntries({ ...shot, keyframe: false })).toMatchObject({ keyframe: false, last_frame: "", match_shot: null });
  // Cropped only while it matches a shot.
  expect(referenceEntries({ ...shot, crop: true })).toMatchObject({ crop: true });
  expect(referenceEntries({ ...shot, crop: true, matchShot: "" })).toMatchObject({ crop: false });
});

it("sends a shot as cropped only while it matches one", () => {
  const input = toScriptInput(SCRIPT);
  const [first, second] = input.shots;
  const sent = (shot: typeof second) => fromScriptInput({ ...input, shots: [first, shot] }).shots[1];

  expect(sent({ ...second, matchShot: "shot_01", crop: true })).toMatchObject({ match_shot: "shot_01", crop: true });
  // Kept in the form for when it matches one again, but not sent.
  expect(sent({ ...second, matchShot: "", crop: true })).toMatchObject({ match_shot: null, crop: false });
  expect(toScriptInput({ ...SCRIPT, shots: [SCRIPT.shots[0], { ...SCRIPT.shots[1], match_shot: "shot_01", crop: true }] }).shots[1].crop).toBe(true);
});

it("checks a shot's end frame and the shot it matches", () => {
  const input = toScriptInput(SCRIPT);
  const [first, second] = input.shots;
  const withShots = (...shots: typeof input.shots) => ({ ...input, shots });

  expect(validateScript(withShots(first, { ...second, endFrame: true, lastFrame: " " }))).toBe(
    "Shot 2: describe the last frame it ends on, or take its end frame off",
  );
  expect(validateScript(withShots(first, { ...second, matchShot: "shot_01" }))).toBeNull();
  expect(validateScript(withShots({ ...first, matchShot: "shot_02" }, second))).toBe(
    "Shot 1 matches Shot 2, which comes after it; it can only match an earlier shot",
  );
  expect(validateScript(withShots(first, { ...second, matchShot: "shot_09" }))).toBe(
    "Shot 2: the shot it matches was removed; choose another, or none",
  );
  expect(validateScript(withShots({ ...first, keyframe: false, endFrame: false }, { ...second, matchShot: "shot_01" }))).toBe(
    "Shot 2 matches Shot 1, which has no keyframe; choose another",
  );
  // A shot without a keyframe sends no end frame or match.
  const sent = fromScriptInput(withShots({ ...first, keyframe: false, matchShot: "x" }, second));
  expect(sent.shots[0]).toMatchObject({ keyframe: false, last_frame: "", match_shot: null });
});

it("says when the video model can't take a shot's stills", () => {
  const shot = { ...blankShot(), endFrame: true, lastFrame: "At the window" };
  expect(framesNote(shot, { supports_first_frame: true, supports_last_frame: true })).toBeNull();
  expect(framesNote(shot, { supports_first_frame: true, supports_last_frame: false })).toBe(
    "The video model can't end on a last frame, so the video is made without the end frame.",
  );
  expect(framesNote(shot, { supports_first_frame: false, supports_last_frame: false })).toBe(
    "The video model can't start from a keyframe, so the video is made without it.",
  );
  expect(framesNote({ ...shot, endFrame: false }, { supports_first_frame: true, supports_last_frame: false })).toBeNull();
  expect(framesNote(shot, null)).toBeNull();
});

describe("unsaved changes", () => {
  const STARTED = toScriptInput(SCRIPT);
  const [first, second] = STARTED.shots;
  const [gull] = first.sounds;
  const withFirst = (change: Partial<ShotInput>) => ({ shots: [{ ...first, ...change }, second] });
  const withSecond = (change: Partial<ShotInput>) => ({ shots: [first, { ...second, ...change }] });

  it.each<[string, Partial<ScriptInput>]>([
    // New objects throughout, as the editor makes them when something changes.
    ["as it opened", toScriptInput(SCRIPT)],
    ["with spaces around its words", { summary: " Mara hears the signal. ", ...withFirst({ visual: "The lighthouse at dusk " }) }],
    ["with a shot moved and moved back", { shots: [{ ...first }, { ...second }] }],
    ["with a shot added and removed", { shots: [first, second, blankShot()].slice(0, 2) }],
    ["with an entry's images ticked and unticked", withFirst({ images: { lighthouse: [] } })],
    ["with a last frame typed for an end frame that's off again", withSecond({ endFrame: false, lastFrame: "At the window" })],
    ["with a speaker chosen and the narrator again", withFirst({ lineKind: "narration", speaker: "" })],
  ])("is as it started %s", (_, change) => {
    expect(scriptChanged(STARTED, { ...STARTED, ...change })).toBe(false);
  });

  it.each<[string, Partial<ScriptInput>]>([
    ["other words", withFirst({ visual: "The lighthouse at dawn" })],
    ["a shot added, blank as it is", { shots: [first, second, blankShot()] }],
    ["a shot removed", { shots: [first] }],
    ["its shots in another order", { shots: [second, first] }],
    ["a sound added", withFirst({ sounds: [gull, blankSound()] })],
    ["a sound removed", withFirst({ sounds: [] })],
    ["a line's speaker", withSecond({ speaker: "kane" })],
    ["a character added", withSecond({ characters: ["mara", "kane"] })],
    // As when the script is written again: the shots are other shots, whatever their words.
    ["the same words in new shots", { shots: [{ ...first, id: "shot_03" }, { ...second, id: "shot_04" }] }],
    ["the music's track", { music: { ...STARTED.music, track: "storm" } }],
    // Not a number, which is sent as none is in JSON.
    ["a length that isn't a number", withSecond({ seconds: "soon" })],
  ])("has changed with %s", (_, change) => {
    expect(scriptChanged(STARTED, { ...STARTED, ...change })).toBe(true);
  });

  it("counts characters in another order", () => {
    const both = { ...STARTED, ...withSecond({ characters: ["mara", "kane"] }) };
    expect(scriptChanged(both, { ...STARTED, ...withSecond({ characters: ["kane", "mara"] }) })).toBe(true);
  });

  it("is as it started with a first script's blank shot replaced by another", () => {
    const blank = toScriptInput(null);
    expect(scriptChanged(blank, { ...blank, shots: [blankShot()] })).toBe(false);
  });
});

it("puts an entry ticked again back in its place, and a new one last", () => {
  const started = ["mara", "jonah"];
  const without = toggled(started, started, "mara", false);
  expect(without).toEqual(["jonah"]);
  expect(toggled(started, without, "mara", true)).toEqual(started);

  const added = toggled(started, without, "ada", true);
  expect(added).toEqual(["jonah", "ada"]);
  expect(toggled(started, added, "mara", true)).toEqual(["mara", "jonah", "ada"]);
  // New ones stay in the order they were ticked.
  expect(toggled(started, [...started, "kane"], "ada", true)).toEqual(["mara", "jonah", "kane", "ada"]);
});
