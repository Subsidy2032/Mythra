// A scene's editor, without its window: the draft being edited, where everything falls on the timeline, what each drag
// and field may change, what the preview plays, and what's saved. The API lays a scene out the same way when it's put
// together (scene_timeline and bed_time in server/production/steps/video_step.py, assemble in
// server/production/assembly.py) and checks every edit again when it's saved; this copy is what lets a drag show at
// once.

import type {
  BedEdit,
  BedName,
  BedPlace,
  Cut,
  Edge,
  Editing,
  EffectEdit,
  EndCard,
  Heard,
  ProjectRules,
  SceneEdit,
  ShotEdit,
  Timeline,
  TimelineBed,
  TimelineShot,
} from "@/lib/api";

/**
 * What the editor changes about a shot: seconds cut off the start and the end of its clip, its line's level, and the
 * level of the sound its clip was made with (what the workflow makes with the picture), in dB over the mix's.
 */
export type ShotDraft = {
  trim_start_seconds: number;
  trim_end_seconds: number;
  line_gain_db: number;
  sound_gain_db: number;
};
/**
 * What the editor changes about a sound effect: seconds cut off its sound, its fade out and level, and whether it's
 * left out of the scene and its captions, with the rest kept for when it's put back.
 */
export type EffectDraft = Omit<EffectEdit, "start_seconds">;
/**
 * The scene's editing as the editor changes it. What's set about each shot (shots) and effect (effects), by shot and
 * effect ID, and where lines and effects start (lineStarts and effectStarts in Draft), are those of the video take
 * each shot plays; toRequest saves them under that take.
 */
export type DraftEditing = Omit<Editing, "shots"> & {
  shots: Record<string, ShotDraft>;
  effects: Record<string, EffectDraft>;
};
/**
 * What the editor changes: the scene's editing, and when each line (by shot ID) and sound effect (by effect ID)
 * starts, in seconds from the start of its shot's clip. For a line or an effect the clip makes, that's where it's
 * marked as heard, and lineLengths and effectLengths say for how long.
 */
export type Draft = {
  editing: DraftEditing;
  lineStarts: Record<string, number>;
  effectStarts: Record<string, number>;
  lineLengths: Record<string, number>;
  effectLengths: Record<string, number>;
};

/** A shot and an effect nothing is changed about, and a bed left under the whole picture. */
export const WHOLE: ShotDraft = { trim_start_seconds: 0, trim_end_seconds: 0, line_gain_db: 0, sound_gain_db: 0 };
export const UNCUT: EffectDraft = { trim_start_seconds: 0, trim_end_seconds: 0, fade_out_seconds: 0, gain_db: 0, removed: false };
export const UNPLACED: BedEdit = {
  start_seconds: null,
  end_seconds: null,
  offset_seconds: 0,
  fade_in_seconds: null,
  fade_out_seconds: null,
  gain_db: 0,
};

// The shortest a bed can be made by dragging its edges, and the closest to its shot's end an effect can start.
const MIN_BED_SECONDS = 0.1;
const TICK = 0.001;
// The shortest a line or an effect the clip makes can be marked as heard for.
export const MIN_HEARD_SECONDS = 0.1;

/** Times are kept to the millisecond, as they're saved. */
export function ms(seconds: number): number {
  return Math.round(seconds * 1000) / 1000;
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(Math.max(value, min), Math.max(min, max));
}

/** The scene as saved, as a draft: what's set about each shot for the video take it plays. */
export function draftOf(timeline: Timeline): Draft {
  const lineStarts: Record<string, number> = {};
  const effectStarts: Record<string, number> = {};
  const lineLengths: Record<string, number> = {};
  const effectLengths: Record<string, number> = {};
  const shots: Record<string, ShotDraft> = {};
  const effects: Record<string, EffectDraft> = {};
  for (const shot of timeline.shots) {
    if (shot.line) lineStarts[shot.id] = shot.line.start;
    if (shot.line?.in_picture && shot.line.seconds !== null) lineLengths[shot.id] = shot.line.seconds;
    const edit = {
      trim_start_seconds: shot.trim_start,
      trim_end_seconds: shot.trim_end,
      line_gain_db: shot.line?.gain_db ?? 0,
      sound_gain_db: shot.sound?.gain_db ?? 0,
    };
    if (Object.values(edit).some((value) => value)) shots[shot.id] = edit;
    for (const effect of shot.effects) {
      effectStarts[effect.id] = effect.start;
      if (effect.in_picture) effectLengths[effect.id] = effect.seconds;
      const cut = {
        trim_start_seconds: effect.trim_start,
        trim_end_seconds: effect.trim_end,
        fade_out_seconds: effect.fade_out,
        gain_db: effect.gain_db,
        removed: effect.removed,
      };
      if (Object.values(cut).some((value) => value)) effects[effect.id] = cut;
    }
  }
  return { editing: { ...sceneWide(timeline.editing), shots, effects }, lineStarts, effectStarts, lineLengths, effectLengths };
}

/** What the editing sets for the whole scene, the same whether it's saved or being edited. */
function sceneWide({ opening, ending, cuts, music, ambience, end_card }: Editing | DraftEditing) {
  return { opening, ending, cuts, music, ambience, end_card };
}

export function shotEdit(editing: DraftEditing, shotId: string): ShotDraft {
  return editing.shots[shotId] ?? WHOLE;
}

export function effectEdit(editing: DraftEditing, effectId: string): EffectDraft {
  return editing.effects[effectId] ?? UNCUT;
}

// Layout

/**
 * Where a shot plays: from start for seconds (both in the scene), starting offset seconds into its clip, which is
 * clipSeconds long; cut is how it begins after the shot before it, null for the first.
 */
export type ShotPlace = { id: string; start: number; seconds: number; offset: number; clipSeconds: number; cut: Cut | null };
/**
 * Where everything plays: the shots, the picture, the end card (from cardStart to cardEnd, both pictureEnd without one)
 * and the whole scene, black included.
 */
export type Layout = {
  shots: ShotPlace[];
  pictureStart: number;
  pictureEnd: number;
  cardStart: number;
  cardEnd: number;
  seconds: number;
};

/**
 * Each shot's place in the scene: after the black held before it, each plays its clip less what's trimmed off it, from
 * where the shot before ends, or earlier by as much as it dissolves in. The end card comes in over the end of the
 * picture and is held after it, before the black held after the scene.
 */
export function layOut(timeline: Timeline, editing: DraftEditing, rules: Pick<ProjectRules, "min_shot_seconds">): Layout {
  const shots: ShotPlace[] = [];
  let start = editing.opening.black_seconds;
  for (const shot of timeline.shots) {
    const edit = shotEdit(editing, shot.id);
    const trimmed = edit.trim_start_seconds + edit.trim_end_seconds;
    const seconds = ms(Math.max(shot.clip_seconds - trimmed, rules.min_shot_seconds));
    const cut = shots.length ? (editing.cuts[shot.id] ?? { kind: "cut", seconds: 0.5 }) : null;
    if (cut?.kind === "dissolve") start -= cut.seconds;
    shots.push({ id: shot.id, start: ms(start), seconds, offset: edit.trim_start_seconds, clipSeconds: shot.clip_seconds, cut });
    start += seconds;
  }
  const pictureStart = editing.opening.black_seconds;
  const pictureEnd = shots.length ? ms(start) : pictureStart;
  const card = editing.end_card;
  const cardStart = ms(pictureEnd - (card?.over_seconds ?? 0));
  const cardEnd = ms(pictureEnd + (card?.after_seconds ?? 0));
  return { shots, pictureStart, pictureEnd, cardStart, cardEnd, seconds: ms(cardEnd + editing.ending.black_seconds) };
}

/**
 * How long the scene's end fades out, which the music and ambience fade over when they go out with it: the end card's
 * fade out when it's held after the picture and has one, or the scene's fade out.
 */
export function endFadeOut(editing: DraftEditing): number {
  const card = editing.end_card;
  return card && card.after_seconds && card.fade_out_seconds ? card.fade_out_seconds : editing.ending.fade_seconds;
}

