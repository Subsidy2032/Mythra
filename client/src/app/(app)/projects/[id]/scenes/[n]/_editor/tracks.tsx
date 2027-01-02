"use client";

import { useEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent, type ReactNode } from "react";

import { useSceneLabels } from "@/components/numbering";
import type { BedName, ProjectRules, Timeline } from "@/lib/api";
import {
  bedEnd,
  bedPlace,
  clock,
  effectEdit,
  clipSoundKey,
  effectKey,
  heardSpan,
  itemSpan,
  lineKey,
  loopPeriod,
  markHeard,
  markHeardEdge,
  moveBed,
  moveEffect,
  moveLine,
  sceneTime,
  setEndCard,
  shotEdit,
  snap,
  snapTimes,
  trimBed,
  trimEffect,
  trimShot,
  type Draft,
  type Item,
  type Layout,
} from "@/lib/timeline";
import { cutLabel } from "@/lib/transitions";

import type { EditorGraphic } from "./editor";
import styles from "./editor.module.css";
import type { LoadedSound, Preview } from "./preview";
import { Waveform } from "./waveform";

/**
 * What's selected on the timeline, which the inspector shows: something that starts and ends, or the cut into a shot;
 * null for the scene itself.
 */
export type Selection = Item | { kind: "cut"; shot: string } | null;

/** The stretch of the scene the timeline shows: from origin, for seconds. */
export type View = { origin: number; seconds: number };

export const BED_LABELS: Record<BedName, string> = { music: "Music", ambience: "Ambience" };

// How far an arrow key moves what's selected, in seconds, and with Shift held.
const NUDGE = 0.1;
const BIG_NUDGE = 1;
// How near something dragged has to be to a cut, an edge or the playhead to catch on it, in pixels, whatever the zoom.
const SNAP_PIXELS = 6;
// A press that moves less than this, in pixels, is a click, and moves nothing.
const CLICK_PIXELS = 3;
// The times the ruler can be marked every, in seconds; it takes the first that leaves its marks this far apart.
const RULER_STEPS = [0.5, 1, 2, 5, 10, 30, 60];
const RULER_GAP = 64;
// How much of the timeline stays in view before the time, in pixels, when it's scrolled to follow it.
const FOLLOW_MARGIN = 48;

/**
 * A drag: where the pointer took hold and the zoom then, whether it has moved since, and what it changes, by how far.
 * edges: when what's dragged starts and ends in a draft; times: what it can catch on.
 */
type Held = {
  x: number;
  zoom: number;
  moved: boolean;
  gesture: string;
  change: (delta: number) => Draft;
  edges: (draft: Draft) => number[];
  times: number[];
};

/** A time on the ruler: "4 s", "0.5 s". */
const mark = (seconds: number) => `${Math.round(seconds * 10) / 10} s`;

/**
 * The scene along time: its shots, their lines and effects, its ambience and music, and its end card, each a block
 * that's dragged to move it and, by its edges, to trim it (a line plays whole; the end card's edges set how long before
 * the picture's end it comes in and how long it's held after it; a line or an effect the clip makes is where it's
 * marked as heard, and dragging it or its edges moves the mark, which its caption follows). A block or an edge that's
 * dragged catches on the cuts, the other blocks' edges and the playhead, and a line shows where. Arrow keys nudge the
 * block that has the focus. A click on the ruler or between blocks moves the time the preview stands at, and so do the
 * arrow keys while the ruler has the focus. Zoomed in, it scrolls to keep that time in view. only: the one shot shown,
 * in a shot's editor.
 */
