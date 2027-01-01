import { describe, expect, it } from "vitest";

import type { BedEdit, Editing, EffectEdit, EndCard, ShotEdit, Timeline, TimelineShot } from "@/lib/api";
import { RULES } from "@/test/rules";

import {
  bedPlace,
  cardAt,
  cardBox,
  clock,
  draftOf,
  duckPoints,
  edgeHere,
  editable,
  fadePoints,
  heardSpan,
  history,
  historyOf,
  isChanged,
  itemSpan,
  layOut,
  levelAt,
  lipSyncMoved,
  markHeard,
  markHeardEdge,
  mixPlan,
  moveBed,
  moveEffect,
  moveLine,
  newEndCard,
  peaks,
  pictureAt,
  resetBed,
  removable,
  resetHeard,
  sceneTime,
  setBed,
  setCut,
  setEdge,
  setEffect,
  setEffectRemoved,
  setEffectGain,
  setEndCard,
  setLineGain,
  setSoundGain,
  snap,
  snapTimes,
  toRequest,
  trimBed,
  trimEffect,
  trimShot,
  typedSeconds,
  UNPLACED,
  type Draft,
  type DraftEditing,
  type Item,
  type PlannedSound,
} from "./timeline";

// The scene's editing as saved, by shot and video take, and as the editor changes it, by shot and effect.
const SAVED: Editing = {
  opening: { fade_seconds: 0, black_seconds: 0 },
  ending: { fade_seconds: 1, black_seconds: 0 },
  cuts: {},
  shots: {},
  music: UNPLACED,
  ambience: UNPLACED,
  end_card: null,
};
const EDITING: DraftEditing = {
  opening: SAVED.opening,
  ending: SAVED.ending,
  cuts: {},
  shots: {},
  effects: {},
  music: UNPLACED,
  ambience: UNPLACED,
  end_card: null,
};

const UNTRIMMED = { trim_start: 0, trim_end: 0, fade_out: 0, gain_db: 0, removed: false, in_picture: false, planned_seconds: 0 };
// A shot's and an effect's edit as saved, changing nothing but what's given.
const shotEdit = (fields: Partial<ShotEdit>): ShotEdit => ({
  ...{ trim_start_seconds: 0, trim_end_seconds: 0, line_start_seconds: null, line_gain_db: 0, sound_gain_db: 0, effects: {} },
  ...{ line_heard: null, effects_heard: {}, effects_removed: [] },
  ...fields,
});
const effectEdit = (fields: Partial<EffectEdit>): EffectEdit => ({
  ...{ start_seconds: null, trim_start_seconds: 0, trim_end_seconds: 0, fade_out_seconds: 0, gain_db: 0, removed: false },
  ...fields,
});

function shot(id: string, fields: Partial<TimelineShot> = {}): TimelineShot {
  return {
    ...{ id, start: 0, seconds: 4, clip_seconds: 4, trim_start: 0, trim_end: 0, cut: null },
    ...{ picture_step: "video", picture_take: 1, video_take: 1, line: null, effects: [], sound: null },
    ...fields,
  };
}

// Three shots of 4 s: a narrated line from 0.5 s with thunder at 1 s, a door that slams at 3 s, and a lip-synced line.
const SCENE: Timeline = {
  seconds: 12,
  picture_start: 0,
  picture_end: 12,
  card_start: 12,
  card_end: 12,
  shots: [
    shot("shot_01", {
      line: { start: 0.5, planned_start: 0.5, take: 1, seconds: 3, gain_db: 0, lip_synced: false, in_picture: false, planned_seconds: null },
      effects: [{ id: "sfx_01", description: "Thunder", start: 1, planned_start: 1, take: 1, seconds: 2, ...UNTRIMMED }],
    }),
    shot("shot_02", { effects: [{ id: "sfx_02", description: "A door slams", start: 3, planned_start: 3, take: 1, seconds: 1, ...UNTRIMMED }] }),
    shot("shot_03", { line: { start: 0, planned_start: 0, take: 1, seconds: 3, gain_db: 0, lip_synced: true, in_picture: false, planned_seconds: null } }),
  ],
  music: { step: "music", take: 1, seconds: 12, loop: false, place: { start: 0, end: 12, offset: 0, fade_in: 0, fade_out: 1, gain_db: 0 } },
  ambience: { step: "ambience", take: 1, seconds: 4.5, loop: true, place: { start: 0, end: 12, offset: 0, fade_in: 0, fade_out: 1, gain_db: 0 } },
  editing: SAVED,
  problems: [],
};

const draft = draftOf(SCENE);
const shotEditOf = (changed: Draft) => changed.editing.shots.shot_01;
const edited = (editing: Partial<DraftEditing>): Draft => ({ ...draft, editing: { ...EDITING, ...editing } });
const bed = (fields: Partial<BedEdit>): BedEdit => ({ ...UNPLACED, ...fields });
const starts = (editing: DraftEditing) => layOut(SCENE, editing, RULES).shots.map((each) => [each.start, each.seconds, each.offset]);

describe("layOut", () => {
  it("plays the shots back to back", () => {
    expect(starts(EDITING)).toEqual([[0, 4, 0], [4, 4, 0], [8, 4, 0]]);
    expect(layOut(SCENE, EDITING, RULES)).toMatchObject({ pictureStart: 0, pictureEnd: 12, seconds: 12 });
  });

  it("overlaps a dissolve, and adds the black held before and after", () => {
    const editing: DraftEditing = {
      ...EDITING,
      opening: { fade_seconds: 0, black_seconds: 1 },
      ending: { fade_seconds: 1, black_seconds: 2 },
      cuts: { shot_02: { kind: "dissolve", seconds: 1 }, shot_03: { kind: "fade_black", seconds: 1 } },
    };
    expect(starts(editing)).toEqual([[1, 4, 0], [4, 4, 0], [8, 4, 0]]);
    expect(layOut(SCENE, editing, RULES)).toMatchObject({ pictureStart: 1, pictureEnd: 12, seconds: 14 });
  });

  it("plays a trimmed shot from its offset, for what's left of it", () => {
    const editing: DraftEditing = { ...EDITING, shots: { shot_01: { trim_start_seconds: 0.5, trim_end_seconds: 0, line_gain_db: 0, sound_gain_db: 0 } } };
    const layout = layOut(SCENE, editing, RULES);
    expect(starts(editing)).toEqual([[0, 3.5, 0.5], [3.5, 4, 0], [7.5, 4, 0]]);
    // The line, 0.5 s into the clip, is heard as the shot starts.
    expect(sceneTime(layout.shots[0], 0.5)).toBe(0);
  });
});

describe("draftOf", () => {
  it("edits what's set for the video takes the scene plays", () => {
    const scene: Timeline = {
      ...SCENE,
      shots: [
        shot("shot_01", {
          trim_end: 0.5,
          line: { start: 0.5, planned_start: 0.5, take: 2, seconds: 3, gain_db: -3, lip_synced: false, in_picture: false, planned_seconds: null },
          effects: [{ id: "sfx_01", description: "Thunder", start: 1, planned_start: 1, take: 1, seconds: 2, ...UNTRIMMED, gain_db: 4 }],
        }),
        shot("shot_02", {
          effects: [{ id: "sfx_02", description: "A door slams", start: 3, planned_start: 3, take: 1, seconds: 1, ...UNTRIMMED, removed: true }],
        }),
      ],
    };
    expect(draftOf(scene).editing).toMatchObject({
      shots: { shot_01: { trim_start_seconds: 0, trim_end_seconds: 0.5, line_gain_db: -3 } },
      effects: {
        sfx_01: { trim_start_seconds: 0, trim_end_seconds: 0, fade_out_seconds: 0, gain_db: 4, removed: false },
        sfx_02: { trim_start_seconds: 0, trim_end_seconds: 0, fade_out_seconds: 0, gain_db: 0, removed: true },
      },
    });
  });
});