/** When a moment of a shot's clip (seconds from the clip's start, as lines and effects are timed) plays in the scene. */
export function sceneTime(place: ShotPlace, clipTime: number): number {
  return ms(place.start + clipTime - place.offset);
}

/**
 * Where a bed plays as it's edited: under the whole picture and the end card held after it, fading with them, unless
 * it's set otherwise; where it comes in or goes out at a time of its own, it fades over the rules' bed_fade_seconds
 * unless that's set too.
 */
export function bedPlace(layout: Layout, editing: DraftEditing, name: BedName, rules: Pick<ProjectRules, "bed_fade_seconds">): BedPlace {
  const edit = editing[name];
  return {
    start: edit.start_seconds === null ? layout.pictureStart : Math.min(edit.start_seconds, layout.seconds),
    end: edit.end_seconds === null ? layout.cardEnd : Math.min(edit.end_seconds, layout.seconds),
    offset: edit.offset_seconds,
    fade_in: edit.fade_in_seconds ?? (edit.start_seconds === null ? editing.opening.fade_seconds : rules.bed_fade_seconds),
    fade_out: edit.fade_out_seconds ?? (edit.end_seconds === null ? endFadeOut(editing) : rules.bed_fade_seconds),
    gain_db: edit.gain_db,
  };
}

/**
 * When a bed stops being heard: where it goes out, or earlier for one that doesn't repeat, when its file (length
 * seconds, null when that isn't known) ends before that.
 */
export function bedEnd(bed: TimelineBed, place: BedPlace, length: number | null): number {
  return bed.loop || length === null ? place.end : Math.min(place.end, place.start + Math.max(length - place.offset, 0));
}

/** How often a looped bed comes round: its length, less what each repeat overlaps the one before; null if unknown. */
export function loopPeriod(seconds: number | null, crossfade: number): number | null {
  if (!seconds) return null;
  return seconds - Math.min(crossfade, seconds / 2);
}

// Edits. Each returns the draft changed, with the value kept to what the scene can be put together with; the API
// checks the rest when it's saved (a transition longer than half of a trimmed shot, say) and says what doesn't fit.

function withShot(draft: Draft, shotId: string, patch: Partial<ShotDraft>): Draft {
  const edit = { ...shotEdit(draft.editing, shotId), ...patch };
  return { ...draft, editing: { ...draft.editing, shots: { ...draft.editing.shots, [shotId]: edit } } };
}

function shotOfEffect(timeline: Timeline, effectId: string): TimelineShot | undefined {
  return timeline.shots.find((shot) => shot.effects.some((effect) => effect.id === effectId));
}

/**
 * Whether what's changed about a shot, or about its line or one of its effects, can be: it belongs to the shot's video
 * take, so not before there's one. The edits below that are given the timeline change nothing about such a shot.
 */
export function editable(timeline: Timeline, item: { shot: string } | { effect: string }): boolean {
  const shot = "shot" in item ? timeline.shots.find((each) => each.id === item.shot) : shotOfEffect(timeline, item.effect);
  if ("effect" in item && shot?.effects.find((effect) => effect.id === item.effect)?.in_picture) return false;
  return (shot?.video_take ?? null) !== null;
}

/**
 * Whether a shot's line can be moved and leveled on its own: not when the clip says it (the workflow makes lines with
 * the picture), or before there's a video take for the edit to belong to.
 */
export function lineEditable(timeline: Timeline, shotId: string): boolean {
  const shot = timeline.shots.find((each) => each.id === shotId);
  return !!shot?.line && !shot.line.in_picture && shot.video_take !== null;
}

/**
 * Cuts seconds off the start or the end of a shot's clip. A trim stops at the shot's line and at its first or last
 * effect (one that isn't removed), which have to stay in what's played, and leaves the shot at least the rules'
 * shortest.
 */
export function trimShot(
  timeline: Timeline,
  draft: Draft,
  rules: Pick<ProjectRules, "min_shot_seconds">,
  shotId: string,
  side: "start" | "end",
  seconds: number,
): Draft {
  const shot = timeline.shots.find((each) => each.id === shotId);
  if (!shot || shot.video_take === null) return draft;
  const edit = shotEdit(draft.editing, shotId);
  const starts = shot.effects
    .filter((effect) => !effectEdit(draft.editing, effect.id).removed)
    .map((effect) => draft.effectStarts[effect.id] ?? effect.start);
  const lineStart = shot.line ? (draft.lineStarts[shotId] ?? shot.line.start) : null;
  if (side === "start") {
    const most = Math.min(shot.clip_seconds - edit.trim_end_seconds - rules.min_shot_seconds, lineStart ?? Infinity, ...starts);
    return withShot(draft, shotId, { trim_start_seconds: ms(clamp(seconds, 0, most)) });
  }
  const lineEnd = lineStart === null ? 0 : lineStart + (draft.lineLengths[shotId] ?? shot.line?.seconds ?? 0);
  const lastEffect = starts.length ? Math.max(...starts) + TICK : 0;
  const kept = Math.max(edit.trim_start_seconds + rules.min_shot_seconds, lineEnd, lastEffect);
  return withShot(draft, shotId, { trim_end_seconds: ms(clamp(seconds, 0, shot.clip_seconds - kept)) });
}

/** Moves a shot's line to start seconds into its clip, within what the shot plays of it. */
export function moveLine(timeline: Timeline, draft: Draft, shotId: string, start: number): Draft {
  const shot = timeline.shots.find((each) => each.id === shotId);
  if (!shot?.line || !lineEditable(timeline, shotId)) return draft;
  const edit = shotEdit(draft.editing, shotId);
  const latest = shot.clip_seconds - edit.trim_end_seconds - (shot.line.seconds ?? 0);
  return { ...draft, lineStarts: { ...draft.lineStarts, [shotId]: ms(clamp(start, edit.trim_start_seconds, latest)) } };
}

/** Moves a sound effect to start seconds into its shot's clip, within what the shot plays of it. */
export function moveEffect(timeline: Timeline, draft: Draft, effectId: string, start: number): Draft {
  const shot = shotOfEffect(timeline, effectId);
  if (!shot || !editable(timeline, { effect: effectId })) return draft;
  const edit = shotEdit(draft.editing, shot.id);
  const latest = shot.clip_seconds - edit.trim_end_seconds - TICK;
  return { ...draft, effectStarts: { ...draft.effectStarts, [effectId]: ms(clamp(start, edit.trim_start_seconds, latest)) } };
}

/** A line (by its shot) or a sound effect that the clip makes, which is marked where the clip has it. */
export type HeardItem = { kind: "line"; shot: string } | { kind: "effect"; effect: string };

function heardOf(timeline: Timeline, item: HeardItem) {
  if (item.kind === "line") {
    const shot = timeline.shots.find((each) => each.id === item.shot);
    return shot?.line?.in_picture ? { shot, sound: shot.line } : null;
  }
  const shot = shotOfEffect(timeline, item.effect);
  const effect = shot?.effects.find((each) => each.id === item.effect);
  return shot && effect?.in_picture ? { shot, sound: effect } : null;
}

/**
 * Something on the timeline, when it's a line or an effect the clip makes (the workflow makes it with the picture),
 * whose place is where it's marked as heard rather than where it's moved; null otherwise.
 */
export function heardItem(timeline: Timeline, item: Item | { kind: "cut"; shot: string } | null): HeardItem | null {
  if (item?.kind !== "line" && item?.kind !== "effect") return null;
  return heardOf(timeline, item) ? item : null;
}

/**
 * Where a line or an effect the clip makes is marked as heard in the draft: from start, for seconds, into its shot's
 * clip; null for anything else.
 */
export function heardSpan(timeline: Timeline, draft: Draft, item: HeardItem): { start: number; seconds: number } | null {
  const found = heardOf(timeline, item);
  if (!found) return null;
  const { sound } = found;
  if (item.kind === "line") {
    return { start: draft.lineStarts[item.shot] ?? sound.start, seconds: draft.lineLengths[item.shot] ?? sound.seconds ?? 0 };
  }
  return { start: draft.effectStarts[item.effect] ?? sound.start, seconds: draft.effectLengths[item.effect] ?? sound.seconds };
}

