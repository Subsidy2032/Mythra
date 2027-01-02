"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";

import controls from "@/components/controls.module.css";
import { useNames } from "@/components/names";
import { useSceneLabels } from "@/components/numbering";
import type { BedName, CardPosition, ProjectRules, Timeline, TimelineShot } from "@/lib/api";
import { graphicName, isColor } from "@/lib/graphics";
import { imageError } from "@/lib/project-form";
import { EDITS_WAIT } from "@/lib/scene-board";
import {
  bedPlace,
  edgeHere,
  effectEdit,
  heardItem,
  heardSpan,
  markHeard,
  MIN_HEARD_SECONDS,
  moveEffect,
  moveLine,
  resetBed,
  resetHeard,
  setBed,
  setCut,
  setEdge,
  setEffect,
  removable,
  setEffectRemoved,
  setEndCard,
  setLineGain,
  setSoundGain,
  shotEdit,
  trimShot,
  UNPLACED,
  type Draft,
  type HeardItem,
  type Item,
  type Layout,
} from "@/lib/timeline";
import { CUT_KINDS } from "@/lib/transitions";

import type { AddGraphic, EditorGraphic } from "./editor";
import styles from "./editor.module.css";
import { NumberField } from "./number-field";
import type { Preview } from "./preview";
import { BED_LABELS, type Selection } from "./tracks";