describe("a shot without a video take", () => {
  const unmade: Timeline = {
    ...SCENE,
    shots: [shot("shot_01", { video_take: null, effects: [{ id: "sfx_01", description: "Thunder", start: 1, planned_start: 1, take: null, seconds: 2, ...UNTRIMMED }] })],
  };
  const start = draftOf(unmade);

  it("can't be edited, having nothing for an edit to belong to", () => {
    expect(trimShot(unmade, start, RULES, "shot_01", "end", 1)).toBe(start);
    expect(trimEffect(unmade, start, RULES, "sfx_01", "end", -1, 2)).toBe(start);
    expect(moveEffect(unmade, start, "sfx_01", 2)).toBe(start);
    expect(editable(unmade, { effect: "sfx_01" })).toBe(false);
    expect(editable(SCENE, { shot: "shot_01" })).toBe(true);
    expect(toRequest(unmade, setEffectRemoved(start, "sfx_01", true)).editing.shots).toEqual({});
  });
});

describe("trimShot", () => {
  const trims = (changed: Draft, id: string) => [changed.editing.shots[id].trim_start_seconds, changed.editing.shots[id].trim_end_seconds];

  it("stops at the shot's line", () => {
    expect(trims(trimShot(SCENE, draft, RULES, "shot_01", "start", 2), "shot_01")).toEqual([0.5, 0]);
    expect(trims(trimShot(SCENE, draft, RULES, "shot_01", "end", 2), "shot_01")).toEqual([0, 0.5]);
  });

  it("stops at an effect, which has to start in what's played", () => {
    expect(trims(trimShot(SCENE, draft, RULES, "shot_02", "end", 2), "shot_02")).toEqual([0, 0.999]);
    expect(trims(trimShot(SCENE, draft, RULES, "shot_02", "start", 3.9), "shot_02")).toEqual([3, 0]);
  });

  it("leaves a shot its shortest length", () => {
    const silent: Timeline = { ...SCENE, shots: [shot("shot_01")] };
    const once = trimShot(silent, draftOf(silent), RULES, "shot_01", "start", 9);
    expect(trims(once, "shot_01")).toEqual([3.5, 0]);
    expect(trims(trimShot(silent, once, RULES, "shot_01", "end", 2), "shot_01")).toEqual([3.5, 0]);
    expect(trims(trimShot(silent, draftOf(silent), RULES, "shot_01", "start", -1), "shot_01")).toEqual([0, 0]);
  });
});

describe("moving lines and effects", () => {
  it("keeps a line within what its shot plays", () => {
    expect(moveLine(SCENE, draft, "shot_01", 0.25).lineStarts.shot_01).toBe(0.25);
    expect(moveLine(SCENE, draft, "shot_01", 3).lineStarts.shot_01).toBe(1);
    expect(moveLine(SCENE, draft, "shot_01", -1).lineStarts.shot_01).toBe(0);
    const trimmed = trimShot(SCENE, moveLine(SCENE, draft, "shot_01", 0), RULES, "shot_01", "end", 0.5);
    expect(moveLine(SCENE, trimmed, "shot_01", 3).lineStarts.shot_01).toBe(0.5);
    expect(moveLine(SCENE, draft, "shot_02", 1)).toBe(draft);
  });

  it("keeps an effect starting within what its shot plays", () => {
    expect(moveEffect(SCENE, draft, "sfx_02", 1.2345).effectStarts.sfx_02).toBe(1.235);
    expect(moveEffect(SCENE, draft, "sfx_02", 9).effectStarts.sfx_02).toBe(3.999);
    const trimmed = trimShot(SCENE, moveEffect(SCENE, draft, "sfx_02", 2), RULES, "shot_02", "start", 1);
    expect(moveEffect(SCENE, trimmed, "sfx_02", 0).effectStarts.sfx_02).toBe(1);
  });

  it("keeps levels within their range", () => {
    expect(setLineGain(draft, RULES, "shot_01", -6.04).editing.shots.shot_01.line_gain_db).toBe(-6);
    expect(setEffectGain(draft, RULES, "sfx_01", 50).editing.effects.sfx_01.gain_db).toBe(12);
    expect(setBed(draft, RULES, "music", { gain_db: -90, fade_out_seconds: 30 }).editing.music).toMatchObject({
      gain_db: -40,
      fade_out_seconds: 10,
    });
  });
});

describe("shortening an effect", () => {
  const cut = (changed: Draft, id: string) => {
    const { trim_start_seconds, trim_end_seconds } = changed.editing.effects[id];
    return [trim_start_seconds, trim_end_seconds, changed.effectStarts[id]];
  };

  it("cuts its end off by dragging it earlier, and gives it back", () => {
    const shorter = trimEffect(SCENE, draft, RULES, "sfx_01", "end", -0.75, 2);
    expect(cut(shorter, "sfx_01")).toEqual([0, 0.75, 1]);
    expect(cut(trimEffect(SCENE, shorter, RULES, "sfx_01", "end", 3, 2), "sfx_01")).toEqual([0, 0, 1]);
    // It keeps the least an effect can be.
    expect(cut(trimEffect(SCENE, draft, RULES, "sfx_01", "end", -9, 2), "sfx_01")).toEqual([0, 1.9, 1]);
  });

  it("keeps its sound where it is when its start is cut off", () => {
    const later = trimEffect(SCENE, draft, RULES, "sfx_01", "start", 0.5, 2);
    expect(cut(later, "sfx_01")).toEqual([0.5, 0, 1.5]);
    // Back out to where its sound starts, and no further.
    expect(cut(trimEffect(SCENE, later, RULES, "sfx_01", "start", -2, 2), "sfx_01")).toEqual([0, 0, 1]);
    // The door slams a second before its shot ends, so its start can't go past that.
    expect(cut(trimEffect(SCENE, draft, RULES, "sfx_02", "start", 5, 4), "sfx_02")).toEqual([0.999, 0, 3.999]);
  });

  it("holds typed trims to what's left of it, and its fade to the longest", () => {
    const typed = setEffect(draft, RULES, "sfx_01", { trim_start_seconds: 1.5, fade_out_seconds: 60 }, 2);
    expect(typed.editing.effects.sfx_01).toEqual({
      trim_start_seconds: 1.5,
      trim_end_seconds: 0,
      fade_out_seconds: 10,
      gain_db: 0,
      removed: false,
    });
    expect(setEffect(typed, RULES, "sfx_01", { trim_end_seconds: 1 }, 2).editing.effects.sfx_01).toMatchObject({
      trim_start_seconds: 1.5,
      trim_end_seconds: 0.4,
    });
    expect(setEffect(typed, RULES, "sfx_01", { trim_start_seconds: 5 }, 2).editing.effects.sfx_01.trim_start_seconds).toBe(1.9);
  });

  it("plays what's left of it, fading out", () => {
    const changed = setEffect(draft, RULES, "sfx_01", { trim_start_seconds: 0.25, trim_end_seconds: 1, fade_out_seconds: 0.5 }, 2);
    const thunder = mixPlan(SCENE, changed, RULES).sounds.find((sound) => sound.key === "effect/sfx_01");
    expect(thunder).toMatchObject({ start: 1, offset: 0.25, cut: 1, tail: 0.5, end: null });
    expect(toRequest(SCENE, changed).editing.shots).toEqual({
      shot_01: { 1: shotEdit({ effects: { sfx_01: effectEdit({ trim_start_seconds: 0.25, trim_end_seconds: 1, fade_out_seconds: 0.5 }) } }) },
    });
  });
});

describe("removing an effect", () => {
  it("leaves it out of what's heard, keeping what's set about it to put it back", () => {
    const louder = setEffectGain(draft, RULES, "sfx_02", 6);
    const removed = setEffectRemoved(louder, "sfx_02", true);
    expect(mixPlan(SCENE, removed, RULES).sounds.map((sound) => sound.key)).not.toContain("effect/sfx_02");
    expect(toRequest(SCENE, removed).editing.shots).toEqual({
      shot_02: { 1: shotEdit({ effects: { sfx_02: effectEdit({ gain_db: 6, removed: true }) } }) },
    });
    const back = setEffectRemoved(removed, "sfx_02", false);
    expect(back.editing.effects).toEqual(louder.editing.effects);
    // Typed values keep it removed.
    expect(setEffectGain(removed, RULES, "sfx_02", 3).editing.effects.sfx_02.removed).toBe(true);
  });

  it("lets its shot be trimmed past it", () => {
    // The door slams 3 s into shot_02's 4 s clip, which holds a trim of its end to 1 s, until it's removed.
    const trim = (changed: Draft) => trimShot(SCENE, changed, RULES, "shot_02", "end", 2).editing.shots.shot_02.trim_end_seconds;
    expect(trim(draft)).toBe(0.999);
    expect(trim(setEffectRemoved(draft, "sfx_02", true))).toBe(2);
  });

  it("isn't asked for when put back as it was", () => {
    const back = setEffectRemoved(setEffectRemoved(draft, "sfx_02", true), "sfx_02", false);
    expect(toRequest(SCENE, back).editing.shots).toEqual({});
  });
});