/**
 * Marks where the clip has a line or an effect it makes: from start, for seconds, into its shot's clip. Its caption
 * shows then, and the music drops under a line then. A line has to be within what the shot plays; an effect has to
 * start within it and end by the clip's end. Both are kept at least MIN_HEARD_SECONDS. Nothing changes before the shot
 * has a video take for the mark to belong to.
 */
export function markHeard(timeline: Timeline, draft: Draft, item: HeardItem, start: number, seconds: number): Draft {
  const found = heardOf(timeline, item);
  if (!found || found.shot.video_take === null) return draft;
  const { shot } = found;
  const edit = shotEdit(draft.editing, shot.id);
  const played = shot.clip_seconds - edit.trim_end_seconds;
  const limit = item.kind === "line" ? played : shot.clip_seconds;
  const length = ms(clamp(seconds, MIN_HEARD_SECONDS, limit - edit.trim_start_seconds));
  const latest = item.kind === "line" ? limit - length : Math.min(limit - length, played - TICK);
  const at = ms(clamp(start, edit.trim_start_seconds, latest));
  if (item.kind === "line") {
    return { ...draft, lineStarts: { ...draft.lineStarts, [item.shot]: at }, lineLengths: { ...draft.lineLengths, [item.shot]: length } };
  }
  return {
    ...draft,
    effectStarts: { ...draft.effectStarts, [item.effect]: at },
    effectLengths: { ...draft.effectLengths, [item.effect]: length },
  };
}

/**
 * Puts the start or the end of where a line or an effect the clip makes is marked as heard at a time into its shot's
 * clip, keeping the other where it is.
 */
export function markHeardEdge(timeline: Timeline, draft: Draft, item: HeardItem, side: "start" | "end", time: number): Draft {
  const span = heardSpan(timeline, draft, item);
  if (!span) return draft;
  const end = span.start + span.seconds;
  if (side === "end") return markHeard(timeline, draft, item, span.start, time - span.start);
  const found = heardOf(timeline, item)!;
  const start = clamp(time, shotEdit(draft.editing, found.shot.id).trim_start_seconds, end - MIN_HEARD_SECONDS);
  return markHeard(timeline, draft, item, start, end - start);
}

/** Marks a line or an effect the clip makes as heard where the script plans it. */
export function resetHeard(timeline: Timeline, draft: Draft, item: HeardItem): Draft {
  const found = heardOf(timeline, item);
  if (!found) return draft;
  const { sound } = found;
  return markHeard(timeline, draft, item, sound.planned_start, sound.planned_seconds ?? 0);
}

type GainLimits = Pick<ProjectRules, "min_gain_db" | "max_gain_db">;

function gain(rules: GainLimits, db: number): number {
  return Math.round(clamp(db, rules.min_gain_db, rules.max_gain_db) * 10) / 10;
}

export function setLineGain(draft: Draft, rules: GainLimits, shotId: string, db: number): Draft {
  return withShot(draft, shotId, { line_gain_db: gain(rules, db) });
}

/** Sets the level of the sound a shot's clip was made with. */
export function setSoundGain(draft: Draft, rules: GainLimits, shotId: string, db: number): Draft {
  return withShot(draft, shotId, { sound_gain_db: gain(rules, db) });
}

type EffectLimits = GainLimits & Pick<ProjectRules, "min_effect_seconds" | "max_bed_fade_seconds">;

/**
 * Sets some of what's changed about a sound effect, as typed. length: how long its whole sound lasts, in seconds; the
 * trim that's set gives way to the other, and leaves the effect at least the rules' shortest.
 */
export function setEffect(draft: Draft, rules: EffectLimits, effectId: string, patch: Partial<EffectEdit>, length: number): Draft {
  const edit = { ...effectEdit(draft.editing, effectId), ...patch };
  const room = Math.max(length - rules.min_effect_seconds, 0);
  let [start, end] = [edit.trim_start_seconds, edit.trim_end_seconds];
  if (patch.trim_end_seconds !== undefined) end = clamp(end, 0, room - clamp(start, 0, room));
  start = clamp(start, 0, room - clamp(end, 0, room));
  end = clamp(end, 0, room - start);
  const kept: EffectDraft = {
    trim_start_seconds: ms(start),
    trim_end_seconds: ms(end),
    fade_out_seconds: ms(clamp(edit.fade_out_seconds, 0, rules.max_bed_fade_seconds)),
    gain_db: gain(rules, edit.gain_db),
    removed: edit.removed,
  };
  return { ...draft, editing: { ...draft.editing, effects: { ...draft.editing.effects, [effectId]: kept } } };
}

/**
 * Whether a sound effect can be removed, or put back: once its shot has a video take for the edit to belong to. One
 * the clip makes is only left out of the captions (it stays in the clip's sound); see setEffectRemoved.
 */
export function removable(timeline: Timeline, effectId: string): boolean {
  return (shotOfEffect(timeline, effectId)?.video_take ?? null) !== null;
}

/**
 * Removes a sound effect from the scene and its captions, or puts it back, keeping what else is set about it. One the
 * clip makes stays in the clip's sound, so it's only left out of the captions, with its mark kept.
 */
export function setEffectRemoved(draft: Draft, effectId: string, removed: boolean): Draft {
  const edit = { ...effectEdit(draft.editing, effectId), removed };
  return { ...draft, editing: { ...draft.editing, effects: { ...draft.editing.effects, [effectId]: edit } } };
}

export function setEffectGain(draft: Draft, rules: EffectLimits, effectId: string, db: number): Draft {
  return setEffect(draft, rules, effectId, { gain_db: db }, Infinity);
}

/**
 * Drags an effect's start or end by delta seconds (later when positive), cutting its sound there or giving it back.
 * Its sound stays where it is against the picture, so a start dragged later starts later, further into its file, and
 * still within what its shot plays. length: how long its whole sound lasts.
 */
export function trimEffect(
  timeline: Timeline,
  draft: Draft,
  rules: EffectLimits,
  effectId: string,
  side: "start" | "end",
  delta: number,
  length: number,
): Draft {
  const shot = shotOfEffect(timeline, effectId);
  const effect = shot?.effects.find((each) => each.id === effectId);
  if (!shot || !effect || shot.video_take === null) return draft;
  const edit = effectEdit(draft.editing, effectId);
  if (side === "end") return setEffect(draft, rules, effectId, { trim_end_seconds: edit.trim_end_seconds - delta }, length);
  const start = draft.effectStarts[effectId] ?? effect.start;
  const played = shotEdit(draft.editing, shot.id);
  const room = Math.max(length - rules.min_effect_seconds - edit.trim_end_seconds, 0);
  const moved = clamp(
    delta,
    Math.max(-edit.trim_start_seconds, played.trim_start_seconds - start),
    Math.min(room - edit.trim_start_seconds, shot.clip_seconds - played.trim_end_seconds - TICK - start),
  );
  const trimmed = setEffect(draft, rules, effectId, { trim_start_seconds: edit.trim_start_seconds + moved }, length);
  return { ...trimmed, effectStarts: { ...trimmed.effectStarts, [effectId]: ms(start + moved) } };
}

type BedLimits = GainLimits & Pick<ProjectRules, "max_bed_fade_seconds">;

/** Sets some of a bed's place as typed: times from 0, fades up to the rules' longest, the level within its range. */
export function setBed(draft: Draft, rules: BedLimits, name: BedName, patch: Partial<BedEdit>): Draft {
  const edit = { ...draft.editing[name], ...patch };
  const time = (value: number | null) => (value === null ? null : ms(Math.max(value, 0)));
  const fade = (value: number | null) => (value === null ? null : ms(clamp(value, 0, rules.max_bed_fade_seconds)));
  const placed: BedEdit = {
    start_seconds: time(edit.start_seconds),
    // The API takes no end at 0: a bed that would never play.
    end_seconds: edit.end_seconds === null ? null : Math.max(ms(edit.end_seconds), TICK),
    offset_seconds: ms(Math.max(edit.offset_seconds, 0)),
    fade_in_seconds: fade(edit.fade_in_seconds),
    fade_out_seconds: fade(edit.fade_out_seconds),
    gain_db: gain(rules, edit.gain_db),
  };
  return { ...draft, editing: { ...draft.editing, [name]: placed } };
}

