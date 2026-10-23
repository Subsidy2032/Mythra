import { expect, it } from "vitest";

import type { Script } from "@/lib/api";
import { blankShot, blankSound, fromScriptInput, toScriptInput, validateScript, type ScriptInput } from "@/lib/script-form";

const SCRIPT: Script = {
  summary: "Mara hears the signal.",
  music: { needed: true, description: "", track: "theme", variation_of: null },
  ambience: { needed: true, description: "Surf and wind" },
  shots: [
    {
      id: "shot_01",
      visual: "The lighthouse at dusk",
      camera: "Wide",
      location: "lighthouse",
      characters: [],
      props: [],
      images: {},
      line: "Nobody had lit the lamp in years.",
      speaker: null,
      line_kind: "narration",
      sounds: [{ id: "sfx_01", description: "A gull cries", start_seconds: 0.5, duration_seconds: 1.5, track: null }],
    },
    {
      id: "shot_02",
      visual: "Mara looks up",
      camera: "Close-up",
      location: "lighthouse",
      characters: ["mara"],
      props: [],
      images: { mara: ["side"] },
      line: "Who's there?",
      speaker: "mara",
      line_kind: "dialogue",
      sounds: [],
    },
  ],
  new_characters: [{ id: "kane", name: "Kane", description: "A sailor" }],
  new_locations: [],
  new_props: [],
};

it("goes back to the script it came from, IDs and what the script added included", () => {
  const input = toScriptInput(SCRIPT);
  expect(input.music).toEqual({ mode: "track", description: "", track: "theme" });
  expect(input.ambience.mode).toBe("new");
  expect(input.shots.map((shot) => shot.key)).toEqual([-1, -3]);
  expect(input.shots[0].sounds[0]).toMatchObject({ key: -2, id: "sfx_01", start: "0.5", duration: "1.5", track: "" });
  expect(fromScriptInput(input)).toEqual({ ...SCRIPT, ambience: { needed: true, description: "Surf and wind", track: null } });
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
    music: { mode: "variation", description: " Slower ", track: "theme" },
    ambience: { mode: "none", description: "Surf", track: "" },
    shots: [
      // Narration has no speaker, even if one was chosen before; a track's effect lasts as long as the track.
      { ...first, speaker: "mara", sounds: [{ ...first.sounds[0], track: "creak", description: "" }] },
      // Images of entries the shot no longer shows are dropped.
      { ...second, characters: [], images: { mara: ["side"] } },
    ],
  };
  const script = fromScriptInput(edited);
  expect(script.music).toEqual({ needed: true, description: "Slower", track: null, variation_of: "theme" });
  expect(script.ambience).toEqual({ needed: false, description: "", track: null });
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
  expect(check({ music: { mode: "track", description: "", track: "" } })).toBe("Choose the track the music uses");
  expect(check({ ambience: { mode: "new", description: " ", track: "" } })).toBe("Describe the ambience, or choose none");
  expect(check({ shots: [] })).toBe("A script needs at least one shot");
  expect(check({ shots: [first, { ...second, visual: "" }] })).toBe("Shot 2: describe what it shows");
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