describe("bedPlace", () => {
  const layout = layOut(SCENE, EDITING, RULES);

  it("is under the whole picture, fading with it, until it's placed", () => {
    expect(bedPlace(layout, EDITING, "music", RULES)).toEqual({ start: 0, end: 12, offset: 0, fade_in: 0, fade_out: 1, gain_db: 0 });
  });

  it("fades over the default where it comes in or goes out at a time of its own", () => {
    const editing = { ...EDITING, music: bed({ start_seconds: 2, end_seconds: 9, offset_seconds: 1.5, fade_out_seconds: 3 }) };
    expect(bedPlace(layout, editing, "music", RULES)).toEqual({ start: 2, end: 9, offset: 1.5, fade_in: 1, fade_out: 3, gain_db: 0 });
  });
});

describe("moveBed", () => {
  it("moves music later, and brings it back to follow the picture", () => {
    const later = moveBed(SCENE, draft, RULES, "music", 2);
    expect(later.editing.music).toMatchObject({ start_seconds: 2, end_seconds: null, offset_seconds: 0 });
    expect(moveBed(SCENE, later, RULES, "music", -2).editing.music).toEqual(UNPLACED);
  });

  it("leaves the start of music behind when it's moved before the picture, and brings it back first", () => {
    const earlier = moveBed(SCENE, draft, RULES, "music", -1.5);
    expect(earlier.editing.music).toMatchObject({ start_seconds: null, offset_seconds: 1.5 });
    expect(moveBed(SCENE, earlier, RULES, "music", 2).editing.music).toMatchObject({ start_seconds: 0.5, offset_seconds: 0 });
  });

  it("moves both ends of music whose end is set", () => {
    const placed = edited({ music: bed({ start_seconds: 2, end_seconds: 6 }) });
    expect(moveBed(SCENE, placed, RULES, "music", 1).editing.music).toMatchObject({ start_seconds: 3, end_seconds: 7 });
    // At the picture's start it follows it again, with a second of its start left behind.
    expect(moveBed(SCENE, placed, RULES, "music", -3).editing.music).toMatchObject({ start_seconds: null, end_seconds: 4, offset_seconds: 1 });
  });

  it("slides a looped ambience under the picture, coming round with its loop", () => {
    // 4.5 s with half a second of crossfade comes round every 4 s.
    expect(moveBed(SCENE, draft, RULES, "ambience", -1).editing.ambience).toMatchObject({ start_seconds: null, offset_seconds: 1 });
    expect(moveBed(SCENE, draft, RULES, "ambience", 1).editing.ambience.offset_seconds).toBe(3);
    expect(moveBed(SCENE, draft, RULES, "ambience", -4).editing.ambience.offset_seconds).toBe(0);
  });
});

describe("trimBed", () => {
  it("shortens music from its end, and lets it follow the picture's end again", () => {
    const shorter = trimBed(SCENE, draft, RULES, "music", "end", 9);
    expect(shorter.editing.music).toMatchObject({ start_seconds: null, end_seconds: 9 });
    expect(trimBed(SCENE, shorter, RULES, "music", "end", 30).editing.music).toEqual(UNPLACED);
    expect(trimBed(SCENE, draft, RULES, "music", "end", -5).editing.music.end_seconds).toBe(0.1);
  });

  it("ends music with the picture when an end card is held after it, and lets it follow the card's end again", () => {
    // Held for 3 s after the picture's end at 12 s, the card ends at 15 s.
    const held = edited({ end_card: newEndCard("logo") });
    expect(trimBed(SCENE, held, RULES, "music", "end", 12).editing.music.end_seconds).toBe(12);
    expect(trimBed(SCENE, held, RULES, "music", "end", 15).editing.music.end_seconds).toBeNull();
    // As "End here" does; its file lasts 20 s.
    const here = (time: number) => edgeHere(SCENE, held, RULES, { kind: "bed", bed: "music" }, "end", time, { music: 20 });
    expect(here(12).editing.music.end_seconds).toBe(12);
    expect(here(15).editing.music.end_seconds).toBeNull();
  });

  it("keeps the sound where it is when the start is trimmed", () => {
    const later = trimBed(SCENE, draft, RULES, "music", "start", 3);
    expect(later.editing.music).toMatchObject({ start_seconds: 3, offset_seconds: 3 });
    // Back out to where its file starts, and no further.
    expect(trimBed(SCENE, later, RULES, "music", "start", 1).editing.music).toMatchObject({ start_seconds: 1, offset_seconds: 1 });
    const moved = moveBed(SCENE, draft, RULES, "music", 2);
    expect(trimBed(SCENE, moved, RULES, "music", "start", 0).editing.music).toMatchObject({ start_seconds: 2, offset_seconds: 0 });
  });

  it("lets a looped ambience come in anywhere", () => {
    const later = trimBed(SCENE, draft, RULES, "ambience", "start", 5);
    expect(later.editing.ambience).toMatchObject({ start_seconds: 5, offset_seconds: 1 });
    expect(resetBed(later, "ambience").editing.ambience).toEqual(UNPLACED);
  });
});