type BedRules = BedLimits & Pick<ProjectRules, "min_shot_seconds" | "bed_fade_seconds" | "mix">;

function wrapped(value: number, period: number): number {
  return ms(((value % period) + period) % period);
}

/**
 * Drags a bed by delta seconds (later when positive); one dragged to the picture's start follows it again. A looped one fills its place whatever is done, so its sound
 * slides under the picture instead. Another moves: earlier until it reaches the picture's start, and past that its
 * start is left behind (it starts further into its file); later, what was left behind comes back first.
 */
export function moveBed(timeline: Timeline, draft: Draft, rules: BedRules, name: BedName, delta: number): Draft {
  const bed = timeline[name];
  if (!bed || !delta) return draft;
  const edit = draft.editing[name];
  if (bed.loop) {
    const period = loopPeriod(bed.seconds, rules.mix.loop_crossfade_seconds);
    const offset = period ? wrapped(edit.offset_seconds - delta, period) : Math.max(edit.offset_seconds - delta, 0);
    return setBed(draft, rules, name, { offset_seconds: offset });
  }
  const layout = layOut(timeline, draft.editing, rules);
  const place = bedPlace(layout, draft.editing, name, rules);
  let slide: number;
  let moved: number;
  if (delta > 0) {
    slide = Math.min(edit.offset_seconds, delta);
    moved = Math.min(delta - slide, Math.max(layout.seconds - MIN_BED_SECONDS - place.start, 0));
    slide = -slide;
  } else {
    moved = -Math.min(-delta, Math.max(place.start - layout.pictureStart, 0));
    slide = -delta + moved;
  }
  const start = ms(place.start + moved);
  return setBed(draft, rules, name, {
    // At the picture's start, it follows it again.
    start_seconds: start === layout.pictureStart ? null : start,
    end_seconds: edit.end_seconds === null ? null : Math.min(ms(edit.end_seconds + moved), layout.seconds),
    offset_seconds: edit.offset_seconds + slide,
  });
}

/**
 * Drags a bed's start or end to a time in the scene. Its sound stays where it is under the picture, so a later start
 * also starts further into its file, and an earlier one can't go before the file's own start unless it loops.
 */
export function trimBed(timeline: Timeline, draft: Draft, rules: BedRules, name: BedName, side: "start" | "end", time: number): Draft {
  const bed = timeline[name];
  if (!bed) return draft;
  const edit = draft.editing[name];
  const layout = layOut(timeline, draft.editing, rules);
  const place = bedPlace(layout, draft.editing, name, rules);
  if (side === "end") {
    const end = ms(clamp(time, place.start + MIN_BED_SECONDS, layout.seconds));
    // Where the picture, or the end card held after it, ends, it follows it again.
    return setBed(draft, rules, name, { end_seconds: end === layout.cardEnd ? null : end });
  }
  const earliest = bed.loop ? 0 : Math.max(place.start - edit.offset_seconds, 0);
  const start = ms(clamp(time, earliest, place.end - MIN_BED_SECONDS));
  const period = bed.loop ? loopPeriod(bed.seconds, rules.mix.loop_crossfade_seconds) : null;
  const offset = edit.offset_seconds + start - place.start;
  return setBed(draft, rules, name, {
    start_seconds: start === layout.pictureStart ? null : start,
    offset_seconds: period ? wrapped(offset, period) : Math.max(offset, 0),
  });
}

export function resetBed(draft: Draft, name: BedName): Draft {
  return { ...draft, editing: { ...draft.editing, [name]: UNPLACED } };
}

/** Sets how a shot begins after the one before it; a straight cut removes the choice. */
export function setCut(draft: Draft, rules: Pick<ProjectRules, "max_transition_seconds">, shotId: string, cut: Cut): Draft {
  const cuts = Object.fromEntries(Object.entries(draft.editing.cuts).filter(([id]) => id !== shotId));
  if (cut.kind !== "cut") cuts[shotId] = { kind: cut.kind, seconds: ms(clamp(cut.seconds, 0.1, rules.max_transition_seconds)) };
  return { ...draft, editing: { ...draft.editing, cuts } };
}

/** Sets some of how the scene opens or ends: its fade, up to the longest transition, and the black held, up to its. */
export function setEdge(
  draft: Draft,
  rules: Pick<ProjectRules, "max_transition_seconds" | "max_black_seconds">,
  which: "opening" | "ending",
  patch: Partial<Edge>,
): Draft {
  const edge = { ...draft.editing[which], ...patch };
  const kept: Edge = {
    fade_seconds: ms(clamp(edge.fade_seconds, 0, rules.max_transition_seconds)),
    black_seconds: ms(clamp(edge.black_seconds, 0, rules.max_black_seconds)),
  };
  return { ...draft, editing: { ...draft.editing, [which]: kept } };
}

/** A new end card's settings, with its graphic: held for 3 s after the picture, fitted to the whole frame, on black. */
export function newEndCard(graphic: string): EndCard {
  return {
    graphic,
    over_seconds: 0,
    after_seconds: 3,
    fade_in_seconds: 0.5,
    fade_out_seconds: 0,
    size: 1,
    position: "center",
    background: "#000000",
  };
}

/**
 * Sets some of the end card, keeping its times to what it can be shown for: over at most the last shot, held up to the
 * rules' longest, and fades up to the longest transition; null removes it.
 */
export function setEndCard(
  timeline: Timeline,
  draft: Draft,
  rules: Pick<ProjectRules, "max_end_card_seconds" | "max_transition_seconds" | "min_end_card_size" | "min_shot_seconds">,
  patch: Partial<EndCard> | null,
): Draft {
  const current = draft.editing.end_card;
  if (patch === null || (!current && !patch.graphic)) return { ...draft, editing: { ...draft.editing, end_card: null } };
  const card = { ...(current ?? newEndCard(patch.graphic!)), ...patch };
  const last = layOut(timeline, draft.editing, rules).shots.at(-1);
  const kept: EndCard = {
    ...card,
    over_seconds: ms(clamp(card.over_seconds, 0, last ? last.seconds : 0)),
    after_seconds: ms(clamp(card.after_seconds, 0, rules.max_end_card_seconds)),
    fade_in_seconds: ms(clamp(card.fade_in_seconds, 0, rules.max_transition_seconds)),
    fade_out_seconds: ms(clamp(card.fade_out_seconds, 0, rules.max_transition_seconds)),
    size: Math.round(clamp(card.size, rules.min_end_card_size, 1) * 100) / 100,
  };
  return { ...draft, editing: { ...draft.editing, end_card: kept } };
}

/**
 * Something on the timeline that starts and ends: a shot, its line, a sound effect, the music or ambience, or the end
 * card.
 */
export type Item =
  | { kind: "shot"; shot: string }
  | { kind: "line"; shot: string }
  | { kind: "effect"; effect: string }
  | { kind: "bed"; bed: BedName }
  | { kind: "end_card" };

/**
 * Puts a sound effect's start or end at a time into its shot's clip, keeping its other edge where it is: shorter cuts
 * its sound there, longer gives back what was cut, and its sound stays where it is against the picture. Past its file's
 * own start or end, the sound comes with the edge; the other edge gives way when the whole sound is still too short to
 * reach. It starts within what the shot plays and lasts at least the rules' shortest.
 */
