import { describe, expect, it } from "vitest";

import type { Timeline, TimelineEffect, TimelineLine, TimelineShot } from "@/lib/api";
import type { SceneLabels } from "@/lib/numbering";

import { previewNotes } from "./preview-notes";
import { draftOf, effectKey, lineKey, setEffectRemoved, UNPLACED } from "./timeline";

const labels: SceneLabels = {
  shot: (id) => `Shot ${Number(id.slice(5))}`,
  shots: (ids) => ids.map(labels.shot).join(", "),
  effect: (id) => `Effect ${Number(id.slice(4))}`,
};

const line = (fields: Partial<TimelineLine> = {}): TimelineLine => ({
  ...{ start: 0, planned_start: 0, take: 1, seconds: 3, gain_db: 0, lip_synced: false, in_picture: false, planned_seconds: null },
  ...fields,
});
const effect = (id: string, fields: Partial<TimelineEffect> = {}): TimelineEffect => ({
  ...{ id, description: "", start: 0, planned_start: 0, take: 1, seconds: 1, trim_start: 0, trim_end: 0, fade_out: 0 },
  ...{ gain_db: 0, removed: false, in_picture: false, planned_seconds: 1 },
  ...fields,
});
const shot = (id: string, fields: Partial<TimelineShot> = {}): TimelineShot => ({
  ...{ id, start: 0, seconds: 4, clip_seconds: 4, trim_start: 0, trim_end: 0, cut: null },
  ...{ picture_step: "video", picture_take: 1, video_take: 1, line: null, effects: [], sound: null },
  ...fields,
});
const UNFILMED = { picture_take: null, video_take: null };

/** A scene of these shots, with its music and ambience made. */
const scene = (shots: TimelineShot[], fields: Partial<Timeline> = {}): Timeline => {
  const place = { start: 0, end: 12, offset: 0, fade_in: 0, fade_out: 1, gain_db: 0 };
  return {
    ...{ seconds: 12, picture_start: 0, picture_end: 12, card_start: 12, card_end: 12, shots, problems: [] },
    music: { step: "music", take: 1, seconds: 12, loop: false, place },
    ambience: { step: "ambience", take: 1, seconds: 4, loop: true, place },
    editing: {
      ...{ opening: { fade_seconds: 0, black_seconds: 0 }, ending: { fade_seconds: 1, black_seconds: 0 }, cuts: {}, shots: {} },
      ...{ music: UNPLACED, ambience: UNPLACED, end_card: null },
    },
    ...fields,
  };
};

/** What's said of the scene, every shot with a keyframe but those in without, and its video shown once it's made. */
function notes(timeline: Timeline, { without = [], only = null, draft = draftOf(timeline), outOfDate = [], clipBeds = [] }: {
  without?: string[];
  outOfDate?: string[];
  clipBeds?: string[];
  only?: string | null;
  draft?: ReturnType<typeof draftOf>;
} = {}) {
  const files = (made: (shot: TimelineShot) => boolean) =>
    Object.fromEntries(timeline.shots.map((each) => [each.id, made(each) ? `/${each.id}` : null]));
  const shown = {
    pictures: files((each) => each.video_take !== null),
    posters: files((each) => !without.includes(each.id)),
    ...{ outOfDate, clipBeds },
  };
  return previewNotes(timeline, draft, shown, labels, only);
}