describe("edgeHere", () => {
  const here = (item: Parameters<typeof edgeHere>[3], side: "start" | "end", time: number, from = draft) =>
    edgeHere(SCENE, from, RULES, item, side, time);

  it("cuts a shot at the time inside it, gives back what was cut at one outside, and can't move it", () => {
    const silent: Timeline = { ...SCENE, shots: [shot("shot_01"), shot("shot_02")] };
    const from = draftOf(silent);
    const item = { kind: "shot", shot: "shot_02" } as const;
    const cut = (side: "start" | "end", time: number, on = from) => edgeHere(silent, on, RULES, item, side, time).editing.shots.shot_02;
    expect(cut("start", 5)).toMatchObject({ trim_start_seconds: 1, trim_end_seconds: 0 });
    expect(cut("end", 7.5)).toMatchObject({ trim_start_seconds: 0, trim_end_seconds: 0.5 });
    // Shot 2 plays 4-8 s of the scene; cut by 1 s at each end, it plays 4-6 s.
    const both = trimShot(silent, trimShot(silent, from, RULES, "shot_02", "start", 1), RULES, "shot_02", "end", 1);
    expect(cut("start", 3.5, both)).toMatchObject({ trim_start_seconds: 0.5, trim_end_seconds: 1 });
    expect(cut("end", 6.5, both)).toMatchObject({ trim_start_seconds: 1, trim_end_seconds: 0.5 });
    expect(cut("end", 9, both)).toMatchObject({ trim_start_seconds: 1, trim_end_seconds: 0 });
    // Nothing was cut to give back, and past its other edge it would have to move.
    expect(edgeHere(silent, from, RULES, item, "start", 3)).toBe(from);
    expect(edgeHere(silent, from, RULES, item, "end", 8.5)).toBe(from);
    expect(edgeHere(silent, both, RULES, item, "start", 6)).toBe(both);
    expect(edgeHere(silent, both, RULES, item, "end", 4)).toBe(both);
    // A shot's line stops a cut, so nothing changes where it would run into it.
    expect(here({ kind: "shot", shot: "shot_03" }, "start", 9)).toBe(draft);
  });

  it("moves a line, which plays whole, to start or to end at the time", () => {
    // Shot 1's line lasts 3 s of its 4.
    expect(here({ kind: "line", shot: "shot_01" }, "start", 0.75).lineStarts.shot_01).toBe(0.75);
    expect(here({ kind: "line", shot: "shot_01" }, "end", 3.25).lineStarts.shot_01).toBe(0.25);
    expect(here({ kind: "line", shot: "shot_01" }, "start", 0.5)).toBe(draft);
    // In shot 3, which starts at 8 s.
    expect(here({ kind: "line", shot: "shot_03" }, "start", 8.5).lineStarts.shot_03).toBe(0.5);
  });

  it("cuts an effect at a time inside it, keeping its sound where it is", () => {
    // The thunder plays from 1 s to 3 s.
    const later = here({ kind: "effect", effect: "sfx_01" }, "start", 1.5);
    expect([later.effectStarts.sfx_01, later.editing.effects.sfx_01.trim_start_seconds]).toEqual([1.5, 0.5]);
    const shorter = here({ kind: "effect", effect: "sfx_01" }, "end", 2.25);
    expect([shorter.effectStarts.sfx_01, shorter.editing.effects.sfx_01.trim_end_seconds]).toEqual([1, 0.75]);
  });

  it("gives an effect back what was cut at a time outside it, keeping its other edge", () => {
    const thunder = { kind: "effect", effect: "sfx_01" } as const;
    const placed = (from: Draft) => {
      const edit = from.editing.effects.sfx_01;
      return [from.effectStarts.sfx_01 ?? 1, edit?.trim_start_seconds ?? 0, edit?.trim_end_seconds ?? 0];
    };
    // Cut to play 1.5-2.25 s, at 0.5 s and 0.75 s into its 2 s sound.
    const cut = setEffect(draft, RULES, "sfx_01", { trim_start_seconds: 0.5, trim_end_seconds: 0.75 }, 2);
    const cutLater = { ...cut, effectStarts: { ...cut.effectStarts, sfx_01: 1.5 } };
    expect(placed(here(thunder, "start", 1.25, cutLater))).toEqual([1.25, 0.25, 0.75]);
    expect(placed(here(thunder, "end", 2.75, cutLater))).toEqual([1.5, 0.5, 0.25]);
    // Before its sound starts, the sound comes with the start, and the end stays.
    expect(placed(here(thunder, "start", 0.5, cutLater))).toEqual([0.5, 0, 0.25]);
    // Its whole sound is too short to reach from there to its end, so the end gives way.
    expect(placed(here(thunder, "start", 0.25))).toEqual([0.25, 0, 0]);
    expect(placed(here(thunder, "end", 3.5))).toEqual([1.5, 0, 0]);
    expect(here(thunder, "start", 1)).toBe(draft);
  });

  it("moves an effect to start or to end at a time past its other edge", () => {
    expect(here({ kind: "effect", effect: "sfx_01" }, "start", 3.5).effectStarts.sfx_01).toBe(3.5);
    // The door slams in shot 2, at 7 s of the scene; what's left of a shortened one is what ends there.
    const shortened = setEffect(draft, RULES, "sfx_02", { trim_end_seconds: 0.5 }, 1);
    expect(here({ kind: "effect", effect: "sfx_02" }, "end", 6, shortened).effectStarts.sfx_02).toBe(1.5);
  });

  it("cuts the music at a time inside it", () => {
    expect(here({ kind: "bed", bed: "music" }, "start", 3).editing.music).toMatchObject({ start_seconds: 3, offset_seconds: 3 });
    expect(here({ kind: "bed", bed: "music" }, "end", 9).editing.music).toMatchObject({ start_seconds: null, end_seconds: 9 });
  });

  it("gives the music back what was cut, or takes it further, keeping its other edge", () => {
    const short = edited({ music: bed({ start_seconds: 4, end_seconds: 8, offset_seconds: 3 }) });
    expect(here({ kind: "bed", bed: "music" }, "start", 2, short).editing.music).toMatchObject({ start_seconds: 2, end_seconds: 8, offset_seconds: 1 });
    expect(here({ kind: "bed", bed: "music" }, "end", 10, short).editing.music).toMatchObject({ start_seconds: 4, end_seconds: 10, offset_seconds: 3 });
    // Before its file starts, the file comes with the start.
    expect(here({ kind: "bed", bed: "music" }, "start", 0.5, short).editing.music).toMatchObject({ start_seconds: 0.5, end_seconds: 8, offset_seconds: 0 });
    // Music whose file is shorter than where it's put ends where the file does: 5 s of it, here, so it starts later.
    const ended = edgeHere(SCENE, draft, RULES, { kind: "bed", bed: "music" }, "end", 7, { music: 5 });
    expect(ended.editing.music).toMatchObject({ start_seconds: 2, end_seconds: 7, offset_seconds: 0 });
  });

  it("moves the music to start or to end at a time past its other edge", () => {
    const short = edited({ music: bed({ start_seconds: 4, end_seconds: 8 }) });
    expect(here({ kind: "bed", bed: "music" }, "start", 9, short).editing.music).toMatchObject({ start_seconds: 9 });
    const later = edited({ music: bed({ start_seconds: 6, end_seconds: 8 }) });
    expect(here({ kind: "bed", bed: "music" }, "end", 5, later).editing.music).toMatchObject({ start_seconds: 3, end_seconds: 5 });
  });

  it("brings a looped ambience in, or takes it out, at the time, keeping its other edge", () => {
    expect(here({ kind: "bed", bed: "ambience" }, "start", 5).editing.ambience).toMatchObject({ start_seconds: 5, offset_seconds: 1 });
    expect(here({ kind: "bed", bed: "ambience" }, "end", 10).editing.ambience).toMatchObject({ start_seconds: null, end_seconds: 10 });
    const short = edited({ ambience: bed({ start_seconds: 2, end_seconds: 4 }) });
    expect(here({ kind: "bed", bed: "ambience" }, "end", 9, short).editing.ambience).toMatchObject({ start_seconds: 2, end_seconds: 9 });
    expect(here({ kind: "bed", bed: "ambience" }, "start", 6, short).editing.ambience).toMatchObject({ start_seconds: 6, end_seconds: 8 });
  });
});

describe("itemSpan", () => {
  it("says where each thing plays in the scene", () => {
    const span = (item: Item, from = draft) => itemSpan(SCENE, from, RULES, item);
    expect(span({ kind: "shot", shot: "shot_02" })).toEqual([4, 8]);
    expect(span({ kind: "line", shot: "shot_03" })).toEqual([8, 11]);
    expect(span({ kind: "effect", effect: "sfx_02" })).toEqual([7, 8]);
    expect(span({ kind: "bed", bed: "music" })).toEqual([0, 12]);
    expect(span({ kind: "end_card" })).toBeNull();
    // The thunder comes sooner when the start of its shot is cut, and lasts as long as what's left of it.
    const cut = setEffect(trimShot(SCENE, draft, RULES, "shot_01", "start", 0.5), RULES, "sfx_01", { trim_end_seconds: 0.5 }, 2);
    expect(span({ kind: "effect", effect: "sfx_01" }, cut)).toEqual([0.5, 2]);
    // Music is heard until its file ends.
    expect(itemSpan(SCENE, draft, RULES, { kind: "bed", bed: "music" }, { music: 5 })).toEqual([0, 5]);
  });
});

