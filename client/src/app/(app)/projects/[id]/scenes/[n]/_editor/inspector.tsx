"use client";

import { useEffect, useState, type ReactNode } from "react";

import controls from "@/components/controls.module.css";
import type { BedName, ProjectRules, Timeline } from "@/lib/api";
import { idLabel } from "@/lib/scene-board";
import {
  bedPlace,
  edgeHere,
  effectEdit,
  moveEffect,
  moveLine,
  resetBed,
  setBed,
  setCut,
  setEdge,
  setEffect,
  setLineGain,
  shotEdit,
  trimShot,
  UNPLACED,
  type Draft,
  type Item,
  type Layout,
} from "@/lib/timeline";
import { CUT_KINDS } from "@/lib/transitions";

import styles from "./editor.module.css";
import { NumberField } from "./number-field";
import type { Preview } from "./preview";
import { BED_LABELS, type Selection } from "./tracks";

/**
 * The exact values of what's selected on the timeline, and of the scene's opening and ending when nothing is. Every
 * change shows on the timeline and is heard at once. only: a shot's own editor, which has no scene to show. What
 * starts and ends also has "Start here" and "End here", which put its start or end at the time the timeline stands
 * at (onHere does it; see edgeHere); bedSeconds: how long the music's and ambience's files last, where the preview
 * knows.
 */