describe("previewNotes", () => {
  it("says nothing of a scene with everything made", () => {
    expect(notes(scene([shot("shot_01", { line: line(), effects: [effect("sfx_01")] }), shot("shot_02")]))).toEqual([]);
    expect(notes(scene([shot("shot_01")], { music: null, ambience: null }))).toEqual([]);
  });

  it("names the shots shown by their keyframes until their videos are made", () => {
    const made = shot("shot_03");
    expect(notes(scene([shot("shot_01", UNFILMED), shot("shot_02", UNFILMED)]))).toEqual([
      "Every shot is shown by its keyframe until its video is made.",
    ]);
    expect(notes(scene([shot("shot_01", UNFILMED), shot("shot_02", UNFILMED), made]))).toEqual([
      "Shot 1 and Shot 2 are shown by their keyframes until their videos are made.",
    ]);
    expect(notes(scene([shot("shot_01", UNFILMED), made]))).toEqual([
      "Shot 1 is shown by its keyframe until its video is made.",
    ]);
  });

  it("says what's out of date, which plays as it was", () => {
    // Shot 2's line was rewritten: its old voice still plays, and the new one can last longer.
    const two = scene([shot("shot_01", { line: line() }), shot("shot_02", { ...UNFILMED, line: line() })]);
    expect(notes(two, { outOfDate: [lineKey("shot_02")] })).toEqual([
      "Shot 2 is shown by its keyframe until its video is made.",
      "Out of date, so still as it was before the change: the line of Shot 2.",
      "Shot 2 can still get longer: its video is made long enough for its line.",
    ]);
    const other = scene([shot("shot_01", { effects: [effect("sfx_01")] }), shot("shot_02")]);
    const outOfDate = ["shot_01", "shot_02", effectKey("sfx_01"), "music"];
    expect(notes(other, { outOfDate })).toEqual([
      "Out of date, so still as it was before the change: the pictures of Shot 1 and Shot 2, " +
        "1 sound effect and the music.",
    ]);
  });

  it("says that the clips bring the music and ambience they're made with", () => {
    const none = { music: null, ambience: null };
    expect(notes(scene([shot("shot_01", UNFILMED)], none), { clipBeds: ["ambience"] })).toEqual([
      "Shot 1 is shown by its keyframe until its video is made.",
      "Not made yet, so not heard: the ambience.",
    ]);
    expect(notes(scene([shot("shot_01")], none), { clipBeds: ["ambience"] })).toEqual([]);
  });

  it("says apart which shots have no picture at all", () => {
    const two = scene([shot("shot_01", UNFILMED), shot("shot_02", UNFILMED)]);
    expect(notes(two, { without: ["shot_02"] })).toEqual([
      "Shot 1 is shown by its keyframe until its video is made.",
      "Shot 2 has no picture yet, so the preview says what happens in it.",
    ]);
    expect(notes(two, { without: ["shot_01", "shot_02"] })).toEqual([
      "No shot has a picture yet, so the preview says what happens in each.",
    ]);
    // One without a keyframe that has its video is shown by that.
    expect(notes(scene([shot("shot_01")]), { without: ["shot_01"] })).toEqual([]);
  });

  it("says what isn't heard yet, but for an effect that's removed", () => {
    const { music, ambience } = scene([]);
    const unmade = { music: { ...music!, take: null }, ambience: { ...ambience!, take: null } };
    const effects = [effect("sfx_01", { take: null }), effect("sfx_02", { take: null })];
    const some = scene([shot("shot_01", { line: line({ take: null }), effects }), shot("shot_02", { line: line() })], unmade);
    expect(notes(some)).toEqual([
      "Not made yet, so not heard: the line of Shot 1, 2 sound effects, the ambience and the music.",
    ]);
    expect(notes(some, { draft: setEffectRemoved(draftOf(some), "sfx_01", true) })).toEqual([
      "Not made yet, so not heard: the line of Shot 1, 1 sound effect, the ambience and the music.",
    ]);
    const silent = shot("shot_03");
    const unsaid = (id: string) => shot(id, { line: line({ take: null }) });
    expect(notes(scene([unsaid("shot_01"), unsaid("shot_02"), silent]))).toEqual(["Not made yet, so not heard: every line."]);
    expect(notes(scene([unsaid("shot_01"), unsaid("shot_02"), shot("shot_03", { line: line() })]))).toEqual([
      "Not made yet, so not heard: the lines of Shot 1 and Shot 2.",
    ]);
  });

  it("hears a line and an effect the clip makes once there's a clip", () => {
    const heard = {
      line: line({ take: null, in_picture: true, planned_seconds: 3 }),
      effects: [effect("sfx_01", { take: null, in_picture: true })],
    };
    expect(notes(scene([shot("shot_01", heard)]))).toEqual([]);
    // Its video is as long as its words take, which is known before it's made.
    expect(notes(scene([shot("shot_01", { ...heard, ...UNFILMED })]))).toEqual([
      "Shot 1 is shown by its keyframe until its video is made.",
      "Not made yet, so not heard: the line of Shot 1 and 1 sound effect.",
    ]);
  });

  it("says that a shot with neither its video nor its line made can still get longer", () => {
    const unsaid = { line: line({ take: null, seconds: null }) };
    const shots = [
      shot("shot_01", { ...UNFILMED, ...unsaid }),
      shot("shot_02", { ...UNFILMED, line: line() }),
      shot("shot_03", unsaid),
      shot("shot_04", UNFILMED),
    ];
    expect(notes(scene(shots)).at(-1)).toBe("Shot 1 can still get longer: its video is made long enough for its line.");
    expect(notes(scene([...shots, shot("shot_05", { ...UNFILMED, ...unsaid })])).at(-1)).toBe(
      "Shot 1 and Shot 5 can still get longer: their videos are made long enough for their lines.",
    );
  });

  it("says which clips still wait for their lip sync, playing as they were made", () => {
    const waits = (id: string) => shot(id, { picture_step: "lipsync", picture_take: null, line: line({ lip_synced: true }) });
    expect(notes(scene([waits("shot_01"), shot("shot_02")]))).toEqual(["Shot 1 still waits for its lip sync."]);
    expect(notes(scene([waits("shot_01"), waits("shot_02"), shot("shot_03")]))).toEqual([
      "Shot 1 and Shot 2 still wait for their lip sync.",
    ]);
  });

  it("says nothing of the other shots, the music or the ambience in a shot's own editor", () => {
    const { music } = scene([]);
    const shots = [shot("shot_01", { ...UNFILMED, line: line({ take: null }) }), shot("shot_02", UNFILMED)];
    const unmade = scene(shots, { music: { ...music!, take: null } });
    expect(notes(unmade, { only: "shot_02" })).toEqual(["Shot 2 is shown by its keyframe until its video is made."]);
  });
});