function edgeEffect(timeline: Timeline, draft: Draft, rules: EffectLimits, effectId: string, side: "start" | "end", time: number): Draft {
  const shot = shotOfEffect(timeline, effectId);
  const effect = shot?.effects.find((each) => each.id === effectId);
  if (!shot || !effect || !editable(timeline, { effect: effectId })) return draft;
  const edit = effectEdit(draft.editing, effectId);
  const played = shotEdit(draft.editing, shot.id);
  const length = Math.max(effect.seconds, rules.min_effect_seconds);
  const start = draft.effectStarts[effectId] ?? effect.start;
  const end = start + Math.max(effect.seconds - edit.trim_start_seconds - edit.trim_end_seconds, 0);
  let [from, to] = side === "start" ? [Math.min(time, end - rules.min_effect_seconds), end] : [start, Math.max(time, start + rules.min_effect_seconds)];
  if (to - from > length) [from, to] = side === "start" ? [from, from + length] : [to - length, to];
  from = clamp(from, played.trim_start_seconds, shot.clip_seconds - played.trim_end_seconds - TICK);
  // Where its file starts against the clip, as little away from where it was as reaching both edges needs.
  const anchor = Math.max(Math.min(start - edit.trim_start_seconds, from), to - length);
  const trimmed = setEffect(
    draft,
    rules,
    effectId,
    { trim_start_seconds: from - anchor, trim_end_seconds: Math.max(anchor + length - to, 0) },
    effect.seconds,
  );
  return { ...trimmed, effectStarts: { ...trimmed.effectStarts, [effectId]: ms(from) } };
}

/**
 * Puts the music's or ambience's start or end at a time in the scene, keeping its other edge where it is, and its
 * sound where it is under the picture (see trimBed). One that doesn't repeat starts its file no later than its start,
 * and is heard until its file ends (length, when that's known): past those, the sound comes with the edge, and the
 * other edge gives way when the whole file is still too short to reach.
 */
function edgeBed(timeline: Timeline, draft: Draft, rules: BedRules, name: BedName, side: "start" | "end", time: number, length: number | null): Draft {
  const bed = timeline[name];
  if (!bed) return draft;
  if (bed.loop) return trimBed(timeline, draft, rules, name, side, time);
  const layout = layOut(timeline, draft.editing, rules);
  const place = bedPlace(layout, draft.editing, name, rules);
  const heard = bedEnd(bed, place, length);
  let [from, to] = side === "start" ? [Math.min(time, heard - MIN_BED_SECONDS), heard] : [place.start, Math.max(time, place.start + MIN_BED_SECONDS)];
  [from, to] = [clamp(from, 0, layout.seconds - MIN_BED_SECONDS), Math.min(to, layout.seconds)];
  if (length !== null && to - from > length) [from, to] = side === "start" ? [from, from + length] : [to - length, to];
  const anchor = Math.max(Math.min(place.start - place.offset, from), length === null ? -Infinity : to - length);
  const start = ms(from);
  const end = ms(to);
  return setBed(draft, rules, name, {
    // At the picture's start, or where it or the end card held after it ends, it follows it again.
    start_seconds: start === layout.pictureStart ? null : start,
    end_seconds: side === "start" ? draft.editing[name].end_seconds : end === layout.cardEnd ? null : end,
    offset_seconds: from - anchor,
  });
}

/**
 * Makes something start, or end, at a time in the scene: where the preview stands. The other edge stays where it is,
 * so it gets shorter or longer: an edge brought in cuts off what's past it, as dragging it there does, and one taken
 * out gives back what was cut, or reaches further (see edgeEffect, edgeBed and markHeardEdge). Past its other edge
 * (a start after its end, an end before its start), the whole thing moves so it starts, or ends, there. A line plays
 * whole, so it always moves, and a shot can't move, so it's only cut, or given back what was cut. bedSeconds: how long
 * the music's and ambience's files last, where that's known. The same draft comes back when nothing can change.
 */
export function edgeHere(
  timeline: Timeline,
  draft: Draft,
  rules: ProjectRules,
  item: Item,
  side: "start" | "end",
  time: number,
  bedSeconds: Partial<Record<BedName, number | null>> = {},
): Draft {
  const layout = layOut(timeline, draft.editing, rules);
  // The same draft when it would save the same: an edit held back to nothing may still leave an entry that says so.
  const saved = JSON.stringify(toRequest(timeline, draft));
  const changed = (next: Draft) => (JSON.stringify(toRequest(timeline, next)) === saved ? draft : next);
  if (item.kind === "end_card") {
    // Its start is how long before the picture's end it comes in; its end, how long after it it's held.
    if (!draft.editing.end_card) return draft;
    const patch = side === "start" ? { over_seconds: layout.pictureEnd - time } : { after_seconds: time - layout.pictureEnd };
    return changed(setEndCard(timeline, draft, rules, patch));
  }
  if (item.kind === "bed") {
    const bed = timeline[item.bed];
    if (!bed) return draft;
    const place = bedPlace(layout, draft.editing, item.bed, rules);
    const length = bedSeconds[item.bed] ?? bed.seconds;
    // One that doesn't repeat is only heard until its file ends; one that does has sound wherever its place is put.
    const end = bedEnd(bed, place, length);
    const past = side === "start" ? time >= end : time <= place.start;
    if (!past) return changed(edgeBed(timeline, draft, rules, item.bed, side, time, bed.loop ? null : length));
    if (!bed.loop) return changed(moveBed(timeline, draft, rules, item.bed, time - (side === "start" ? place.start : end)));
    // One that repeats has sound wherever it's put: its far edge goes first, so the near one has room.
    const far = side === "start" ? "end" : "start";
    const moved = trimBed(timeline, draft, rules, item.bed, far, time + (side === "start" ? end - place.start : place.start - end));
    return changed(trimBed(timeline, moved, rules, item.bed, side, time));
  }
  const shot = item.kind === "effect" ? shotOfEffect(timeline, item.effect) : timeline.shots.find((each) => each.id === item.shot);
  const place = layout.shots.find((each) => each.id === shot?.id);
  if (!shot || !place) return draft;
  // The time as the shot's clip counts it, which is how its line and effects are timed.
  const clipTime = time - place.start + place.offset;
  // Whether the time is past the other edge of something from start to end, so it has to move to put an edge there.
  const past = (start: number, end: number) => (side === "start" ? clipTime >= end : clipTime <= start);
  const heard = heardItem(timeline, item);
  if (heard) {
    // Marked where the clip has it.
    const span = heardSpan(timeline, draft, heard)!;
    if (!past(span.start, span.start + span.seconds)) return changed(markHeardEdge(timeline, draft, heard, side, clipTime));
    const start = side === "start" ? clipTime : clipTime - span.seconds;
    return changed(markHeard(timeline, draft, heard, start, span.seconds));
  }
  if (item.kind === "shot") {
    // Shots follow each other, so one is cut, or given back what was cut, by as much as the time is from its edge.
    const edit = shotEdit(draft.editing, shot.id);
    if (side === "start" ? time >= place.start + place.seconds : time <= place.start) return draft;
    const trim = side === "start" ? edit.trim_start_seconds + time - place.start : edit.trim_end_seconds + place.start + place.seconds - time;
    return changed(trimShot(timeline, draft, rules, shot.id, side, trim));
  }
  if (item.kind === "line") {
    if (!shot.line) return draft;
    return changed(moveLine(timeline, draft, shot.id, side === "start" ? clipTime : clipTime - (shot.line.seconds ?? 0)));
  }
  const effect = shot.effects.find((each) => each.id === item.effect)!;
  const edit = effectEdit(draft.editing, effect.id);
  const start = draft.effectStarts[effect.id] ?? effect.start;
  const end = start + Math.max(effect.seconds - edit.trim_start_seconds - edit.trim_end_seconds, 0);
  if (!past(start, end)) return changed(edgeEffect(timeline, draft, rules, effect.id, side, clipTime));
  return changed(moveEffect(timeline, draft, effect.id, side === "start" ? clipTime : clipTime - (end - start)));
}

// Catching: what a dragged block or edge stops at when it comes near, so it can be put exactly there.

/**
 * When something is heard or shown in the scene, from its start to its end; null when it isn't there. bedSeconds: how
 * long the music's and ambience's files last, where that's known.
 */