export function Tracks({
  timeline,
  draft,
  layout,
  rules,
  view,
  zoom,
  only,
  selection,
  onSelect,
  onChange,
  preview,
  loaded,
  posters,
  lines,
  graphics,
}: {
  timeline: Timeline;
  draft: Draft;
  layout: Layout;
  rules: ProjectRules;
  view: View;
  zoom: number;
  only: string | null;
  selection: Selection;
  onSelect: (selection: Selection) => void;
  // gesture: what's changing the draft (one drag, or a run of one key), whose changes undo as one.
  onChange: (draft: Draft, gesture: string) => void;
  preview: Preview;
  loaded: Record<string, LoadedSound>;
  posters: Record<string, string | null>;
  lines: Record<string, string>;
  graphics: EditorGraphic[];
}) {
  const playhead = useRef<HTMLDivElement>(null);
  const labels = useSceneLabels();
  const ruler = useRef<HTMLDivElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const held = useRef<Held | null>(null);
  // Where in the scene what's being dragged has caught.
  const [caught, setCaught] = useState<number | null>(null);
  const bedSeconds = { music: loaded.music?.seconds, ambience: loaded.ambience?.seconds };
  const x = (time: number) => (time - view.origin) * zoom;

  useEffect(
    () =>
      preview.subscribe((time) => {
        const at = (time - view.origin) * zoom;
        if (playhead.current) playhead.current.style.transform = `translateX(${at}px)`;
        // Zoomed in, the timeline follows the time: when it leaves what's in view (played past the edge, or moved
        // there), the timeline scrolls so it's near the start of what's in view, with what comes next after it.
        const box = scroller.current;
        if (box && (at < box.scrollLeft || at > box.scrollLeft + box.clientWidth)) box.scrollLeft = Math.max(at - FOLLOW_MARGIN, 0);
        // The ruler says where the time stands, between the page's own renders too.
        ruler.current?.setAttribute("aria-valuenow", String(Math.round((time - view.origin) * 100) / 100));
        ruler.current?.setAttribute("aria-valuetext", clock(time - view.origin));
      }),
    [preview, view.origin, zoom],
  );

  /**
   * What a block or one of its edges needs to be dragged: change gives the draft, from how far it has been dragged.
   * catches: what's dragged, and by which of its edges (none when it's moved), so that it stops at the cuts, edges and
   * playhead it comes near (see snap), unless Ctrl (Cmd on a Mac) is held; without it, it catches on nothing.
   */
  function dragged(name: string, change: (delta: number) => Draft, catches?: { item: Item; side?: "start" | "end" }) {
    const edges = (changed: Draft) => {
      const span = catches ? itemSpan(timeline, changed, rules, catches.item, bedSeconds) : null;
      if (!span) return [];
      return catches?.side ? [span[catches.side === "start" ? 0 : 1]] : span;
    };
    const release = () => {
      held.current = null;
      setCaught(null);
    };
    return {
      onPointerDown: (event: PointerEvent<HTMLElement>) => {
        if (event.button !== 0) return;
        event.stopPropagation();
        event.currentTarget.setPointerCapture(event.pointerId);
        // While it plays, the time is somewhere else by the next move.
        const playhead = preview.playing ? null : preview.now();
        const times = catches ? snapTimes(timeline, draft, rules, catches.item, { only, playhead, bedSeconds }) : [];
        const gesture = `${name}-${event.timeStamp}`;
        // It keeps the zoom it's taken at: trimming a scene that fits the view changes how much of it a pixel is.
        held.current = { x: event.clientX, zoom, moved: false, gesture, change, edges, times };
      },
      onPointerMove: (event: PointerEvent<HTMLElement>) => {
        const drag = held.current;
        if (!drag) return;
        const pixels = event.clientX - drag.x;
        if (!drag.moved && Math.abs(pixels) < CLICK_PIXELS) return;
        drag.moved = true;
        // To the hundredth of a second: finer than can be seen or heard, and it keeps the values readable. What it
        // catches on is where it is to the millisecond.
        const delta = Math.round((pixels / drag.zoom) * 100) / 100;
        const times = event.ctrlKey || event.metaKey ? [] : drag.times;
        const { draft: next, at } = snap(drag.change, drag.edges, times, delta, SNAP_PIXELS / drag.zoom);
        setCaught(at);
        onChange(next, drag.gesture);
      },
      onPointerUp: release,
      onPointerCancel: release,
    };
  }

  /** Arrow keys move a block as a drag of that length would. */
  function nudged(name: string, change: (delta: number) => Draft) {
    return (event: KeyboardEvent<HTMLElement>) => {
      if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
      event.preventDefault();
      const step = (event.shiftKey ? BIG_NUDGE : NUDGE) * (event.key === "ArrowLeft" ? -1 : 1);
      onChange(change(step), `key-${name}`);
    };
  }

  /** Moves the time to where the pointer is, and follows it while it's held. */
  const seeking = {
    onPointerDown: (event: PointerEvent<HTMLElement>) => {
      if (event.button !== 0) return;
      event.currentTarget.setPointerCapture(event.pointerId);
      const left = event.currentTarget.getBoundingClientRect().left;
      preview.seek(view.origin + (event.clientX - left) / zoom);
    },
    onPointerMove: (event: PointerEvent<HTMLElement>) => {
      if (!event.currentTarget.hasPointerCapture(event.pointerId)) return;
      const left = event.currentTarget.getBoundingClientRect().left;
      preview.seek(view.origin + (event.clientX - left) / zoom);
    },
  };

  /** Arrow keys on the ruler step the time, and Home and End take it to either end. */
  function stepped(event: KeyboardEvent<HTMLElement>) {
    const step = event.shiftKey ? BIG_NUDGE : NUDGE;
    const to = { ArrowLeft: preview.now() - step, ArrowRight: preview.now() + step, Home: view.origin, End: view.origin + view.seconds }[event.key];
    if (to === undefined) return;
    event.preventDefault();
    preview.seek(Math.round(to * 100) / 100);
  }

  const shown = timeline.shots.map((shot, index) => ({ shot, place: layout.shots[index] })).filter(({ shot }) => !only || shot.id === only);
  const hasLines = shown.some(({ shot }) => shot.line);
  const hasEffects = shown.some(({ shot }) => shot.effects.length > 0);
  // Clips made with sound: what the workflow makes with the picture.
  const hasClipSound = shown.some(({ shot }) => shot.sound);
  const beds = only ? [] : (["ambience", "music"] as const).filter((name) => timeline[name]);
  // Like the beds, a list: none, or the scene's one.
  const cards = only || !draft.editing.end_card ? [] : [draft.editing.end_card];
  const width = Math.max(view.seconds * zoom, 1);
  const step = RULER_STEPS.find((each) => each * zoom >= RULER_GAP) ?? RULER_STEPS[RULER_STEPS.length - 1];
  const marks = Array.from({ length: Math.floor(view.seconds / step) + 1 }, (_, index) => index * step);
  const is = (other: Selection) => JSON.stringify(other) === JSON.stringify(selection);

  return (
    <div className={styles.tracks} role="group" aria-label="Timeline">
      <div className={styles.names} aria-hidden>
        <span className={styles.rulerName} />
        <span>{only ? "Shot" : "Shots"}</span>
        {hasLines && <span>{only ? "Line" : "Lines"}</span>}
        {hasEffects && <span>Effects</span>}
        {hasClipSound && <span>Clip sound</span>}
        {beds.map((name) => (
          <span key={name}>{BED_LABELS[name]}</span>
        ))}
        {cards.length > 0 && <span>End card</span>}
      </div>
      <div ref={scroller} className={styles.scroller} data-timeline-view>
        <div className={styles.lanes} style={{ width }}>
          <div
            ref={ruler}
            className={styles.ruler}
            role="slider"
            tabIndex={0}
            aria-label="Playhead"
            aria-valuemin={0}
            aria-valuemax={Math.round(view.seconds * 100) / 100}
            aria-valuenow={Math.round((preview.now() - view.origin) * 100) / 100}
            onKeyDown={stepped}
            {...seeking}
          >
            {marks.map((time) => (
              <span key={time} style={{ left: time * zoom }}>
                {mark(time)}
              </span>
            ))}
          </div>

          <div className={styles.lane} {...seeking}>
            {shown.map(({ shot, place }) => {
              const edit = shotEdit(draft.editing, shot.id);
              const poster = posters[shot.id];
              const trimmed = edit.trim_start_seconds || edit.trim_end_seconds;
              return (
                <Block
                  key={shot.id}
                  kind="shot"
                  label={`${labels.shot(shot.id)}: plays ${mark(place.seconds)} of its ${mark(shot.clip_seconds)} clip`}
                  left={x(place.start)}
                  width={place.seconds * zoom}
                  selected={is({ kind: "shot", shot: shot.id })}
                  onSelect={() => onSelect({ kind: "shot", shot: shot.id })}
                  // What's cut off the clip, shown beside it in a shot's own editor, where there's room for it.
                  before={only ? edit.trim_start_seconds * zoom : 0}
                  after={only ? edit.trim_end_seconds * zoom : 0}
                  style={poster ? { backgroundImage: `linear-gradient(rgb(0 0 0 / 0.45), rgb(0 0 0 / 0.45)), url("${poster}")` } : undefined}
                  // Catches on nothing: the shot still starts where it did, and what follows moves instead. "Start here"
                  // cuts it at the playhead.
                  startEdge={dragged(`trim-start-${shot.id}`, (delta) =>
                    trimShot(timeline, draft, rules, shot.id, "start", edit.trim_start_seconds + delta),
                  )}
                  endEdge={dragged(
                    `trim-end-${shot.id}`,
                    (delta) => trimShot(timeline, draft, rules, shot.id, "end", edit.trim_end_seconds - delta),
                    { item: { kind: "shot", shot: shot.id }, side: "end" },
                  )}
                >
                  {labels.shot(shot.id)}
                  {trimmed ? <small>trimmed</small> : null}
                </Block>
              );
            })}
            {!only &&
              shown.slice(1).map(({ shot, place }) => (
                <button
                  key={shot.id}
                  type="button"
                  className={styles.cut}
                  style={{ left: x(place.start) }}
                  data-kind={place.cut?.kind ?? "cut"}
                  aria-pressed={is({ kind: "cut", shot: shot.id })}
                  aria-label={`Transition into ${labels.shot(shot.id)}: ${cutLabel(place.cut ?? undefined)}`}
                  title={`Into ${labels.shot(shot.id)}: ${cutLabel(place.cut ?? undefined)}`}
                  onPointerDown={(event) => event.stopPropagation()}
                  onClick={() => onSelect({ kind: "cut", shot: shot.id })}
                />
              ))}
          </div>

          {hasLines && (
            <div className={styles.lane} {...seeking}>
              {shown.map(({ shot, place }) => {
                if (!shot.line) return null;
                const item = { kind: "line", shot: shot.id } as const;
                // One the clip says is made with the clip: its block is where it's marked as heard, which moves its
                // caption, not its sound.
                const fixed = shot.line.in_picture;
                const heard = fixed ? heardSpan(timeline, draft, item) : null;
                const start = heard?.start ?? draft.lineStarts[shot.id] ?? shot.line.start;
                const sound = loaded[lineKey(shot.id)];
                const seconds = heard?.seconds ?? shot.line.seconds ?? sound?.seconds ?? 1;
                const move = (delta: number) =>
                  fixed ? markHeard(timeline, draft, item, start + delta, seconds) : moveLine(timeline, draft, shot.id, start + delta);
                const marked = fixed && shot.video_take !== null;
                const markEdge = (side: "start" | "end") =>
                  dragged(
                    `heard-${side}-${shot.id}`,
                    (delta) => markHeardEdge(timeline, draft, item, side, (side === "start" ? start : start + seconds) + delta),
                    { item, side },
                  );
                return (
                  <Block
                    key={shot.id}
                    kind="line"
                    label={`${labels.shot(shot.id)}'s line: ${fixed ? `said by the clip ${mark(start)} into the shot, for ${mark(seconds)}` : `starts ${mark(start)} into the shot`}`}
                    title={lines[shot.id]}
                    left={x(sceneTime(place, start))}
                    width={seconds * zoom}
                    selected={is(item)}
                    onSelect={() => onSelect(item)}
                    unmade={fixed ? shot.video_take === null : shot.line.take === null}
                    inPicture={fixed}
                    body={!fixed || marked ? dragged(`line-${shot.id}`, move, { item }) : undefined}
                    onKeyDown={!fixed || marked ? nudged(`line-${shot.id}`, move) : undefined}
                    startEdge={marked ? markEdge("start") : undefined}
                    endEdge={marked ? markEdge("end") : undefined}
                  >
                    {sound && <Waveform peaks={sound.peaks} width={seconds * zoom} zoom={zoom} offset={0} />}
                    <span>{lines[shot.id] || "Line"}</span>
                  </Block>
                );
              })}
            </div>
          )}

          {hasEffects && (
            <div className={styles.lane} {...seeking}>
              {shown.flatMap(({ shot, place }) =>
                shot.effects.map((effect) => {
                  const item = { kind: "effect", effect: effect.id } as const;
                  // One the clip makes is where it's marked as heard, which moves its caption, not its sound.
                  const heard = effect.in_picture ? heardSpan(timeline, draft, item) : null;
                  const start = heard?.start ?? draft.effectStarts[effect.id] ?? effect.start;
                  const sound = loaded[effectKey(effect.id)];
                  // As the API measured it, which is what it holds a trim to.
                  const length = effect.seconds;
                  const cut = effectEdit(draft.editing, effect.id);
                  // What's left of its sound once its start and end are cut off.
                  const seconds = heard?.seconds ?? Math.max(length - cut.trim_start_seconds - cut.trim_end_seconds, 0);
                  const move = (delta: number) => moveEffect(timeline, draft, effect.id, start + delta);
                  // A removed effect stays where it was, to be selected and put back, and doesn't move; one the clip
                  // makes is where the clip has it, and removed, it's only left out of the captions.
                  const kept = !cut.removed && !effect.in_picture;
                  const marked = effect.in_picture && shot.video_take !== null && !cut.removed;
                  const shift = (delta: number) => markHeard(timeline, draft, item, start + delta, seconds);
                  const body = marked ? dragged(`heard-${effect.id}`, shift, { item }) : dragged(`effect-${effect.id}`, move, { item });
                  const nudge = marked ? nudged(`heard-${effect.id}`, shift) : nudged(`effect-${effect.id}`, move);
                  const edge = (side: "start" | "end") =>
                    marked
                      ? dragged(
                          `heard-${side}-${effect.id}`,
                          (delta) => markHeardEdge(timeline, draft, item, side, (side === "start" ? start : start + seconds) + delta),
                          { item, side },
                        )
                      : dragged(
                          `effect-${side}-${effect.id}`,
                          (delta) => trimEffect(timeline, draft, rules, effect.id, side, delta, length),
                          { item, side },
                        );
                  const edited = kept || marked;
                  return (
                    <Block
                      key={effect.id}
                      kind="effect"
                      label={`${labels.effect(effect.id)} of ${labels.shot(shot.id)}: ${
                        cut.removed
                          ? effect.in_picture
                            ? "removed from the captions"
                            : "removed"
                          : effect.in_picture
                            ? `in the clip ${mark(start)} into the shot, for ${mark(seconds)}`
                            : `starts ${mark(start)} into the shot`
                      }`}
                      title={effect.description}
                      left={x(sceneTime(place, start))}
                      width={seconds * zoom}
                      selected={is(item)}
                      onSelect={() => onSelect(item)}
                      unmade={effect.in_picture ? shot.video_take === null : effect.take === null}
                      removed={cut.removed}
                      inPicture={effect.in_picture}
                      style={{ "--fade-out": `${cut.fade_out_seconds * zoom}px` } as CSSProperties}
                      body={edited ? body : undefined}
                      onKeyDown={edited ? nudge : undefined}
                      startEdge={edited ? edge("start") : undefined}
                      endEdge={edited ? edge("end") : undefined}
                    >
                      {sound && <Waveform peaks={sound.peaks} width={seconds * zoom} zoom={zoom} offset={cut.trim_start_seconds} />}
                      <span>{effect.description || labels.effect(effect.id)}</span>
                    </Block>
                  );
                }),
              )}
            </div>
          )}

          {hasClipSound && (
            <div className={styles.lane} {...seeking}>
              {shown.map(({ shot, place }) => {
                if (!shot.sound) return null;
                const sound = loaded[clipSoundKey(shot.id)];
                return (
                  <Block
                    key={shot.id}
                    kind="sound"
                    label={`${labels.shot(shot.id)}'s clip sound`}
                    left={x(place.start)}
                    width={place.seconds * zoom}
                    selected={is({ kind: "shot", shot: shot.id })}
                    onSelect={() => onSelect({ kind: "shot", shot: shot.id })}
                    unmade={shot.video_take === null}
                  >
                    {sound && <Waveform peaks={sound.peaks} width={place.seconds * zoom} zoom={zoom} offset={place.offset} />}
                    <span>Clip sound</span>
                  </Block>
                );
              })}
            </div>
          )}

          {beds.map((name) => {
            const bed = timeline[name]!;
            const item = { kind: "bed", bed: name } as const;
            const place = bedPlace(layout, draft.editing, name, rules);
            const sound = loaded[name];
            const length = sound?.seconds ?? bed.seconds;
            const end = bedEnd(bed, place, length);
            const seconds = Math.max(end - place.start, 0);
            const period = bed.loop ? loopPeriod(length, rules.mix.loop_crossfade_seconds) : null;
            const move = (delta: number) => moveBed(timeline, draft, rules, name, delta);
            return (
              <div key={name} className={styles.lane} {...seeking}>
                <Block
                  kind="bed"
                  label={`${BED_LABELS[name]}: from ${mark(place.start)} to ${mark(end)}`}
                  left={x(place.start)}
                  width={seconds * zoom}
                  selected={is(item)}
                  onSelect={() => onSelect(item)}
                  unmade={bed.take === null}
                  style={{ "--fade-in": `${place.fade_in * zoom}px`, "--fade-out": `${place.fade_out * zoom}px` } as CSSProperties}
                  body={dragged(`bed-${name}`, move, { item })}
                  onKeyDown={nudged(`bed-${name}`, move)}
                  startEdge={dragged(`bed-start-${name}`, (delta) => trimBed(timeline, draft, rules, name, "start", place.start + delta), {
                    item,
                    side: "start",
                  })}
                  endEdge={dragged(`bed-end-${name}`, (delta) => trimBed(timeline, draft, rules, name, "end", end + delta), {
                    item,
                    side: "end",
                  })}
                >
                  {sound && <Waveform peaks={sound.peaks} width={seconds * zoom} zoom={zoom} offset={place.offset} period={period} />}
                  <span>{BED_LABELS[name]}</span>
                </Block>
              </div>
            );
          })}

          {cards.map((card) => {
            const graphic = graphics.find((each) => each.id === card.graphic);
            return (
              <div key="end_card" className={styles.lane} {...seeking}>
                <Block
                  kind="end_card"
                  label={`End card: from ${mark(layout.cardStart)} to ${mark(layout.cardEnd)}`}
                  title={graphic?.name}
                  left={x(layout.cardStart)}
                  width={(layout.cardEnd - layout.cardStart) * zoom}
                  selected={is({ kind: "end_card" })}
                  onSelect={() => onSelect({ kind: "end_card" })}
                  unmade={!graphic}
                  style={
                    {
                      "--fade-in": `${card.fade_in_seconds * zoom}px`,
                      "--fade-out": `${card.fade_out_seconds * zoom}px`,
                      "--card-background": card.background,
                      ...(graphic ? { backgroundImage: `url("${graphic.url}")` } : {}),
                    } as CSSProperties
                  }
                  startEdge={dragged(
                    "end-card-start",
                    (delta) => setEndCard(timeline, draft, rules, { over_seconds: card.over_seconds - delta }),
                    { item: { kind: "end_card" }, side: "start" },
                  )}
                  endEdge={dragged(
                    "end-card-end",
                    (delta) => setEndCard(timeline, draft, rules, { after_seconds: card.after_seconds + delta }),
                    { item: { kind: "end_card" }, side: "end" },
                  )}
                >
                  <span>{graphic?.name ?? "End card"}</span>
                </Block>
              </div>
            );
          })}

          <div ref={playhead} className={styles.playhead} aria-hidden />
          {caught !== null && <div className={styles.caught} style={{ left: x(caught) }} data-caught aria-hidden />}
        </div>
      </div>
    </div>
  );
}