describe("snapTimes", () => {
  const times = (item: Item, from = draft, options: Parameters<typeof snapTimes>[4] = {}, scene = SCENE) =>
    [...new Set(snapTimes(scene, from, RULES, item, options))].sort((one, other) => one - other);
  const thunder = { kind: "effect", effect: "sfx_01" } as const;

  it("are the playhead, the cuts and the other blocks' edges", () => {
    // Not the thunder's own, at 1 s and 3 s.
    expect(times(thunder, draft, { playhead: 2.3454 })).toEqual([0, 0.5, 2.345, 3.5, 4, 7, 8, 11, 12]);
    // The door, which slams at 7 s, is removed.
    expect(times(thunder, setEffectRemoved(draft, "sfx_02", true))).toEqual([0, 0.5, 3.5, 4, 8, 11, 12]);
    // In the shot's own editor, only what it shows.
    expect(times(thunder, draft, { only: "shot_01", playhead: 2.3454 })).toEqual([0, 0.5, 2.345, 3.5, 4]);
  });

  it("leave out what moves along with a shot's end or the end card's", () => {
    const shotTwo = { kind: "shot", shot: "shot_02" } as const;
    const music = bed({ end_seconds: 9 });
    // The shot after it, and the ambience, which goes out with the picture; the music has an end of its own.
    expect(times(shotTwo, edited({ music }))).toEqual([0, 0.5, 1, 3, 3.5, 4, 7, 8, 9]);
    // The end card comes in a second before the picture's end, at 11 s, wherever that goes.
    const over = { ...newEndCard("logo"), over_seconds: 1 };
    expect(times(shotTwo, edited({ music, end_card: over }))).toEqual([0, 0.5, 1, 3, 3.5, 4, 7, 8, 9]);
    // The end card's own end, at 15 s, takes the scene's, and the music's and ambience's, with it.
    expect(times({ kind: "end_card" }, edited({ end_card: newEndCard("logo") }))).toEqual([0, 0.5, 1, 3, 3.5, 4, 7, 8, 11, 12]);
  });

  it("have the end of an effect that rings on past the picture, for the last shot's end", () => {
    // The door slams 3 s into the last shot, at 7 s of the scene, and rings on until 8 s, with the shot cut to 7.5 s.
    const scene: Timeline = { ...SCENE, shots: SCENE.shots.slice(0, 2), music: null, ambience: null };
    const cut = trimShot(scene, draftOf(scene), RULES, "shot_02", "end", 0.5);
    expect(times({ kind: "shot", shot: "shot_02" }, cut, {}, scene)).toEqual([0, 0.5, 1, 3, 3.5, 4, 7, 8]);
  });
});

describe("snap", () => {
  // The thunder, which plays from 1 s to 3 s, dragged by delta seconds.
  const dragged = (times: number[], delta: number) => {
    const thunder = (from: Draft) => itemSpan(SCENE, from, RULES, { kind: "effect", effect: "sfx_01" })!;
    const { draft: to, at } = snap((by) => moveEffect(SCENE, draft, "sfx_01", 1 + by), thunder, times, delta, 0.1);
    return [to.effectStarts.sfx_01, at];
  };

  it("puts whichever edge is near a time exactly there", () => {
    expect(dragged([4], 0.95)).toEqual([2, 4]);
    expect(dragged([2.345], 1.3)).toEqual([2.345, 2.345]);
  });

  it("takes the nearest of two", () => {
    expect(dragged([2.05, 3.97], 0.99)).toEqual([1.97, 3.97]);
  });

  it("leaves it where it's dragged to when nothing's near", () => {
    expect(dragged([4], 0.7)).toEqual([1.7, null]);
    expect(dragged([], 0.95)).toEqual([1.95, null]);
  });

  it("stays within the limits", () => {
    // It has to start before its shot's end, at 4 s, so it can't start there.
    expect(dragged([4], 3)).toEqual([3.999, null]);
    expect(dragged([4], 2.95)).toEqual([3.95, null]);
  });

  it("catches music by where its start lands, not by an end that stays with the picture", () => {
    // With 1.5 s of its start left behind, which come back before it starts any later.
    const from = edited({ music: bed({ offset_seconds: 1.5 }) });
    const music = (to: Draft) => itemSpan(SCENE, to, RULES, { kind: "bed", bed: "music" }, { music: 20 })!;
    const caught = snap((by) => moveBed(SCENE, from, RULES, "music", by), music, [0.5, 12], 1.97, 0.1);
    expect(caught.at).toBe(0.5);
    expect(caught.draft.editing.music).toMatchObject({ start_seconds: 0.5, end_seconds: null, offset_seconds: 0 });
  });

  it("trims a shot's end to a time", () => {
    const silent: Timeline = { ...SCENE, shots: [shot("shot_01"), shot("shot_02")] };
    const end = (from: Draft) => [itemSpan(silent, from, RULES, { kind: "shot", shot: "shot_02" })![1]];
    const trim = (by: number) => trimShot(silent, draftOf(silent), RULES, "shot_02", "end", -by);
    const caught = snap(trim, end, [6.4], -1.65, 0.1);
    expect(caught.at).toBe(6.4);
    expect(caught.draft.editing.shots.shot_02.trim_end_seconds).toBe(1.6);
  });
});

describe("transitions", () => {
  it("sets a cut, and removes it for a straight one", () => {
    const dissolved = setCut(draft, RULES, "shot_02", { kind: "dissolve", seconds: 9 });
    expect(dissolved.editing.cuts).toEqual({ shot_02: { kind: "dissolve", seconds: 3 } });
    expect(setCut(dissolved, RULES, "shot_02", { kind: "cut", seconds: 1 }).editing.cuts).toEqual({});
  });

  it("keeps the scene's fades and black within their limits", () => {
    expect(setEdge(draft, RULES, "opening", { fade_seconds: 9, black_seconds: 9 }).editing.opening).toEqual({
      fade_seconds: 3,
      black_seconds: 5,
    });
    expect(setEdge(draft, RULES, "ending", { fade_seconds: -1 }).editing.ending).toEqual({ fade_seconds: 0, black_seconds: 0 });
  });
});

describe("saving", () => {
  it("sends nothing but the editing for a scene left as it is", () => {
    expect(toRequest(SCENE, draft)).toEqual({ editing: SAVED });
    expect(isChanged(SCENE, draft)).toBe(false);
  });

  it("puts what's edited about each shot under its video take, leaving out what changes nothing", () => {
    let changed = moveEffect(SCENE, moveLine(SCENE, draft, "shot_01", 0.25), "sfx_02", 2);
    changed = trimShot(SCENE, changed, RULES, "shot_02", "end", 0.5);
    changed = setEffectGain(setLineGain(changed, RULES, "shot_03", 0), RULES, "sfx_01", 0);
    expect(toRequest(SCENE, changed)).toEqual({
      editing: {
        ...SAVED,
        shots: {
          shot_01: { 1: shotEdit({ line_start_seconds: 0.25 }) },
          shot_02: { 1: shotEdit({ trim_end_seconds: 0.5, effects: { sfx_02: effectEdit({ start_seconds: 2 }) } }) },
        },
      },
    });
    expect(isChanged(SCENE, changed)).toBe(true);
    expect(isChanged(SCENE, moveLine(SCENE, changed, "shot_01", 0.5))).toBe(true);
  });

  it("keeps what's said about other video takes, and about shots no longer in the script", () => {
    const other = shotEdit({ trim_start_seconds: 1, line_start_seconds: 0, effects: { sfx_02: effectEdit({ removed: true }) } });
    const saved: Editing = { ...SAVED, shots: { shot_02: { 2: other }, shot_09: { 1: shotEdit({ trim_start_seconds: 1 }) } } };
    const scene = { ...SCENE, editing: saved };
    const changed = setLineGain(trimShot(scene, draftOf(scene), RULES, "shot_02", "end", 0.5), RULES, "shot_01", 2);
    expect(toRequest(scene, changed).editing).toEqual({
      ...saved,
      shots: {
        ...saved.shots,
        shot_01: { 1: shotEdit({ line_gain_db: 2 }) },
        shot_02: { 1: shotEdit({ trim_end_seconds: 0.5 }), 2: other },
      },
    });
    expect(isChanged(scene, draftOf(scene))).toBe(false);
  });

  it("keeps a line or an effect moved to the clip's start, which the script plans later", () => {
    const changed = moveEffect(SCENE, moveLine(SCENE, draft, "shot_01", 0), "sfx_01", 0);
    expect(toRequest(SCENE, changed).editing.shots).toEqual({
      shot_01: { 1: shotEdit({ line_start_seconds: 0, effects: { sfx_01: effectEdit({ start_seconds: 0 }) } }) },
    });
  });

  it("says whose lip sync a moved line puts out of date", () => {
    expect(lipSyncMoved(SCENE, draft)).toEqual([]);
    expect(lipSyncMoved(SCENE, moveLine(SCENE, draft, "shot_01", 0))).toEqual([]);
    expect(lipSyncMoved(SCENE, moveLine(SCENE, draft, "shot_03", 0.5))).toEqual(["shot_03"]);
  });
});