export function itemSpan(
  timeline: Timeline,
  draft: Draft,
  rules: ProjectRules,
  item: Item,
  bedSeconds: Partial<Record<BedName, number | null>> = {},
): [number, number] | null {
  const layout = layOut(timeline, draft.editing, rules);
  if (item.kind === "end_card") return draft.editing.end_card ? [layout.cardStart, layout.cardEnd] : null;
  if (item.kind === "bed") {
    const bed = timeline[item.bed];
    if (!bed) return null;
    const place = bedPlace(layout, draft.editing, item.bed, rules);
    return [ms(place.start), ms(bedEnd(bed, place, bedSeconds[item.bed] ?? bed.seconds))];
  }
  const shot = item.kind === "effect" ? shotOfEffect(timeline, item.effect) : timeline.shots.find((each) => each.id === item.shot);
  const place = layout.shots.find((each) => each.id === shot?.id);
  if (!shot || !place) return null;
  if (item.kind === "shot") return [place.start, ms(place.start + place.seconds)];
  const span = (start: number, seconds: number): [number, number] => [sceneTime(place, start), sceneTime(place, start + seconds)];
  const heard = heardItem(timeline, item);
  if (heard) {
    const { start, seconds } = heardSpan(timeline, draft, heard)!;
    return span(start, seconds);
  }
  if (item.kind === "line") return shot.line ? span(draft.lineStarts[shot.id] ?? shot.line.start, shot.line.seconds ?? 0) : null;
  const effect = shot.effects.find((each) => each.id === item.effect)!;
  const edit = effectEdit(draft.editing, effect.id);
  const seconds = Math.max(effect.seconds - edit.trim_start_seconds - edit.trim_end_seconds, 0);
  return span(draft.effectStarts[effect.id] ?? effect.start, seconds);
}

/**
 * The times in the scene that something dragged can catch on: the playhead, where that's given, the cuts, the edges of
 * everything else that's heard or shown, and the scene's own start and end. What moves along with a shot's end is left
 * out (the shots after it, the end card, and what goes out with the picture), and so is what moves with the end card's.
 * only: the one shot shown, in a shot's editor. bedSeconds: see itemSpan.
 */
export function snapTimes(
  timeline: Timeline,
  draft: Draft,
  rules: ProjectRules,
  item: Item,
  { only = null, playhead = null, bedSeconds = {} }: {
    only?: string | null;
    playhead?: number | null;
    bedSeconds?: Partial<Record<BedName, number | null>>;
  } = {},
): number[] {
  const layout = layOut(timeline, draft.editing, rules);
  const last = item.kind === "shot" ? timeline.shots.findIndex((shot) => shot.id === item.shot) : timeline.shots.length;
  const others: Item[] = timeline.shots
    .filter((shot, index) => index <= last && (!only || shot.id === only))
    .flatMap((shot): Item[] => [
      { kind: "shot", shot: shot.id },
      { kind: "line", shot: shot.id },
      ...shot.effects
        .filter((effect) => !effectEdit(draft.editing, effect.id).removed)
        .map((effect): Item => ({ kind: "effect", effect: effect.id })),
    ]);
  if (!only) {
    others.push({ kind: "bed", bed: "ambience" }, { kind: "bed", bed: "music" });
    if (item.kind !== "shot") others.push({ kind: "end_card" });
  }
  const times = others
    .filter((other) => JSON.stringify(other) !== JSON.stringify(item))
    .flatMap((other) => itemSpan(timeline, draft, rules, other, bedSeconds) ?? []);
  if (!only) times.push(0, layout.seconds);
  const movesTheEnd = item.kind === "shot" || item.kind === "end_card";
  const fixed = movesTheEnd ? times.filter((time) => time !== layout.cardEnd && time !== layout.seconds) : times;
  return playhead === null ? fixed : [ms(playhead), ...fixed];
}

/**
 * Drags something by delta seconds, or by a little more or less so that one of its edges lands on the nearest of times
 * within so many seconds of it, with the time it caught on, or null. change: the draft after a drag of so long; edges:
 * when what's dragged starts and ends in a draft. An edge that the drag doesn't move (the end of music that goes out
 * with the picture) catches on nothing, nor does one that a limit keeps from reaching the time.
 */
export function snap(
  change: (delta: number) => Draft,
  edges: (draft: Draft) => number[],
  times: number[],
  delta: number,
  within: number,
): { draft: Draft; at: number | null } {
  const free = change(delta);
  if (!times.length) return { draft: free, at: null };
  const [before, after] = [edges(change(delta - TICK)), edges(change(delta + TICK))];
  const near = edges(free)
    .flatMap((edge, index) => {
      const still = before[index] === edge && after[index] === edge;
      return still ? [] : times.map((time) => ({ index, time, by: time - edge }));
    })
    .filter(({ by }) => Math.abs(by) <= within)
    .sort((one, other) => Math.abs(one.by) - Math.abs(other.by));
  for (const { index, time, by } of near) {
    const caught = change(delta + by);
    // Half a tick, since an effect stops a tick before its shot's end, which isn't at it.
    if (Math.abs(edges(caught)[index] - time) < TICK / 2) return { draft: caught, at: time };
  }
  return { draft: free, at: null };
}

// Saving

/**
 * What saving the draft sends: the editing, with what's set about each shot, its line and its effects put under the
 * video take it plays (lines and effects where the script plans them, and what changes nothing, left out). Edits of
 * other takes, and of shots no longer in the script, are kept as they are; a shot without a video take has nothing for
 * an edit to belong to.
 */
export function toRequest(timeline: Timeline, draft: Draft): SceneEdit {
  const shots = { ...timeline.editing.shots };
  for (const shot of timeline.shots) {
    if (shot.video_take === null) continue;
    const { trim_start_seconds, trim_end_seconds, sound_gain_db, ...line } = shotEdit(draft.editing, shot.id);
    let line_gain_db = line.line_gain_db;
    // What's kept of a line or effect the clip makes, for when it's made on its own again: it isn't edited here.
    const stored = timeline.editing.shots[shot.id]?.[shot.video_take];
    const moved = (start: number | undefined, planned: number) => (start === undefined || start === planned ? null : start);
    // Where the clip has what it makes, unless that's where the script plans it.
    const heard = (start: number, seconds: number, plannedStart: number, plannedSeconds: number | null): Heard | null =>
      start === plannedStart && seconds === plannedSeconds ? null : { start_seconds: start, seconds };
    const effects: Record<string, EffectEdit> = {};
    // What's marked of effects the clip doesn't make, and which are left out, is kept, for when it makes them again.
    const effects_heard: Record<string, Heard> = { ...stored?.effects_heard };
    const removed = new Set(stored?.effects_removed);
    for (const effect of shot.effects) {
      if (effect.in_picture) {
        const kept = stored?.effects[effect.id];
        if (kept) effects[effect.id] = kept;
        const span = heardSpan(timeline, draft, { kind: "effect", effect: effect.id })!;
        const mark = heard(span.start, span.seconds, effect.planned_start, effect.planned_seconds);
        if (mark) effects_heard[effect.id] = mark;
        else delete effects_heard[effect.id];
        if (effectEdit(draft.editing, effect.id).removed) removed.add(effect.id);
        else removed.delete(effect.id);
        continue;
      }
      const cut = effectEdit(draft.editing, effect.id);
      const start_seconds = moved(draft.effectStarts[effect.id], effect.planned_start);
      // A start of 0 is a move, when the script plans it later.
      if (start_seconds !== null || Object.values(cut).some((value) => value)) effects[effect.id] = { start_seconds, ...cut };
    }
    let line_start_seconds = shot.line ? moved(draft.lineStarts[shot.id], shot.line.planned_start) : null;
    let line_heard = stored?.line_heard ?? null;
    if (shot.line?.in_picture) {
      line_start_seconds = stored?.line_start_seconds ?? null;
      line_gain_db = stored?.line_gain_db ?? 0;
      const span = heardSpan(timeline, draft, { kind: "line", shot: shot.id })!;
      line_heard = heard(span.start, span.seconds, shot.line.planned_start, shot.line.planned_seconds);
    }
    const edit: ShotEdit = {
      trim_start_seconds,
      trim_end_seconds,
      line_start_seconds,
      line_gain_db,
      sound_gain_db,
      effects,
      line_heard,
      effects_heard,
      effects_removed: [...removed].sort(),
    };
    const takes = { ...shots[shot.id] };
    const changed = trim_start_seconds || trim_end_seconds || line_start_seconds !== null || line_gain_db || sound_gain_db;
    if (changed || line_heard || Object.keys(effects).length || Object.keys(effects_heard).length || removed.size) {
      takes[shot.video_take] = edit;
    } else {
      delete takes[shot.video_take];
    }
    if (Object.keys(takes).length) shots[shot.id] = takes;
    else delete shots[shot.id];
  }
  return { editing: { ...sceneWide(draft.editing), shots } };
}