export function Inspector({
  timeline,
  draft,
  layout,
  rules,
  selection,
  only,
  preview,
  bedSeconds,
  onChange,
  onHere,
}: {
  timeline: Timeline;
  draft: Draft;
  layout: Layout;
  rules: ProjectRules;
  selection: Selection;
  only: string | null;
  preview: Preview;
  bedSeconds: Partial<Record<BedName, number | null>>;
  // gesture: the field being typed in, whose changes undo as one.
  onChange: (draft: Draft, gesture: string) => void;
  onHere: (item: Item, side: "start" | "end") => void;
}) {
  const level = { unit: "dB", step: 1, min: rules.min_gain_db, max: rules.max_gain_db };
  const panel = (title: string, fields: ReactNode, hint?: ReactNode, item?: Item) => (
    <section className={`${styles.inspector} ${controls.fields}`} aria-label={title}>
      <h3>{title}</h3>
      <div className={styles.fields}>
        {fields}
        {item && (
          <Here timeline={timeline} draft={draft} rules={rules} item={item} preview={preview} bedSeconds={bedSeconds} onHere={onHere} />
        )}
      </div>
      {hint && <p className={controls.hint}>{hint}</p>}
    </section>
  );

  if (selection?.kind === "shot") {
    const shot = timeline.shots.find((each) => each.id === selection.shot);
    const place = layout.shots.find((each) => each.id === selection.shot);
    if (!shot || !place) return null;
    const edit = shotEdit(draft.editing, shot.id);
    const trim = (side: "start" | "end") => (value: number | null) =>
      onChange(trimShot(timeline, draft, rules, shot.id, side, value ?? 0), `trim-${side}-${shot.id}`);
    return panel(
      idLabel(shot.id),
      <>
        <NumberField label="Cut from its start" value={edit.trim_start_seconds} min={0} onChange={trim("start")} />
        <NumberField label="Cut from its end" value={edit.trim_end_seconds} min={0} onChange={trim("end")} />
      </>,
      <>
        Plays {place.seconds} s of its {shot.clip_seconds} s clip. A trim stops at the shot&apos;s line and effects, which
        stay where they are against the picture; the clip itself isn&apos;t made again.
      </>,
      { kind: "shot", shot: shot.id },
    );
  }

  if (selection?.kind === "line") {
    const shot = timeline.shots.find((each) => each.id === selection.shot);
    if (!shot?.line) return null;
    const start = draft.lineStarts[shot.id] ?? shot.line.start;
    const moved = start !== shot.line.start;
    return panel(
      `${idLabel(shot.id)}'s line`,
      <>
        <NumberField
          label="Starts, into the shot"
          value={start}
          min={0}
          onChange={(value) => onChange(moveLine(timeline, draft, shot.id, value ?? 0), `line-start-${shot.id}`)}
        />
        <NumberField
          label="Level"
          value={shotEdit(draft.editing, shot.id).line_gain_db}
          {...level}
          onChange={(value) => onChange(setLineGain(draft, rules, shot.id, value ?? 0), `line-gain-${shot.id}`)}
        />
      </>,
      shot.line.lip_synced ? (
        moved ? (
          <strong className={styles.warning}>
            The mouth is synced to where the line was: saving puts this shot&apos;s lip sync out of date, and making it
            again calls its model.
          </strong>
        ) : (
          "The shot's mouth is synced to this line, so moving it needs lip sync again."
        )
      ) : (
        "Seconds from the start of the shot's clip. A level of 0 dB is the mix's own."
      ),
      { kind: "line", shot: shot.id },
    );
  }

  if (selection?.kind === "effect") {
    const shot = timeline.shots.find((each) => each.effects.some((effect) => effect.id === selection.effect));
    const effect = shot?.effects.find((each) => each.id === selection.effect);
    if (!shot || !effect) return null;
    const cut = effectEdit(draft.editing, effect.id);
    const length = effect.seconds;
    const set = (field: keyof typeof cut) => (value: number | null) =>
      onChange(setEffect(draft, rules, effect.id, { [field]: value ?? 0 }, length), `effect-${field}-${effect.id}`);
    const plays = Math.round((length - cut.trim_start_seconds - cut.trim_end_seconds) * 100) / 100;
    return panel(
      `${idLabel(effect.id)} · ${idLabel(shot.id)}`,
      <>
        <NumberField
          label="Starts, into the shot"
          value={draft.effectStarts[effect.id] ?? effect.start}
          min={0}
          onChange={(value) => onChange(moveEffect(timeline, draft, effect.id, value ?? 0), `effect-start-${effect.id}`)}
        />
        <NumberField label="Cut from its start" value={cut.trim_start_seconds} min={0} onChange={set("trim_start_seconds")} />
        <NumberField label="Cut from its end" value={cut.trim_end_seconds} min={0} onChange={set("trim_end_seconds")} />
        <NumberField label="Fade out" value={cut.fade_out_seconds} min={0} max={rules.max_bed_fade_seconds} onChange={set("fade_out_seconds")} />
        <NumberField label="Level" value={cut.gain_db} {...level} onChange={set("gain_db")} />
      </>,
      <>
        {effect.description ? `${effect.description}. ` : ""}Plays {plays} s of its {Math.round(length * 100) / 100} s. Drag
        its edges to shorten it, and give a cut-off end a fade out so it doesn&apos;t stop short; the sound itself
        isn&apos;t made again.
      </>,
      { kind: "effect", effect: effect.id },
    );
  }

  if (selection?.kind === "bed") {
    const name = selection.bed;
    const bed = timeline[name];
    if (!bed) return null;
    const edit = draft.editing[name];
    const place = bedPlace(layout, draft.editing, name, rules);
    const set = (field: keyof typeof edit) => (value: number | null) =>
      onChange(setBed(draft, rules, name, { [field]: value }), `bed-${field}-${name}`);
    const whole = JSON.stringify(edit) === JSON.stringify(UNPLACED);
    return panel(
      BED_LABELS[name],
      <>
        <NumberField label="Comes in at" value={edit.start_seconds} min={0} empty={`${place.start}`} onChange={set("start_seconds")} />
        <NumberField label="Goes out at" value={edit.end_seconds} min={0} empty={`${place.end}`} onChange={set("end_seconds")} />
        <NumberField
          label="Starts, into its file"
          value={edit.offset_seconds}
          min={0}
          onChange={(value) => set("offset_seconds")(value ?? 0)}
        />
        <NumberField
          label="Fade in"
          value={edit.fade_in_seconds}
          min={0}
          max={rules.max_bed_fade_seconds}
          empty={`${place.fade_in}`}
          onChange={set("fade_in_seconds")}
        />
        <NumberField
          label="Fade out"
          value={edit.fade_out_seconds}
          min={0}
          max={rules.max_bed_fade_seconds}
          empty={`${place.fade_out}`}
          onChange={set("fade_out_seconds")}
        />
        <NumberField label="Level" value={edit.gain_db} {...level} onChange={(value) => set("gain_db")(value ?? 0)} />
        <button type="button" className={controls.secondary} disabled={whole} onClick={() => onChange(resetBed(draft, name), `bed-reset-${name}`)}>
          Reset
        </button>
      </>,
      <>
        Times are from the scene&apos;s start. Left empty, it comes in and goes out with the picture and fades as the
        scene does.{" "}
        {bed.loop
          ? "It repeats to fill its place, so dragging it slides its sound under the picture."
          : "Drag it to move it, or its edges to shorten it."}
      </>,
      { kind: "bed", bed: name },
    );
  }

  if (selection?.kind === "cut") {
    const place = layout.shots.find((each) => each.id === selection.shot);
    const cut = place?.cut;
    if (!place || !cut) return null;
    const name = `Transition into ${idLabel(place.id)}`;
    return panel(
      name,
      <>
        <fieldset className={styles.kinds}>
          <legend>How it begins</legend>
          {CUT_KINDS.map((each) => (
            <label key={each.kind} title={each.hint}>
              <input
                type="radio"
                name={`cut-${place.id}`}
                checked={cut.kind === each.kind}
                onChange={() => onChange(setCut(draft, rules, place.id, { kind: each.kind, seconds: cut.seconds }), `cut-kind-${place.id}`)}
              />
              {each.label}
            </label>
          ))}
        </fieldset>
        {cut.kind !== "cut" && (
          <NumberField
            label="Over"
            value={cut.seconds}
            min={0.1}
            max={rules.max_transition_seconds}
            onChange={(value) => value && onChange(setCut(draft, rules, place.id, { kind: cut.kind, seconds: value }), `cut-seconds-${place.id}`)}
          />
        )}
      </>,
      <>{CUT_KINDS.find((each) => each.kind === cut.kind)?.hint} A transition takes at most half of each shot it touches.</>,
    );
  }

  if (only) {
    return (
      <section className={styles.inspector} aria-label="Nothing selected">
        <p className={controls.hint}>
          Drag the shot&apos;s edges to cut time off its start or end, and its line and effects to move them against the
          picture. Select one for its exact values.
        </p>
      </section>
    );
  }
  const { opening, ending } = draft.editing;
  const edge = (which: "opening" | "ending", field: "fade_seconds" | "black_seconds") => (value: number | null) =>
    onChange(setEdge(draft, rules, which, { [field]: value ?? 0 }), `edge-${which}-${field}`);
  return panel(
    "How the scene opens and ends",
    <>
      <NumberField label="Black before" value={opening.black_seconds} min={0} max={rules.max_black_seconds} onChange={edge("opening", "black_seconds")} />
      <NumberField label="Fade in" value={opening.fade_seconds} min={0} max={rules.max_transition_seconds} onChange={edge("opening", "fade_seconds")} />
      <NumberField label="Fade out" value={ending.fade_seconds} min={0} max={rules.max_transition_seconds} onChange={edge("ending", "fade_seconds")} />
      <NumberField label="Black after" value={ending.black_seconds} min={0} max={rules.max_black_seconds} onChange={edge("ending", "black_seconds")} />
    </>,
    "Select a block on the timeline for its own values. Fades go over the first and last shot; black adds to the scene's length.",
  );
}