type Handlers = {
  onPointerDown: (event: PointerEvent<HTMLElement>) => void;
  onPointerMove: (event: PointerEvent<HTMLElement>) => void;
  onPointerUp: () => void;
  onPointerCancel: () => void;
};

/**
 * Something on the timeline. body: what dragging it does, for one that moves; startEdge, endEdge: what dragging its
 * edges does, for one that's trimmed. unmade: nothing is made for it yet. before, after: how much is cut off it on
 * each side, in pixels, drawn beside it.
 */
function Block({
  kind,
  label,
  title,
  left,
  width,
  selected,
  onSelect,
  unmade,
  removed,
  inPicture,
  before = 0,
  after = 0,
  style,
  body,
  startEdge,
  endEdge,
  onKeyDown,
  children,
}: {
  kind: "shot" | "line" | "effect" | "sound" | "bed" | "end_card";
  label: string;
  title?: string;
  left: number;
  width: number;
  selected: boolean;
  onSelect: () => void;
  unmade?: boolean;
  // Left out of the scene, so drawn faded and crossed out.
  removed?: boolean;
  // Part of the clip's sound, so it's where the clip has it: dragging it moves where it's marked as heard, which its
  // caption follows, not the sound.
  inPicture?: boolean;
  before?: number;
  after?: number;
  style?: CSSProperties;
  body?: Handlers;
  startEdge?: Handlers;
  endEdge?: Handlers;
  onKeyDown?: (event: KeyboardEvent<HTMLElement>) => void;
  children: ReactNode;
}) {
  /** Taking hold of an edge selects the block too. */
  const grabbed = (edge: Handlers) => (event: PointerEvent<HTMLElement>) => {
    onSelect();
    edge.onPointerDown(event);
  };
  return (
    <>
      {before > 0 && <span className={styles.cutOff} style={{ left: left - before, width: before }} aria-hidden />}
      {after > 0 && <span className={styles.cutOff} style={{ left: left + width, width: after }} aria-hidden />}
      <div
        role="button"
        tabIndex={0}
        className={styles.block}
        data-kind={kind}
        data-moves={body ? "" : undefined}
        data-unmade={unmade ? "" : undefined}
        data-removed={removed ? "" : undefined}
        data-in-picture={inPicture ? "" : undefined}
        aria-pressed={selected}
        aria-label={label}
        title={title}
        style={{ ...style, left, width: Math.max(width, 2) }}
        {...body}
        // A block that doesn't move still keeps a click on it from moving the time.
        onPointerDown={(event) => {
          onSelect();
          if (body) body.onPointerDown(event);
          else event.stopPropagation();
        }}
        onFocus={onSelect}
        onKeyDown={(event) => {
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            event.stopPropagation();
            onSelect();
          }
          onKeyDown?.(event);
        }}
      >
        {startEdge && <span className={styles.edge} data-side="start" aria-hidden {...startEdge} onPointerDown={grabbed(startEdge)} />}
        <span className={styles.blockBody}>{children}</span>
        {endEdge && <span className={styles.edge} data-side="end" aria-hidden {...endEdge} onPointerDown={grabbed(endEdge)} />}
      </div>
    </>
  );
}