describe("history", () => {
  const first = moveLine(SCENE, draft, "shot_01", 0);
  const second = moveLine(SCENE, draft, "shot_01", 0.25);

  it("undoes and redoes changes", () => {
    let state = history(history(historyOf(draft), { type: "change", draft: first }), { type: "change", draft: second });
    expect(state.past).toEqual([draft, first]);
    state = history(state, { type: "undo" });
    expect(state.present).toBe(first);
    state = history(state, { type: "redo" });
    expect(state.present).toBe(second);
    expect(history(state, { type: "redo" })).toBe(state);
    expect(history(historyOf(draft), { type: "undo" }).present).toBe(draft);
  });

  it("undoes a drag's changes as one", () => {
    let state = history(historyOf(draft), { type: "change", draft: first, gesture: "drag-1" });
    state = history(state, { type: "change", draft: second, gesture: "drag-1" });
    expect(state.past).toEqual([draft]);
    state = history(state, { type: "change", draft: first, gesture: "drag-2" });
    expect(state.past).toEqual([draft, second]);
    expect(history(state, { type: "change", draft: first })).toBe(state);
  });

  it("has nothing to undo of a drag that ends where it began", () => {
    const before = history(historyOf(draft), { type: "change", draft: first, gesture: "drag-1" });
    let state = history(before, { type: "change", draft: second, gesture: "drag-2" });
    state = history(state, { type: "change", draft: first, gesture: "drag-2" });
    expect(state).toEqual({ ...before, gesture: null });
    // It goes on from there.
    state = history(state, { type: "change", draft: second, gesture: "drag-2" });
    expect(state.past).toEqual([draft, first]);
    // Another change that puts the same draft back is one of its own.
    expect(history(before, { type: "change", draft, gesture: "typed" }).past).toEqual([draft, first]);
  });

  it("keeps something other than a scene's draft too, as the type check sees", () => {
    const state = history(historyOf({ height: 1 }), { type: "change", draft: { height: 2 } });
    const heights: number[] = [state.present.height, history(state, { type: "undo" }).present.height];
    expect(heights).toEqual([2, 1]);
  });

  it("drops what was undone once something else changes", () => {
    let state = history(history(historyOf(draft), { type: "change", draft: first }), { type: "undo" });
    state = history(state, { type: "change", draft: second });
    expect(state.future).toEqual([]);
    expect(history(state, { type: "reset", draft }).past).toEqual([]);
  });
});

// The scene with the clips making their own sound: shot_01's line and both shots' effects are in the clips, with a
// move of the thunder kept from when it was made on its own.
const KEPT = effectEdit({ start_seconds: 2, gain_db: -6 });
const IN_PICTURE: Timeline = {
  ...SCENE,
  shots: SCENE.shots.slice(0, 2).map((each) => ({
    ...each,
    line: each.line && { ...each.line, take: null, seconds: 1.7, in_picture: true, planned_seconds: 1.7 },
    effects: each.effects.map((effect) => ({ ...effect, take: null, in_picture: true, planned_seconds: effect.seconds })),
    sound: { kinds: ["line", "effect"], gain_db: 0 },
  })),
  editing: { ...SAVED, shots: { shot_01: { 1: shotEdit({ effects: { sfx_01: KEPT } }) } } },
};

describe("sound made with the picture", () => {
  const draft = draftOf(IN_PICTURE);

  it("can't be moved, trimmed or leveled on its own", () => {
    expect(editable(IN_PICTURE, { effect: "sfx_01" })).toBe(false);
    expect(moveEffect(IN_PICTURE, draft, "sfx_01", 2)).toBe(draft);
    expect(moveLine(IN_PICTURE, draft, "shot_01", 1)).toBe(draft);
    // The shot itself still can be.
    expect(editable(IN_PICTURE, { shot: "shot_01" })).toBe(true);
  });

  it("keeps edits of what the clip makes, and saves the clip sound's level", () => {
    const changed = setSoundGain(draft, RULES, "shot_02", -4);
    expect(toRequest(IN_PICTURE, changed).editing.shots).toEqual({
      shot_01: { 1: shotEdit({ effects: { sfx_01: KEPT } }) },
      shot_02: { 1: shotEdit({ sound_gain_db: -4 }) },
    });
    expect(isChanged(IN_PICTURE, draft)).toBe(false);
  });

  it("leaves an effect out of the captions, which then don't hold a trim, and puts it back", () => {
    // The door slams 3 s into shot 2's 4 s clip, which holds a trim of its end until then.
    const trimmedEnd = (from: Draft) => trimShot(IN_PICTURE, from, RULES, "shot_02", "end", 2).editing.shots.shot_02.trim_end_seconds;
    expect(removable(IN_PICTURE, "sfx_02")).toBe(true);
    expect(trimmedEnd(draft)).toBe(0.999);
    const removed = setEffectRemoved(draft, "sfx_02", true);
    expect(trimmedEnd(removed)).toBe(2);
    expect(toRequest(IN_PICTURE, removed).editing.shots.shot_02).toEqual({ 1: shotEdit({ effects_removed: ["sfx_02"] }) });
    expect(isChanged(IN_PICTURE, setEffectRemoved(removed, "sfx_02", false))).toBe(false);
    // Before there's a video take, there's nothing for it to belong to.
    const unmade: Timeline = { ...IN_PICTURE, shots: IN_PICTURE.shots.map((each) => ({ ...each, video_take: null })) };
    expect(removable(unmade, "sfx_02")).toBe(false);
  });

  it("keeps what's removed of effects the clip doesn't make now", () => {
    const stored = { ...IN_PICTURE.editing, shots: { shot_02: { 1: shotEdit({ effects_removed: ["sfx_09"] }) } } };
    const timeline = { ...IN_PICTURE, editing: stored };
    const saved = toRequest(timeline, setEffectRemoved(draftOf(timeline), "sfx_02", true)).editing.shots.shot_02;
    expect(saved).toEqual({ 1: shotEdit({ effects_removed: ["sfx_02", "sfx_09"] }) });
  });

  it("plays each clip's sound under its shot, and ducks under the lines it says", () => {
    const { sounds, spoken } = mixPlan(IN_PICTURE, setSoundGain(draft, RULES, "shot_02", -6), RULES);
    expect(sounds.filter((sound) => sound.key.startsWith("sound/")).map(({ key, start, end, offset, gain }) => (
      [key, start, end, offset, Math.round(gain * 1000) / 1000]
    ))).toEqual([
      ["sound/shot_01", 0, 4, 0, 1],
      ["sound/shot_02", 4, 8, 0, Math.round(10 ** (-6 / 20) * 1000) / 1000],
    ]);
    // Nothing of what the clips make plays on its own.
    expect(sounds.some((sound) => sound.key.startsWith("effect/") || sound.key.startsWith("line/"))).toBe(false);
    expect(spoken).toEqual([[0.5, 2.2]]);
  });

  const line = { kind: "line", shot: "shot_01" } as const;
  const thunder = { kind: "effect", effect: "sfx_01" } as const;

  it("marks where the clip has what it makes, and saves the mark under the video take", () => {
    let changed = markHeard(IN_PICTURE, draft, line, 0.8, 1.2);
    changed = markHeardEdge(IN_PICTURE, changed, { kind: "effect", effect: "sfx_02" }, "end", 3.5);
    expect(heardSpan(IN_PICTURE, changed, line)).toEqual({ start: 0.8, seconds: 1.2 });
    expect(toRequest(IN_PICTURE, changed).editing.shots).toEqual({
      shot_01: { 1: shotEdit({ effects: { sfx_01: KEPT }, line_heard: { start_seconds: 0.8, seconds: 1.2 } }) },
      shot_02: { 1: shotEdit({ effects_heard: { sfx_02: { start_seconds: 3, seconds: 0.5 } } }) },
    });
    // The music drops under the line where it's marked.
    expect(mixPlan(IN_PICTURE, changed, RULES).spoken).toEqual([[0.8, 2]]);
    // Marked where the script plans them again, there's nothing to save.
    const reset = resetHeard(IN_PICTURE, resetHeard(IN_PICTURE, changed, line), { kind: "effect", effect: "sfx_02" });
    expect(isChanged(IN_PICTURE, reset)).toBe(false);
  });

  it("keeps a mark within the clip, and a line's within what the shot plays", () => {
    expect(heardSpan(IN_PICTURE, markHeard(IN_PICTURE, draft, line, 3.5, 1), line)).toEqual({ start: 3, seconds: 1 });
    expect(heardSpan(IN_PICTURE, markHeard(IN_PICTURE, draft, line, 1, 0), line)).toEqual({ start: 1, seconds: 0.1 });
    expect(heardSpan(IN_PICTURE, markHeard(IN_PICTURE, draft, thunder, 3.9, 0.5), thunder)).toEqual({ start: 3.5, seconds: 0.5 });
    const trimmed = trimShot(IN_PICTURE, draft, RULES, "shot_01", "end", 1);
    expect(heardSpan(IN_PICTURE, markHeard(IN_PICTURE, trimmed, line, 2.5, 1), line)).toEqual({ start: 2, seconds: 1 });
    // A shot without a video take has nothing for a mark to belong to.
    const unmade: Timeline = { ...IN_PICTURE, shots: IN_PICTURE.shots.map((each) => ({ ...each, video_take: null })) };
    expect(markHeard(unmade, draftOf(unmade), line, 1, 1)).toEqual(draftOf(unmade));
  });

  it("holds a trim at the marks", () => {
    let changed = markHeard(IN_PICTURE, draft, line, 2, 1);
    changed = markHeard(IN_PICTURE, changed, thunder, 2.5, 0.5);
    expect(shotEditOf(trimShot(IN_PICTURE, changed, RULES, "shot_01", "start", 3)).trim_start_seconds).toBe(2);
    expect(shotEditOf(trimShot(IN_PICTURE, changed, RULES, "shot_01", "end", 3)).trim_end_seconds).toBe(1);
  });

  it("puts a mark's edge at the playhead, keeping its other edge, and moves it there from past that", () => {
    // Marked from 0.5 s to 2.2 s.
    const here = (side: "start" | "end", time: number) => heardSpan(IN_PICTURE, edgeHere(IN_PICTURE, draft, RULES, line, side, time), line);
    expect(here("start", 1)).toEqual({ start: 1, seconds: 1.2 });
    expect(here("end", 2)).toEqual({ start: 0.5, seconds: 1.5 });
    expect(here("end", 3)).toEqual({ start: 0.5, seconds: 2.5 });
    expect(here("start", 0.25)).toEqual({ start: 0.25, seconds: 1.95 });
    expect(here("start", 2.25)).toEqual({ start: 2.25, seconds: 1.7 });
    expect(here("end", 0.5)).toEqual({ start: 0, seconds: 1.7 });
  });
});