// What each button does, by what's selected: a shot is only cut and a line only moved; the rest are cut at a time
// inside them and moved to one outside.
const HERE: Record<Item["kind"], { start: string; end: string }> = {
  shot: { start: "Cuts off what the shot plays before the time the timeline stands at", end: "Cuts off what the shot plays after it" },
  line: { start: "Moves the line to start at the time the timeline stands at", end: "Moves the line to end there" },
  effect: {
    start: "At a time inside it, cuts off what's before; at another, moves it to start there",
    end: "At a time inside it, cuts off what's after; at another, moves it to end there",
  },
  bed: {
    start: "At a time inside it, cuts off what's before; at another, moves it to start there",
    end: "At a time inside it, cuts off what's after; at another, moves it to end there",
  },
};

/**
 * "Start here" and "End here" for what's selected: each puts its start, or its end, at the time the timeline stands
 * at, and can't be pressed when nothing would change (a shot, when the time isn't inside it).
 */
function Here({
  timeline,
  draft,
  rules,
  item,
  preview,
  bedSeconds,
  onHere,
}: {
  timeline: Timeline;
  draft: Draft;
  rules: ProjectRules;
  item: Item;
  preview: Preview;
  bedSeconds: Partial<Record<BedName, number | null>>;
  onHere: (item: Item, side: "start" | "end") => void;
}) {
  const [time, setTime] = useState(() => preview.now());
  useEffect(() => preview.subscribe((now) => setTime(now)), [preview]);
  const changes = (side: "start" | "end") => edgeHere(timeline, draft, rules, item, side, time, bedSeconds) !== draft;
  return (
    <span className={styles.here} role="group" aria-label="At the playhead">
      <button
        type="button"
        className={controls.secondary}
        disabled={!changes("start")}
        title={`${HERE[item.kind].start} ([)`}
        onClick={() => onHere(item, "start")}
      >
        Start here
      </button>
      <button
        type="button"
        className={controls.secondary}
        disabled={!changes("end")}
        title={`${HERE[item.kind].end} (])`}
        onClick={() => onHere(item, "end")}
      >
        End here
      </button>
    </span>
  );
}