/** Whether the draft differs from the scene as saved. */
export function isChanged(timeline: Timeline, draft: Draft): boolean {
  return JSON.stringify(toRequest(timeline, draft)) !== JSON.stringify(toRequest(timeline, draftOf(timeline)));
}

/** The shots whose lip-synced line the draft moves: saving makes their lip sync out of date. */
export function lipSyncMoved(timeline: Timeline, draft: Draft): string[] {
  return timeline.shots
    .filter((shot) => shot.line?.lip_synced && (draft.lineStarts[shot.id] ?? shot.line.start) !== shot.line.start)
    .map((shot) => shot.id);
}

// History

/**
 * What's edited (a scene's draft, or another form's own) with what it was before each change, and after each one undone.
 * gesture: what made the last change.
 */
export type History<T = Draft> = { past: T[]; present: T; future: T[]; gesture: string | null };
export type HistoryAction<T = Draft> =
  // gesture names what's changing it (a drag, typing in a field): its changes in a row undo as one, and one that puts
  // back the very draft it began with leaves nothing to undo.
  { type: "change"; draft: T; gesture?: string } | { type: "undo" } | { type: "redo" } | { type: "reset"; draft: T };

export function historyOf<T>(draft: T): History<T> {
  return { past: [], present: draft, future: [], gesture: null };
}

export function history<T>(state: History<T>, action: HistoryAction<T>): History<T> {
  switch (action.type) {
    case "reset":
      return historyOf(action.draft);
    case "change": {
      if (action.draft === state.present) return state;
      const gesture = action.gesture ?? null;
      const same = gesture !== null && gesture === state.gesture;
      // Back where the gesture began, nothing was changed by it.
      if (same && action.draft === state.past.at(-1)) {
        return { past: state.past.slice(0, -1), present: action.draft, future: [], gesture: null };
      }
      return { past: same ? state.past : [...state.past, state.present], present: action.draft, future: [], gesture };
    }
    case "undo": {
      const before = state.past.at(-1);
      if (!before) return state;
      return { past: state.past.slice(0, -1), present: before, future: [state.present, ...state.future], gesture: null };
    }
    case "redo": {
      const [after, ...future] = state.future;
      if (!after) return state;
      return { past: [...state.past, state.present], present: after, future, gesture: null };
    }
  }
}

// What the preview plays

export const lineKey = (shotId: string) => `line/${shotId}`;
export const effectKey = (effectId: string) => `effect/${effectId}`;
/** The sound a shot's clip was made with: its video take's soundtrack. */
export const clipSoundKey = (shotId: string) => `sound/${shotId}`;

/**
 * A sound the preview plays: from start (in the scene) until end (null for until its file ends), starting offset
 * seconds into its file and leaving out its last cut seconds, at gain (as a factor), fading in and out over fadeIn and
 * fadeOut, or over tail where its own end comes first. loop: it repeats to fill its place. ducked: it drops under
 * spoken lines. key: which file (lineKey, effectKey, or the bed's name).
 */
export type PlannedSound = {
  key: string;
  start: number;
  end: number | null;
  offset: number;
  cut: number;
  gain: number;
  loop: boolean;
  fadeIn: number;
  fadeOut: number;
  tail: number;
  ducked: boolean;
};
/** What's heard over the scene, and when lines are spoken, which ducked sounds drop under. */
export type MixPlan = { sounds: PlannedSound[]; spoken: [number, number][] };

const factor = (db: number) => 10 ** (db / 20);

/**
 * The scene's sound as the draft has it, the way assembly mixes it. only: just one shot's line and effects, with the
 * beds if beds is set, for a shot looked at alone. Sounds not made yet, and removed effects, are left out.
 */
export function mixPlan(
  timeline: Timeline,
  draft: Draft,
  rules: Pick<ProjectRules, "mix" | "min_shot_seconds" | "bed_fade_seconds">,
  only?: { shot: string; beds: boolean },
): MixPlan {
  const { mix } = rules;
  const layout = layOut(timeline, draft.editing, rules);
  const sounds: PlannedSound[] = [];
  const spoken: [number, number][] = [];
  const edge = mix.edge_fade_seconds;
  const once = { end: null, offset: 0, cut: 0, loop: false, fadeIn: edge, fadeOut: edge, tail: edge, ducked: false };
  timeline.shots.forEach((shot, index) => {
    if (only && only.shot !== shot.id) return;
    const place = layout.shots[index];
    if (shot.sound && shot.video_take !== null) {
      // As long as the shot plays, from as far into its clip as it starts.
      const db = mix.clip_db + shotEdit(draft.editing, shot.id).sound_gain_db;
      const end = ms(place.start + place.seconds);
      sounds.push({ ...once, key: clipSoundKey(shot.id), start: place.start, end, offset: place.offset, gain: factor(db) });
      const said = heardSpan(timeline, draft, { kind: "line", shot: shot.id });
      if (said) {
        // Where the clip is marked as saying its line.
        const start = sceneTime(place, said.start);
        spoken.push([start, ms(start + said.seconds)]);
      }
    }
    if (shot.line && shot.line.take !== null) {
      const start = sceneTime(place, draft.lineStarts[shot.id] ?? shot.line.start);
      const db = mix.voice_db + shotEdit(draft.editing, shot.id).line_gain_db;
      sounds.push({ ...once, key: lineKey(shot.id), start, gain: factor(db) });
      spoken.push([start, shot.line.seconds === null ? ms(place.start + place.seconds) : ms(start + shot.line.seconds)]);
    }
    for (const effect of shot.effects) {
      const edit = effectEdit(draft.editing, effect.id);
      if (effect.take === null || edit.removed) continue;
      const start = sceneTime(place, draft.effectStarts[effect.id] ?? effect.start);
      const cut = { offset: edit.trim_start_seconds, cut: edit.trim_end_seconds, tail: Math.max(edit.fade_out_seconds, edge) };
      sounds.push({ ...once, ...cut, key: effectKey(effect.id), start, gain: factor(mix.effect_db + edit.gain_db) });
    }
  });
  const bed = (item: TimelineBed | null, db: number, ducked: boolean) => {
    if (!item || item.take === null || (only && !only.beds)) return;
    const place = bedPlace(layout, draft.editing, item.step, rules);
    if (place.end <= place.start) return;
    const period = item.loop ? loopPeriod(item.seconds, mix.loop_crossfade_seconds) : null;
    sounds.push({
      key: item.step,
      start: place.start,
      end: place.end,
      offset: period ? wrapped(place.offset, period) : place.offset,
      cut: 0,
      tail: edge,
      gain: factor(db + place.gain_db),
      loop: item.loop,
      fadeIn: place.fade_in,
      fadeOut: place.fade_out,
      ducked,
    });
  };
  bed(timeline.ambience, mix.ambience_db, false);
  bed(timeline.music, mix.music_db, true);
  return { sounds, spoken };
}

/** A level at a time: between two points the level moves from the one to the other. */
export type Point = { time: number; value: number };

/**
 * How a sound's level moves as it fades in and out, and when it stops: in the scene's time, for a file that lasts
 * duration seconds. One whose own end comes before its place's fades out over its tail there. edge: how quickly every
 * sound fades at least, so it doesn't click.
 */