describe("mixPlan", () => {
  const byKey = (sounds: PlannedSound[]) => Object.fromEntries(sounds.map((sound) => [sound.key, sound]));

  it("places every sound as assembly does", () => {
    const { sounds, spoken } = mixPlan(SCENE, draft, RULES);
    expect(sounds.map((sound) => [sound.key, sound.start])).toEqual([
      ["line/shot_01", 0.5],
      ["effect/sfx_01", 1],
      ["effect/sfx_02", 7],
      ["line/shot_03", 8],
      ["ambience", 0],
      ["music", 0],
    ]);
    expect(spoken).toEqual([[0.5, 3.5], [8, 11]]);
    const { music, ambience, "effect/sfx_01": thunder } = byKey(sounds);
    expect(music).toMatchObject({ end: 12, loop: false, ducked: true, fadeIn: 0, fadeOut: 1 });
    expect(music.gain).toBeCloseTo(10 ** (-12 / 20));
    expect(ambience).toMatchObject({ loop: true, ducked: false });
    expect(thunder.gain).toBeCloseTo(10 ** (-3 / 20));
    expect(thunder).toMatchObject({ end: null, fadeIn: 0.02, ducked: false });
  });

  it("follows trims, levels and the beds' places", () => {
    let changed = trimShot(SCENE, moveLine(SCENE, draft, "shot_01", 1), RULES, "shot_01", "start", 1);
    changed = setLineGain(changed, RULES, "shot_01", -6);
    changed = setBed(changed, RULES, "music", { start_seconds: 2, end_seconds: 9, offset_seconds: 1.5, gain_db: 6 });
    changed = setBed(changed, RULES, "ambience", { offset_seconds: 9 });
    const { "line/shot_01": line, music, ambience, "effect/sfx_02": door } = byKey(mixPlan(SCENE, changed, RULES).sounds);
    expect([line.start, door.start]).toEqual([0, 6]);
    expect(line.gain).toBeCloseTo(10 ** (-6 / 20));
    expect(music).toMatchObject({ start: 2, end: 9, offset: 1.5, fadeIn: 1, fadeOut: 1 });
    expect(music.gain).toBeCloseTo(10 ** (-6 / 20));
    // Once round its 4 s loop, twice, and a second in.
    expect(ambience).toMatchObject({ offset: 1, end: 11 });
  });

  it("plays one shot's own sound for a shot looked at alone", () => {
    const alone = mixPlan(SCENE, draft, RULES, { shot: "shot_02", beds: false });
    expect(alone.sounds.map((sound) => sound.key)).toEqual(["effect/sfx_02"]);
    expect(alone.spoken).toEqual([]);
    const withBeds = mixPlan(SCENE, draft, RULES, { shot: "shot_02", beds: true });
    expect(withBeds.sounds.map((sound) => sound.key)).toEqual(["effect/sfx_02", "ambience", "music"]);
  });

  it("leaves out what isn't made yet", () => {
    const unmade: Timeline = {
      ...SCENE,
      shots: [shot("shot_01", { line: { start: 0, planned_start: 0, take: null, seconds: null, gain_db: 0, lip_synced: false, in_picture: false, planned_seconds: null } })],
      music: { ...SCENE.music!, take: null },
      ambience: null,
    };
    expect(mixPlan(unmade, draftOf(unmade), RULES)).toEqual({ sounds: [], spoken: [] });
  });
});

describe("levels over time", () => {
  const sound: PlannedSound = {
    ...{ key: "music", start: 2, end: 9, offset: 1, cut: 0, gain: 1, loop: false },
    ...{ fadeIn: 1, fadeOut: 2, tail: 0.02, ducked: true },
  };

  it("fades a bed in and out over its place", () => {
    const { end, points } = fadePoints(sound, 20, 0.02);
    expect(end).toBe(9);
    expect(points).toEqual([{ time: 2, value: 0 }, { time: 3, value: 1 }, { time: 7, value: 1 }, { time: 9, value: 0 }]);
    expect([1, 2.5, 5, 8, 10].map((time) => levelAt(points, time))).toEqual([0, 0.5, 1, 0.5, 0]);
  });

  it("only keeps a sound from clicking where its file ends first", () => {
    const { end, points } = fadePoints(sound, 4, 0.02);
    expect(end).toBe(5);
    expect(points.slice(2)).toEqual([{ time: 4.98, value: 1 }, { time: 5, value: 0 }]);
    const line: PlannedSound = { ...sound, end: null, offset: 0, fadeIn: 0.02, fadeOut: 0.02 };
    expect(fadePoints(line, 3, 0.02).end).toBe(5);
    // An effect cut short ends sooner, fading out over its own tail.
    const effect = fadePoints({ ...line, offset: 0.5, cut: 1, tail: 0.5 }, 3, 0.02);
    expect(effect).toEqual({
      end: 3.5,
      points: [{ time: 2, value: 0 }, { time: 2.02, value: 1 }, { time: 3, value: 1 }, { time: 3.5, value: 0 }],
    });
    expect(fadePoints({ ...sound, loop: true }, 1, 0.02).end).toBe(9);
    expect(fadePoints({ ...sound, offset: 30 }, 4, 0.02)).toEqual({ end: 2, points: [] });
  });

  it("drops ducked sounds under each line, and through lines close together", () => {
    const points = duckPoints([[8, 11], [0.5, 3.5], [3.8, 5]], 0.25, 0.5);
    expect(points.map((point) => point.time)).toEqual([0.25, 0.5, 5, 5.25, 7.75, 8, 11, 11.25]);
    expect([0, 1, 5.25, 9, 12].map((time) => levelAt(points, time, "exponential"))).toEqual([1, 0.5, 1, 0.5, 1]);
    expect(levelAt(points, 0.375, "exponential")).toBeCloseTo(Math.SQRT1_2);
    expect(levelAt([], 3)).toBe(1);
  });
});