/**
 * The exact values of what's selected on the timeline, and of the scene's opening and ending when nothing is. Every
 * change shows on the timeline and is heard at once. only: a shot's own editor, which has no scene to show. What
 * starts and ends also has "Start here" and "End here", which put its start or end at the time the timeline stands
 * at (onHere does it; see edgeHere); bedSeconds: how long the music's and ambience's files last, where the preview
 * knows. graphics: the project's, for the end card, which onAddGraphic adds to (not while busy: a script is being written).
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
  onSelect,
  graphics,
  busy,
  onAddGraphic,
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
  onSelect: (selection: Selection) => void;
  graphics: EditorGraphic[];
  busy: boolean;
  onAddGraphic: AddGraphic;
}) {
  const names = useNames();
  const labels = useSceneLabels();
  const level = { unit: "dB", step: 1, min: rules.min_gain_db, max: rules.max_gain_db };
  // What's selected can be let go of, to come back to the scene's own values (a shot's editor has none).
  const back = only || !selection ? undefined : () => onSelect(null);
  const panel = (title: string, fields: ReactNode, hint?: ReactNode, item?: Item) => (
    <section className={`${styles.inspector} ${controls.fields}`} aria-label={title}>
      <PanelHeading title={title} onBack={back} />
      <div className={styles.fields}>
        {fields}
        {item && (
          <Here timeline={timeline} draft={draft} rules={rules} item={item} preview={preview} bedSeconds={bedSeconds} onHere={onHere} />
        )}
      </div>
      {hint && <p className={controls.hint}>{hint}</p>}
    </section>
  );

  // What's edited about a shot, its line and its effects belongs to the video take it plays, so not before there's one.
  const ofTake = (shot: TimelineShot) =>
    shot.video_take === null ? (
      <>
        {labels.shot(shot.id)}&apos;s video isn&apos;t made yet. What&apos;s edited about a shot belongs to the video take
        it&apos;s made on, so it can be edited once there&apos;s one. Until then, the script sets how long it runs and
        when its sounds start.
      </>
    ) : (
      <>
        Set for video take {shot.video_take}: another take of the shot plays as the script plans it, and this one keeps
        what&apos;s set here.
      </>
    );

  // Where a line or an effect the clip makes is marked as heard, which its caption shows, and a way back to where the
  // script plans it (planned).
  const heardFields = (item: HeardItem, shot: TimelineShot, planned: { start: number; seconds: number | null }) => {
    const span = heardSpan(timeline, draft, item);
    if (!span) return null;
    const unmade = shot.video_take === null;
    const key = item.kind === "line" ? item.shot : item.effect;
    const asPlanned = span.start === planned.start && span.seconds === planned.seconds;
    return (
      <>
        <NumberField
          label="Heard from, into the shot"
          value={span.start}
          min={0}
          disabled={unmade}
          onChange={(value) => onChange(markHeard(timeline, draft, item, value ?? 0, span.seconds), `heard-start-${key}`)}
        />
        <NumberField
          label="Heard for"
          value={span.seconds}
          min={MIN_HEARD_SECONDS}
          disabled={unmade}
          onChange={(value) => onChange(markHeard(timeline, draft, item, span.start, value ?? 0), `heard-seconds-${key}`)}
        />
        <button
          type="button"
          className={controls.secondary}
          disabled={unmade || asPlanned}
          onClick={() => onChange(resetHeard(timeline, draft, item), `heard-reset-${key}`)}
        >
          Where the script plans it
        </button>
      </>
    );
  };

  if (selection?.kind === "shot") {
    const shot = timeline.shots.find((each) => each.id === selection.shot);
    const place = layout.shots.find((each) => each.id === selection.shot);
    if (!shot || !place) return null;
    const edit = shotEdit(draft.editing, shot.id);
    const unmade = shot.video_take === null;
    const trim = (side: "start" | "end") => (value: number | null) =>
      onChange(trimShot(timeline, draft, rules, shot.id, side, value ?? 0), `trim-${side}-${shot.id}`);
    return panel(
      labels.shot(shot.id),
      <>
        <NumberField label="Cut from its start" value={edit.trim_start_seconds} min={0} disabled={unmade} onChange={trim("start")} />
        <NumberField label="Cut from its end" value={edit.trim_end_seconds} min={0} disabled={unmade} onChange={trim("end")} />
        {shot.sound && (
          <NumberField
            label="Clip sound level"
            value={edit.sound_gain_db}
            {...level}
            disabled={unmade}
            onChange={(value) => onChange(setSoundGain(draft, rules, shot.id, value ?? 0), `sound-gain-${shot.id}`)}
          />
        )}
      </>,
      unmade ? (
        ofTake(shot)
      ) : (
        <>
          Plays {place.seconds} s of its {shot.clip_seconds} s clip. A trim stops at the shot&apos;s line and effects, which
          stay where they are against the picture; the clip itself isn&apos;t made again.{" "}
          {shot.sound && <>Its clip was made with its {soundKinds(shot.sound.kinds)}, which play at the clip sound level. </>}
          {ofTake(shot)}
        </>
      ),
      { kind: "shot", shot: shot.id },
    );
  }

  if (selection?.kind === "line") {
    const shot = timeline.shots.find((each) => each.id === selection.shot);
    if (!shot?.line) return null;
    if (shot.line.in_picture) {
      const item = { kind: "line", shot: shot.id } as const;
      return panel(
        `${labels.shot(shot.id)}'s line`,
        heardFields(item, shot, { start: shot.line.planned_start, seconds: shot.line.planned_seconds }),
        <>
          The clip says it, so it&apos;s part of the clip&apos;s sound and can&apos;t be moved or leveled on its own; to
          change it, change the script and make the video again. Mark where the clip says it, by ear and by the clip
          sound&apos;s waveform: its caption shows then, and the music drops under it. The script plans it{" "}
          {shot.line.planned_start} s in, for about {shot.line.planned_seconds} s, as long as its words take.{" "}
          {ofTake(shot)}
        </>,
        item,
      );
    }
    const start = draft.lineStarts[shot.id] ?? shot.line.start;
    const moved = start !== shot.line.start;
    const unmade = shot.video_take === null;
    return panel(
      `${labels.shot(shot.id)}'s line`,
      <>
        <NumberField
          label="Starts, into the shot"
          value={start}
          min={0}
          disabled={unmade}
          onChange={(value) => onChange(moveLine(timeline, draft, shot.id, value ?? 0), `line-start-${shot.id}`)}
        />
        <NumberField
          label="Level"
          value={shotEdit(draft.editing, shot.id).line_gain_db}
          {...level}
          disabled={unmade}
          onChange={(value) => onChange(setLineGain(draft, rules, shot.id, value ?? 0), `line-gain-${shot.id}`)}
        />
      </>,
      <>
        {shot.line.lip_synced ? (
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
        )}{" "}
        {ofTake(shot)}
      </>,
      { kind: "line", shot: shot.id },
    );
  }

  if (selection?.kind === "effect") {
    const shot = timeline.shots.find((each) => each.effects.some((effect) => effect.id === selection.effect));
    const effect = shot?.effects.find((each) => each.id === selection.effect);
    if (!shot || !effect) return null;
    if (effect.in_picture) {
      const item = { kind: "effect", effect: effect.id } as const;
      const title = `${labels.effect(effect.id)} · ${labels.shot(shot.id)}`;
      const removing = (removed: boolean) => onChange(setEffectRemoved(draft, effect.id, removed), `effect-removed-${effect.id}`);
      // Removed, the clip keeps its sound, if it has it: only its caption goes.
      if (effectEdit(draft.editing, effect.id).removed) {
        return panel(
          title,
          <button type="button" className={controls.secondary} onClick={() => removing(false)}>
            Put it back
          </button>,
          <>
            {effect.description ? `${effect.description}. ` : ""}Left out of the captions, for when the clip doesn&apos;t
            have it, or it shouldn&apos;t be captioned. It stays in the clip&apos;s sound if it&apos;s there, and in the
            script; put back, it&apos;s captioned where it was marked. {ofTake(shot)}
          </>,
        );
      }
      return panel(
        title,
        <>
          {heardFields(item, shot, { start: effect.planned_start, seconds: effect.planned_seconds })}
          <button type="button" className={controls.secondary} disabled={!removable(timeline, effect.id)} onClick={() => removing(true)}>
            Remove from the captions
          </button>
        </>,
        <>
          {effect.description ? `${effect.description}. ` : ""}Part of the clip&apos;s sound: it can&apos;t be moved,
          trimmed or leveled on its own (change it in the script and make the video again; the shot&apos;s clip sound
          level sets how loud it is). Mark where the clip has it, for its caption, or remove it (or Delete) when the clip
          doesn&apos;t have it, or it shouldn&apos;t be captioned. The script plans it {effect.planned_start} s in, for{" "}
          {effect.planned_seconds} s. {ofTake(shot)}
        </>,
        item,
      );
    }
    const cut = effectEdit(draft.editing, effect.id);
    const unmade = shot.video_take === null;
    const length = effect.seconds;
    const set = (field: keyof typeof cut) => (value: number | null) =>
      onChange(setEffect(draft, rules, effect.id, { [field]: value ?? 0 }, length), `effect-${field}-${effect.id}`);
    const plays = Math.round((length - cut.trim_start_seconds - cut.trim_end_seconds) * 100) / 100;
    const title = `${labels.effect(effect.id)} · ${labels.shot(shot.id)}`;
    const removing = (removed: boolean) => onChange(setEffectRemoved(draft, effect.id, removed), `effect-removed-${effect.id}`);
    if (cut.removed) {
      return panel(
        title,
        <button type="button" className={controls.secondary} onClick={() => removing(false)}>
          Put it back
        </button>,
        <>
          {effect.description ? `${effect.description}. ` : ""}Removed: the {names.scene} and its captions leave it out. It
          stays in the script with its sound, and put back, it plays as it was set. {ofTake(shot)}
        </>,
      );
    }
    return panel(
      title,
      <>
        <NumberField
          label="Starts, into the shot"
          value={draft.effectStarts[effect.id] ?? effect.start}
          min={0}
          disabled={unmade}
          onChange={(value) => onChange(moveEffect(timeline, draft, effect.id, value ?? 0), `effect-start-${effect.id}`)}
        />
        <NumberField label="Cut from its start" value={cut.trim_start_seconds} min={0} disabled={unmade} onChange={set("trim_start_seconds")} />
        <NumberField label="Cut from its end" value={cut.trim_end_seconds} min={0} disabled={unmade} onChange={set("trim_end_seconds")} />
        <NumberField
          label="Fade out"
          value={cut.fade_out_seconds}
          min={0}
          max={rules.max_bed_fade_seconds}
          disabled={unmade}
          onChange={set("fade_out_seconds")}
        />
        <NumberField label="Level" value={cut.gain_db} {...level} disabled={unmade} onChange={set("gain_db")} />
        <button type="button" className={controls.secondary} disabled={unmade} onClick={() => removing(true)}>
          Remove from the {names.scene}
        </button>
      </>,
      <>
        {effect.description ? `${effect.description}. ` : ""}
        {!unmade && (
          <>
            Plays {plays} s of its {Math.round(length * 100) / 100} s. Drag its edges to shorten it, and give a cut-off end
            a fade out so it doesn&apos;t stop short; the sound itself isn&apos;t made again. Removed (or Delete), it&apos;s
            left out of the {names.scene} and its captions but stays in the script.{" "}
          </>
        )}
        {ofTake(shot)}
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
        Times are from the {names.scene}&apos;s start. Left empty, it comes in and goes out with the picture and fades
        as the {names.scene} does.{" "}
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
    const name = `Transition into ${labels.shot(place.id)}`;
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

  if (selection?.kind === "end_card") {
    return (
      <EndCardPanel
        timeline={timeline}
        draft={draft}
        layout={layout}
        rules={rules}
        graphics={graphics}
        busy={busy}
        onChange={onChange}
        onAddGraphic={onAddGraphic}
        onBack={back}
        here={<Here timeline={timeline} draft={draft} rules={rules} item={selection} preview={preview} bedSeconds={bedSeconds} onHere={onHere} />}
      />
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
    `How the ${names.scene} opens and ends`,
    <>
      <NumberField label="Black before" value={opening.black_seconds} min={0} max={rules.max_black_seconds} onChange={edge("opening", "black_seconds")} />
      <NumberField label="Fade in" value={opening.fade_seconds} min={0} max={rules.max_transition_seconds} onChange={edge("opening", "fade_seconds")} />
      <NumberField label="Fade out" value={ending.fade_seconds} min={0} max={rules.max_transition_seconds} onChange={edge("ending", "fade_seconds")} />
      <NumberField label="Black after" value={ending.black_seconds} min={0} max={rules.max_black_seconds} onChange={edge("ending", "black_seconds")} />
      <button type="button" className={controls.secondary} onClick={() => onSelect({ kind: "end_card" })}>
        {draft.editing.end_card ? "End card…" : "Add an end card…"}
      </button>
    </>,
    `Select a block on the timeline for its own values. Fades go over the first and last shot; black adds to the ${names.scene}'s length.`,
  );
}

const SOUND_NAMES: Record<string, string> = {
  line: "line",
  effect: "sound effects",
  ambience: "ambience",
  music: "music",
};

/** "line and sound effects": the kinds of sound a clip was made with. */
function soundKinds(kinds: string[]): string {
  const names = kinds.map((kind) => SOUND_NAMES[kind] ?? kind);
  return names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names.at(-1)}` : (names[0] ?? "");
}

/** A panel's title, with a way back to the scene's own values (onBack) when there is one. */
function PanelHeading({ title, onBack }: { title: string; onBack: (() => void) | undefined }) {
  const names = useNames();
  return (
    <div className={styles.panelHeading}>
      <h3>{title}</h3>
      {onBack && (
        <button type="button" className={styles.back} onClick={onBack}>
          ← How the {names.scene} opens and ends
        </button>
      )}
    </div>
  );
}

// The positions in the order the grid shows them: by rows, from the top left.
const POSITION_LABELS: Record<CardPosition, string> = {
  top_left: "Top left",
  top: "Top",
  top_right: "Top right",
  left: "Left",
  center: "Middle",
  right: "Right",
  bottom_left: "Bottom left",
  bottom: "Bottom",
  bottom_right: "Bottom right",
};

/**
 * The end card: which of the project's graphics it shows (or one uploaded here), how long before the picture's end it
 * comes in and how long it's held after it, its fades, its size and place in the frame, and its background. here: the
 * "Start here" and "End here" buttons, once there's a card.
 */
function EndCardPanel({
  timeline,
  draft,
  layout,
  rules,
  graphics,
  busy,
  onChange,
  onAddGraphic,
  onBack,
  here,
}: {
  timeline: Timeline;
  draft: Draft;
  layout: Layout;
  rules: ProjectRules;
  graphics: EditorGraphic[];
  busy: boolean;
  onChange: (draft: Draft, gesture: string) => void;
  onAddGraphic: AddGraphic;
  onBack: (() => void) | undefined;
  here: ReactNode;
}) {
  const names = useNames();
  const file = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const card = draft.editing.end_card;
  const set = (patch: Parameters<typeof setEndCard>[3], gesture: string) => onChange(setEndCard(timeline, draft, rules, patch), gesture);
  const seconds = (field: "over_seconds" | "after_seconds" | "fade_in_seconds" | "fade_out_seconds") => (value: number | null) =>
    set({ [field]: value ?? 0 }, `end-card-${field}`);
  const last = layout.shots.at(-1);

  async function upload(chosen: File) {
    const problem = imageError(chosen) ?? (chosen.size > rules.max_graphic_bytes ? `${chosen.name} is too large` : null);
    if (problem) return setError(problem);
    setUploading(true);
    setError(null);
    const form = new FormData();
    form.set("image", chosen);
    const result = await onAddGraphic(graphicName(chosen.name, graphics.map((each) => each.name)), form);
    setUploading(false);
    if ("error" in result) return setError(result.error);
    set({ graphic: result.graphic.id }, "end-card-graphic");
  }

  const picker = (
    <>
      {graphics.length > 0 && (
        <label>
          Graphic
          <select
            value={card?.graphic ?? ""}
            onChange={(event) => event.target.value && set({ graphic: event.target.value }, "end-card-graphic")}
          >
            {!card && <option value="">Choose one…</option>}
            {card && !graphics.some((each) => each.id === card.graphic) && <option value={card.graphic}>(deleted)</option>}
            {graphics.map((each) => (
              <option key={each.id} value={each.id}>
                {each.name}
              </option>
            ))}
          </select>
        </label>
      )}
      <input
        ref={file}
        type="file"
        accept="image/png,image/jpeg,image/webp"
        hidden
        onChange={(event) => {
          const chosen = event.target.files?.[0];
          event.target.value = "";
          if (chosen) void upload(chosen);
        }}
      />
      <button
        type="button"
        className={controls.secondary}
        disabled={uploading || busy}
        title={busy ? EDITS_WAIT : undefined}
        onClick={() => file.current?.click()}
      >
        {uploading ? "Uploading…" : "Upload…"}
      </button>
    </>
  );

  if (!card) {
    return (
      <section className={`${styles.inspector} ${controls.fields}`} aria-label="End card">
        <PanelHeading title="End card" onBack={onBack} />
        <div className={styles.fields}>{picker}</div>
        {error && <p className={controls.error} role="alert">{error}</p>}
        <p className={controls.hint}>
          A logo or a card shown at the end of the {names.scene}, drawn over it as it is: choose one of the {names.project}&apos;s graphics,
          or upload an image. A PNG with a transparent background shows the picture, or the card&apos;s colour, through
          it.
        </p>
      </section>
    );
  }

  return (
    <section className={`${styles.inspector} ${controls.fields}`} aria-label="End card">
      <PanelHeading title="End card" onBack={onBack} />
      <div className={styles.fields}>
        {picker}
        <NumberField label="Over the picture" value={card.over_seconds} min={0} max={last?.seconds} onChange={seconds("over_seconds")} />
        <NumberField label="After the picture" value={card.after_seconds} min={0} max={rules.max_end_card_seconds} onChange={seconds("after_seconds")} />
        <NumberField label="Fade in" value={card.fade_in_seconds} min={0} max={rules.max_transition_seconds} onChange={seconds("fade_in_seconds")} />
        <NumberField label="Fade out" value={card.fade_out_seconds} min={0} max={rules.max_transition_seconds} onChange={seconds("fade_out_seconds")} />
        <NumberField
          label="Size"
          unit="%"
          step={5}
          min={rules.min_end_card_size * 100}
          max={100}
          value={Math.round(card.size * 100)}
          onChange={(value) => value !== null && set({ size: value / 100 }, "end-card-size")}
        />
        <fieldset className={styles.positions}>
          <legend>Position</legend>
          {rules.card_positions.map((position) => (
            <label key={position} title={POSITION_LABELS[position]}>
              <input
                type="radio"
                name="end-card-position"
                aria-label={POSITION_LABELS[position]}
                checked={card.position === position}
                onChange={() => set({ position }, "end-card-position")}
              />
            </label>
          ))}
        </fieldset>
        <label>
          Background
          <input
            type="color"
            value={card.background}
            onChange={(event) => isColor(event.target.value) && set({ background: event.target.value }, "end-card-background")}
          />
        </label>
        <button type="button" className={controls.secondary} onClick={() => set(null, "end-card-remove")}>
          Remove
        </button>
        {here}
      </div>
      {error && <p className={controls.error} role="alert">{error}</p>}
      <p className={controls.hint}>
        It comes in over the end of the last shot and is held after it over its background, which the shot fades out to;
        the music and ambience play on under it. Its fade out takes it to black. Off the middle, it keeps clear of the
        frame&apos;s edges.
      </p>
    </section>
  );
}

// What each button does, by what's selected: a shot is only cut or given back what was cut, and a line only moved; the
// rest keep their other edge, and move only from past it. A line or an effect the clip makes is marked where it's
// heard (HEARD).
const HERE: Record<Item["kind"], { start: string; end: string }> = {
  shot: {
    start: "Cuts off what the shot plays before the time the timeline stands at, or gives back as much as is before it",
    end: "Cuts off what the shot plays after the time the timeline stands at, or gives back as much as is after it",
  },
  line: { start: "Moves the line to start at the time the timeline stands at", end: "Moves the line to end there" },
  effect: {
    start: "Starts it at the time the timeline stands at, keeping its end; past its end, moves it to start there",
    end: "Ends it at the time the timeline stands at, keeping its start; before its start, moves it to end there",
  },
  bed: {
    start: "Starts it at the time the timeline stands at, keeping its end; past its end, moves it to start there",
    end: "Ends it at the time the timeline stands at, keeping its start; before its start, moves it to end there",
  },
  end_card: {
    start: "Brings the card in at the time the timeline stands at, before the picture's end",
    end: "Holds the card until the time the timeline stands at, after the picture's end",
  },
};
const HEARD = {
  start: "Marks it as heard from the time the timeline stands at, keeping the mark's end; past that, moves the mark to start there",
  end: "Marks it as heard until the time the timeline stands at, keeping the mark's start; before that, moves the mark to end there",
};

/**
 * "Start here" and "End here" for what's selected: each puts its start, or its end, at the time the timeline stands
 * at, and can't be pressed when nothing would change (a shot, when the time is past its other edge, or there's nothing
 * cut to give back).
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
  const titles = heardItem(timeline, item) ? HEARD : HERE[item.kind];
  return (
    <span className={styles.here} role="group" aria-label="At the playhead">
      <button
        type="button"
        className={controls.secondary}
        disabled={!changes("start")}
        title={`${titles.start} ([)`}
        onClick={() => onHere(item, "start")}
      >
        Start here
      </button>
      <button
        type="button"
        className={controls.secondary}
        disabled={!changes("end")}
        title={`${titles.end} (])`}
        onClick={() => onHere(item, "end")}
      >
        End here
      </button>
    </span>
  );
}