export function fadePoints(sound: PlannedSound, duration: number, edge: number): { end: number; points: Point[] } {
  const own = sound.loop ? Infinity : ms(sound.start + Math.max(duration - sound.offset - sound.cut, 0));
  const end = Math.min(sound.end ?? Infinity, own);
  if (!Number.isFinite(end) || end <= sound.start) return { end: sound.start, points: [] };
  const length = end - sound.start;
  const fadeOut = own < (sound.end ?? Infinity) ? sound.tail : sound.fadeOut;
  const rise = Math.min(Math.max(sound.fadeIn, edge), length / 2);
  const fall = Math.min(Math.max(fadeOut, edge), length / 2);
  return {
    end,
    points: [
      { time: sound.start, value: 0 },
      { time: sound.start + rise, value: 1 },
      { time: end - fall, value: 1 },
      { time: end, value: 0 },
    ],
  };
}

/**
 * How far ducked sounds drop (to depth, a factor) under spoken lines, ramping down before each and back up after it;
 * lines too close for the level to come back between them are ducked through.
 */
export function duckPoints(spoken: [number, number][], ramp: number, depth: number): Point[] {
  const merged: [number, number][] = [];
  for (const [start, end] of [...spoken].sort((a, b) => a[0] - b[0])) {
    const last = merged.at(-1);
    if (last && start - last[1] <= 2 * ramp) last[1] = Math.max(last[1], end);
    else merged.push([start, end]);
  }
  return merged.flatMap(([start, end]) => [
    { time: start - ramp, value: 1 },
    { time: start, value: depth },
    { time: end, value: depth },
    { time: end + ramp, value: 1 },
  ]);
}

/**
 * The level at a time. curve: how it moves between points, evenly ("linear") or evenly in dB ("exponential", for
 * levels that never reach 0). Before the first point it's that point's, and after the last, the last's.
 */
export function levelAt(points: Point[], time: number, curve: "linear" | "exponential" = "linear"): number {
  if (!points.length) return 1;
  if (time <= points[0].time) return points[0].value;
  for (let index = 1; index < points.length; index += 1) {
    const [from, to] = [points[index - 1], points[index]];
    if (time > to.time) continue;
    const share = to.time === from.time ? 1 : (time - from.time) / (to.time - from.time);
    if (curve === "exponential") return from.value * (to.value / from.value) ** share;
    return from.value + (to.value - from.value) * share;
  }
  return points[points.length - 1].value;
}

/**
 * A clip in the picture at some time: which shot's, how far into the clip, and how opaque it is over the clips before
 * it in the list and the black behind them all.
 */
export type PictureLayer = { id: string; clipTime: number; opacity: number };

function blackHalf(cut: Cut | null | undefined): number {
  return cut?.kind === "fade_black" ? cut.seconds / 2 : 0;
}

/**
 * The picture at a time, bottom clip first: one clip, two while they dissolve, none in the black before and after the
 * scene. only: that shot alone, as it is, without the scene's transitions and fades.
 */
export function pictureAt(layout: Layout, editing: DraftEditing, time: number, only?: string): PictureLayer[] {
  const { shots } = layout;
  const weighed: { id: string; clipTime: number; weight: number }[] = [];
  shots.forEach((shot, index) => {
    const end = shot.start + shot.seconds;
    if (time < shot.start || time >= end || (only && only !== shot.id)) return;
    let weight = 1;
    if (!only) {
      const before = shots[index - 1];
      const after = shots[index + 1];
      // Over a dissolve, the earlier clip's share goes from 1 to 0 and the later one's from 0 to 1.
      if (before && time < before.start + before.seconds) weight *= (time - shot.start) / (before.start + before.seconds - shot.start);
      if (after && time >= after.start) weight *= (end - time) / (end - after.start);
      const fadeIn = index === 0 ? editing.opening.fade_seconds : blackHalf(shot.cut);
      const fadeOut = after ? blackHalf(after.cut) : editing.ending.fade_seconds;
      if (fadeIn && time - shot.start < fadeIn) weight *= (time - shot.start) / fadeIn;
      if (fadeOut && end - time <= fadeOut) weight *= (end - time) / fadeOut;
    }
    weighed.push({ id: shot.id, clipTime: ms(time - shot.start + shot.offset), weight: clamp(weight, 0, 1) });
  });
  // Each clip's share of the picture, as how opaque it has to be under the clips above it to come to that share.
  let left = 1;
  const layers: PictureLayer[] = [];
  for (const { id, clipTime, weight } of weighed.reverse()) {
    layers.unshift({ id, clipTime, opacity: left > 0 ? clamp(weight / left, 0, 1) : 0 });
    left -= weight;
  }
  return layers;
}

/**
 * The end card at a time, as the preview draws it: whether its background is behind the clips (from the last shot's
 * fade out, when the card is held after the picture), how opaque the graphic is over them, and how dark everything has
 * gone through its fade out to black (0 for not at all).
 */
export type CardLook = { background: boolean; opacity: number; darkness: number };

export function cardAt(layout: Layout, editing: DraftEditing, time: number): CardLook {
  const card = editing.end_card;
  if (!card) return { background: false, opacity: 0, darkness: 0 };
  const held = layout.cardEnd > layout.pictureEnd;
  const background = held && time >= layout.pictureEnd - editing.ending.fade_seconds && time < layout.cardEnd;
  if (time < layout.cardStart || time >= layout.cardEnd) return { background, opacity: 0, darkness: 0 };
  const into = time - layout.cardStart;
  const opacity = card.fade_in_seconds && into < card.fade_in_seconds ? into / card.fade_in_seconds : 1;
  const left = layout.cardEnd - time;
  const darkness = card.fade_out_seconds && left <= card.fade_out_seconds ? 1 - left / card.fade_out_seconds : 0;
  return { background, opacity, darkness };
}

/**
 * Where an end card's graphic sits, as shares of the frame (left, top, width, height): fitted into size of the frame
 * keeping its shape, at its position, kept margin (a share of the frame's height) from the edges it's against.
 */
export function cardBox(
  card: Pick<EndCard, "size" | "position">,
  graphic: { width: number; height: number },
  frame: { width: number; height: number },
  margin: number,
): { left: number; top: number; width: number; height: number } {
  const scale = Math.min((frame.width * card.size) / graphic.width, (frame.height * card.size) / graphic.height);
  const width = Math.min(graphic.width * scale, frame.width);
  const height = Math.min(graphic.height * scale, frame.height);
  const [across, down] = CARD_ANCHORS[card.position];
  const pixels = margin * frame.height;
  const along = (anchor: number, size: number, room: number) =>
    clamp(anchor * (room - size) + pixels * (1 - 2 * anchor), 0, room - size);
  return {
    left: along(across, width, frame.width) / frame.width,
    top: along(down, height, frame.height) / frame.height,
    width: width / frame.width,
    height: height / frame.height,
  };
}

// Where each position puts a graphic, across and down: 0 at the start, 0.5 in the middle, 1 at the end (as assembly's).
export const CARD_ANCHORS: Record<EndCard["position"], [number, number]> = {
  top_left: [0, 0],
  top: [0.5, 0],
  top_right: [1, 0],
  left: [0, 0.5],
  center: [0.5, 0.5],
  right: [1, 0.5],
  bottom_left: [0, 1],
  bottom: [0.5, 1],
  bottom_right: [1, 1],
};

// Showing

/** A sound's loudest level in each of perSecond slices a second, from 0 to 1, to draw it by. */
export function peaks(samples: Float32Array, sampleRate: number, perSecond: number): number[] {
  const size = Math.max(Math.round(sampleRate / perSecond), 1);
  const found: number[] = [];
  for (let start = 0; start < samples.length; start += size) {
    let peak = 0;
    for (let index = start; index < Math.min(start + size, samples.length); index += 1) {
      peak = Math.max(peak, Math.abs(samples[index]));
    }
    found.push(Math.min(peak, 1));
  }
  return found;
}

/** A time as a player shows it: "0:04.2". */
export function clock(seconds: number): string {
  const tenths = Math.max(Math.round(seconds * 10), 0);
  const whole = Math.floor(tenths / 10);
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}.${tenths % 10}`;
}

/** Seconds as typed into a field: a number from 0, or undefined when it isn't one (empty included). */
export function typedSeconds(text: string): number | undefined {
  const trimmed = text.trim();
  if (!trimmed) return undefined;
  const value = Number(trimmed);
  return Number.isFinite(value) && value >= 0 ? value : undefined;
}