describe("pictureAt", () => {
  const layers = (editing: DraftEditing, time: number, only?: string) =>
    pictureAt(layOut(SCENE, editing, RULES), editing, time, only).map((layer) => [layer.id, layer.clipTime, Number(layer.opacity.toFixed(3))]);

  it("shows the shot playing, from its offset", () => {
    expect(layers(EDITING, 5)).toEqual([["shot_02", 1, 1]]);
    const trimmed = { ...EDITING, shots: { shot_02: { trim_start_seconds: 1.5, trim_end_seconds: 0, line_gain_db: 0, sound_gain_db: 0 } } };
    expect(layers(trimmed, 5)).toEqual([["shot_02", 2.5, 1]]);
    expect(layers(EDITING, 12)).toEqual([]);
  });

  it("fades the scene out, and in from the black before it", () => {
    expect(layers(EDITING, 11.5)).toEqual([["shot_03", 3.5, 0.5]]);
    const opened = { ...EDITING, opening: { fade_seconds: 2, black_seconds: 1 } };
    expect(layers(opened, 0.5)).toEqual([]);
    expect(layers(opened, 1.5)).toEqual([["shot_01", 0.5, 0.25]]);
  });

  it("blends two shots over a dissolve", () => {
    const dissolved = { ...EDITING, cuts: { shot_02: { kind: "dissolve" as const, seconds: 2 } } };
    // Shot 2 starts at 2 s; a quarter of the way through, it's a quarter of the picture, over shot 1.
    expect(layers(dissolved, 2.5)).toEqual([["shot_01", 2.5, 1], ["shot_02", 0.5, 0.25]]);
  });

  it("goes through black at a fade through black", () => {
    const faded = { ...EDITING, cuts: { shot_02: { kind: "fade_black" as const, seconds: 2 } } };
    expect(layers(faded, 3.5)).toEqual([["shot_01", 3.5, 0.5]]);
    expect(layers(faded, 4.25)).toEqual([["shot_02", 0.25, 0.25]]);
  });

  it("shows a shot looked at alone as it is", () => {
    const dissolved = { ...EDITING, cuts: { shot_02: { kind: "dissolve" as const, seconds: 2 } } };
    expect(layers(dissolved, 2.5, "shot_02")).toEqual([["shot_02", 0.5, 1]]);
    expect(layers(EDITING, 11.5, "shot_03")).toEqual([["shot_03", 3.5, 1]]);
  });
});

describe("showing", () => {
  it("finds a sound's loudest level in each slice", () => {
    expect(peaks(new Float32Array([0, 0.5, -0.75, 0.1, 2, 0, 0.25]), 4, 2)).toEqual([0.5, 0.75, 1, 0.25]);
    expect(peaks(new Float32Array(), 48000, 50)).toEqual([]);
  });

  it("writes times as a player does", () => {
    expect([0, 4.24, 59.96, 75.5].map(clock)).toEqual(["0:00.0", "0:04.2", "1:00.0", "1:15.5"]);
  });

  it("reads typed seconds", () => {
    expect(["1.5", " 2 ", "0", "", "-1", "abc"].map(typedSeconds)).toEqual([1.5, 2, 0, undefined, undefined, undefined]);
  });
});

describe("the end card", () => {
  const card = (fields: Partial<EndCard> = {}): DraftEditing => ({ ...EDITING, end_card: { ...newEndCard("logo"), ...fields } });

  it("comes in over the end of the picture, and is held after it before the black", () => {
    const editing = { ...card({ over_seconds: 1, after_seconds: 2 }), ending: { fade_seconds: 1, black_seconds: 1.5 } };
    expect(layOut(SCENE, editing, RULES)).toMatchObject({ pictureEnd: 12, cardStart: 11, cardEnd: 14, seconds: 15.5 });
    expect(layOut(SCENE, EDITING, RULES)).toMatchObject({ cardStart: 12, cardEnd: 12, seconds: 12 });
  });

  it("has the music and ambience play on under it, fading with its own fade out when it has one", () => {
    const held = layOut(SCENE, card(), RULES);
    expect(bedPlace(held, card(), "music", RULES)).toMatchObject({ end: 15, fade_out: 1 });
    const fading = card({ fade_out_seconds: 2 });
    expect(bedPlace(layOut(SCENE, fading, RULES), fading, "music", RULES)).toMatchObject({ end: 15, fade_out: 2 });
  });

  it("is kept to what it can be shown for", () => {
    const set = (patch: Partial<EndCard> | null, from = draft) => setEndCard(SCENE, from, RULES, patch).editing.end_card;
    expect(set({ size: 2 })).toBeNull();
    const added = setEndCard(SCENE, draft, RULES, { graphic: "logo" });
    expect(added.editing.end_card).toEqual(newEndCard("logo"));
    expect(set({ over_seconds: 9, after_seconds: 30, fade_in_seconds: 5, size: 0 }, added)).toMatchObject({
      over_seconds: 4,
      after_seconds: RULES.max_end_card_seconds,
      fade_in_seconds: RULES.max_transition_seconds,
      size: RULES.min_end_card_size,
    });
    expect(set(null, added)).toBeNull();
  });

  it("is dragged by its edges: in before the picture's end, and held after it", () => {
    const withCard = edited({ end_card: newEndCard("logo") });
    const item = { kind: "end_card" } as const;
    expect(edgeHere(SCENE, withCard, RULES, item, "start", 10.5).editing.end_card).toMatchObject({ over_seconds: 1.5 });
    expect(edgeHere(SCENE, withCard, RULES, item, "end", 13).editing.end_card).toMatchObject({ after_seconds: 1 });
    expect(edgeHere(SCENE, draft, RULES, item, "end", 13)).toBe(draft);
  });

  it("is drawn over its background, fading in, and everything fades to black at its end", () => {
    const editing = card({ over_seconds: 1, after_seconds: 2, fade_in_seconds: 1, fade_out_seconds: 1 });
    const layout = layOut(SCENE, editing, RULES);
    // The last shot fades out over 11-12 s, onto the background.
    expect(cardAt(layout, editing, 10.5)).toEqual({ background: false, opacity: 0, darkness: 0 });
    expect(cardAt(layout, editing, 11.5)).toEqual({ background: true, opacity: 0.5, darkness: 0 });
    expect(cardAt(layout, editing, 12.5)).toEqual({ background: true, opacity: 1, darkness: 0 });
    expect(cardAt(layout, editing, 13.5)).toEqual({ background: true, opacity: 1, darkness: 0.5 });
    expect(cardAt(layout, editing, 14)).toEqual({ background: false, opacity: 0, darkness: 0 });
    // Only over the picture, the last shot fades to black as it would without one.
    const over = card({ over_seconds: 1, after_seconds: 0 });
    expect(cardAt(layOut(SCENE, over, RULES), over, 11.5)).toMatchObject({ background: false, opacity: 1 });
  });

  it("fits its graphic into its share of the frame, at its position, within the margin", () => {
    const frame = { width: 160, height: 90 };
    expect(cardBox({ size: 1, position: "center" }, { width: 40, height: 40 }, frame, 0.05)).toEqual({
      left: 35 / 160,
      top: 0,
      width: 90 / 160,
      height: 1,
    });
    const corner = cardBox({ size: 0.5, position: "top_right" }, { width: 40, height: 40 }, frame, 0.05);
    expect(corner.top * 90).toBeCloseTo(4.5);
    expect((corner.left + corner.width) * 160).toBeCloseTo(160 - 4.5);
    expect(corner.width * 160).toBeCloseTo(45);
  });
});
