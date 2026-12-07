"use client";

import Link from "next/link";
import { startTransition, useActionState, useEffect, useState, type FormEvent } from "react";

import { ActionBar } from "@/components/action-bar";
import controls from "@/components/controls.module.css";
import { Icon } from "@/components/icon";
import { RailLayout, type RailItem } from "@/components/rail";
import { Section } from "@/components/section";
import { useNames } from "@/components/names";
import { useNumbering, useSceneLabels } from "@/components/numbering";
import type { SaveState } from "@/lib/action-errors";
import type { ExtraImage, ReferenceLimit, Script, ShotReference, Track } from "@/lib/api";
import { scenePlace } from "@/lib/numbering";
import { capitalized } from "@/lib/workflow";
import {
  blankShot,
  blankSound,
  fromScriptInput,
  referenceNote,
  shotEntries,
  toScriptInput,
  validateScript,
  type CueInput,
  type ShotInput,
  type SoundInput,
} from "@/lib/script-form";

import { shotReferences } from "./actions";
import styles from "./script-form.module.css";

/** A character, location or prop a shot can show, with its extra images. */
export type BibleChoice = { id: string; name: string; images: ExtraImage[] };
export type Bible = {
  characters: BibleChoice[];
  locations: BibleChoice[];
  props: BibleChoice[];
  tracks: Pick<Track, "id" | "name" | "kind">[];
};

/** The list with the item of key changed. */
const changed = <T extends { key: number }>(items: T[], key: number, change: Partial<T>) =>
  items.map((item) => (item.key === key ? { ...item, ...change } : item));

/** The list with id in it or not. */
const toggled = (ids: string[], id: string, on: boolean) => (on ? [...ids, id] : ids.filter((each) => each !== id));

/** What a shot shows, as a key: shots that show the same send the same reference images. */
const entriesKey = (shot: ShotInput) => JSON.stringify(shotEntries(shot));

/** Each shot's reference images, by entriesKey, with how many each step's model takes. */
type KnownReferences = { limits: ReferenceLimit[]; byEntries: Record<string, ShotReference[]> };

/**
 * The scene's script as a form: its summary, its music and ambience, and a card per shot (what it shows, who and what
 * is in it, its line and its sound effects), which can be added, moved and removed. Only what's in the bible can be
 * chosen. Saving makes a new take of the script, and what changed shots made goes out of date. busy: a job runs, so
 * saving waits.
 */
export function ScriptForm({
  projectId,
  projectTitle,
  scene,
  script,
  bible,
  busy,
  action,
}: {
  projectId: string;
  projectTitle: string;
  scene: number;
  script: Script | null;
  bible: Bible;
  busy: boolean;
  action: (state: SaveState, script: Script) => Promise<SaveState>;
}) {
  const names = useNames();
  const place = scenePlace(useNumbering(), scene);
  const [state, dispatch, pending] = useActionState(action, undefined);
  const [input, setInput] = useState(() => toScriptInput(script));
  const [invalid, setInvalid] = useState<string | null>(null);
  const back = `/projects/${encodeURIComponent(projectId)}/scenes/${scene}`;

  // The API says which reference images what a shot shows sends; only shots showing something new are asked about,
  // so typing a line asks for nothing.
  const [references, setReferences] = useState<KnownReferences>({ limits: [], byEntries: {} });
  const unknown = JSON.stringify([...new Set(input.shots.map(entriesKey))].filter((key) => !(key in references.byEntries)));
  useEffect(() => {
    const keys: string[] = JSON.parse(unknown);
    if (!keys.length) return;
    void shotReferences(projectId, keys.map((key) => JSON.parse(key))).then((result) => {
      if (!result) return;
      const found = Object.fromEntries(keys.map((key, index) => [key, result.shots[index]]));
      setReferences((known) => ({ limits: result.limits, byEntries: { ...known.byEntries, ...found } }));
    });
  }, [projectId, unknown]);

  const setShots = (shots: ShotInput[]) => setInput({ ...input, shots });
  function move(index: number, by: number) {
    const shots = [...input.shots];
    [shots[index], shots[index + by]] = [shots[index + by], shots[index]];
    setShots(shots);
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    const problem = validateScript(input);
    setInvalid(problem);
    if (problem) return;
    startTransition(() => dispatch(fromScriptInput(input)));
  }

  const rail: RailItem[] = [
    { id: "summary", label: "Summary", icon: "story" },
    { id: "sound", label: "Music and ambience", icon: "track" },
    { id: "shots", label: "Shots", icon: "video", count: input.shots.length },
  ];
  const tracksOf = (kind: Track["kind"]) => bible.tracks.filter((track) => track.kind === kind);
  return (
    <RailLayout title={`${capitalized(names.scene)} ${place} script`} items={rail}>
      <form className={`${styles.form} ${controls.fields}`} onSubmit={submit} noValidate>
        <header>
          <Link href={back} className={styles.back}>
            ← {projectTitle}, {names.scene} {place}
          </Link>
          <p className={controls.eyebrow}>
            {capitalized(names.scene)} {String(place).padStart(2, "0")}
          </p>
          <h1>{script ? "Edit the script" : "Write the script"}</h1>
          <p className={controls.hint}>
            Saving makes a new take of the script; what the changed shots made goes out of date until it&apos;s made
            again.
          </p>
        </header>

        <Section id="summary" icon="story" title="Summary" hint={`What happens, in a few sentences. Later ${names.scenes} are written from it.`}>
          <label>
            Summary
            <textarea
              value={input.summary}
              onChange={(event) => setInput({ ...input, summary: event.target.value })}
              rows={3}
              placeholder="Mara climbs the lighthouse and finds the lamp already lit"
            />
          </label>
        </Section>

        <Section id="sound" icon="track" title="Music and ambience" hint="What plays under the whole scene.">
          <CueField
            label="Music"
            cue={input.music}
            tracks={tracksOf("music")}
            variations
            onChange={(music) => setInput({ ...input, music })}
          />
          <CueField
            label="Ambience"
            cue={input.ambience}
            tracks={tracksOf("ambience")}
            onChange={(ambience) => setInput({ ...input, ambience })}
          />
        </Section>

        <Section id="shots" icon="video" title="Shots" hint="In the order they play. Each gets a voice, a keyframe and a video.">
          {input.shots.map((shot, index) => (
            <ShotCard
              key={shot.key}
              shot={shot}
              index={index}
              count={input.shots.length}
              bible={bible}
              references={references.byEntries[entriesKey(shot)]}
              limits={references.limits}
              onChange={(change) => setShots(changed(input.shots, shot.key, change))}
              onMove={(by) => move(index, by)}
              onRemove={() => setShots(input.shots.filter((each) => each.key !== shot.key))}
            />
          ))}
          <button type="button" className={styles.add} onClick={() => setShots([...input.shots, blankShot()])}>
            <Icon name="plus" size={16} />
            Add shot
          </button>
        </Section>

        <ActionBar
          error={invalid ?? state?.error}
          summary={`${input.shots.length} shot${input.shots.length === 1 ? "" : "s"}${busy ? " · wait for the running job to save" : ""}`}
        >
          <Link href={back} className={controls.secondary}>
            Cancel
          </Link>
          <button type="submit" className={controls.primary} disabled={pending || busy}>
            <Icon name="document" size={16} />
            {pending ? "Saving…" : "Save script"}
          </button>
        </ActionBar>
      </form>
    </RailLayout>
  );
}

/**
 * The scene's music or ambience: none, new (described), a track as it is, or (variations) new music based on one, and
 * what the captions call it.
 */
function CueField({
  label,
  cue,
  tracks,
  variations = false,
  onChange,
}: {
  label: string;
  cue: CueInput;
  tracks: Bible["tracks"];
  variations?: boolean;
  onChange: (cue: CueInput) => void;
}) {
  const what = label.toLowerCase();
  return (
    <div className={styles.cue}>
      <label>
        {label}
        <select value={cue.mode} onChange={(event) => onChange({ ...cue, mode: event.target.value as CueInput["mode"] })}>
          <option value="none">None</option>
          <option value="new">New {what}</option>
          {tracks.length > 0 && <option value="track">One of the project&apos;s tracks, as it is</option>}
          {variations && tracks.length > 0 && <option value="variation">New, based on one of the project&apos;s tracks</option>}
        </select>
      </label>
      {(cue.mode === "track" || cue.mode === "variation") && (
        <label>
          Track
          <select value={cue.track} onChange={(event) => onChange({ ...cue, track: event.target.value })}>
            <option value="">Choose a track</option>
            {tracks.map((track) => (
              <option key={track.id} value={track.id}>
                {track.name}
              </option>
            ))}
          </select>
        </label>
      )}
      {(cue.mode === "new" || cue.mode === "variation") && (
        <label>
          What it sounds like
          <textarea
            value={cue.description}
            onChange={(event) => onChange({ ...cue, description: event.target.value })}
            rows={2}
            placeholder={label === "Music" ? "Low strings, slow and uneasy" : "Wind, surf on rocks, a distant foghorn"}
          />
        </label>
      )}
      {cue.mode !== "none" && (
        <label>
          In the captions <span className={controls.optional}>{label === "Music" ? "without it, “Music”" : "without it, not mentioned"}</span>
          <input
            value={cue.caption}
            onChange={(event) => onChange({ ...cue, caption: event.target.value })}
            placeholder={label === "Music" ? "Uneasy strings" : "Wind and surf"}
          />
        </label>
      )}
    </div>
  );
}

/**
 * One shot: what it shows, its camera and place, who and what is in it, its line, and its sound effects. references:
 * its reference images, once the API said, with what each step's model takes (limits).
 */
function ShotCard({
  shot,
  index,
  count,
  bible,
  references,
  limits,
  onChange,
  onMove,
  onRemove,
}: {
  shot: ShotInput;
  index: number;
  count: number;
  bible: Bible;
  references: ShotReference[] | undefined;
  limits: ReferenceLimit[];
  onChange: (change: Partial<ShotInput>) => void;
  onMove: (by: number) => void;
  onRemove: () => void;
}) {
  const name = `Shot ${index + 1}`;
  // What the shot was called in the saved script, which moving or removing shots changes.
  const was = useSceneLabels().shot;
  // The shot's entries with images besides their main one, whose images to show can be chosen.
  const shown = [
    ...bible.characters.filter((each) => shot.characters.includes(each.id)),
    ...bible.locations.filter((each) => each.id === shot.location),
    ...bible.props.filter((each) => shot.props.includes(each.id)),
  ].filter((entry) => entry.images.length);
  const entriesOf = { character: bible.characters, location: bible.locations, prop: bible.props };
  const nameOf = ({ kind, id, image }: ShotReference) => {
    const entry = entriesOf[kind].find((each) => each.id === id);
    const label = entry?.images.find((each) => each.id === image)?.label;
    return `${entry?.name ?? id}${label ? ` (${label})` : ""}`;
  };
  const note = references && referenceNote(references, limits, nameOf);
  const effectTracks = bible.tracks.filter((track) => track.kind === "effect");
  return (
    <fieldset className={styles.shot} aria-label={name}>
      <legend>
        {name}
        {/* A moved shot keeps its ID, and with it what was made for it. */}
        {!shot.id && <span className={styles.shotId}>new</span>}
        {shot.id && was(shot.id) !== name && <span className={styles.shotId}>was {was(shot.id)}</span>}
      </legend>
      <div className={styles.shotTools}>
        <button type="button" onClick={() => onMove(-1)} disabled={index === 0} aria-label={`Move ${name} up`}>
          ↑
        </button>
        <button type="button" onClick={() => onMove(1)} disabled={index === count - 1} aria-label={`Move ${name} down`}>
          ↓
        </button>
        <button type="button" className={styles.remove} onClick={onRemove} disabled={count === 1}>
          Remove shot
        </button>
      </div>

      <label className={styles.wide}>
        What happens
        <textarea
          value={shot.visual}
          onChange={(event) => onChange({ visual: event.target.value })}
          rows={2}
          placeholder="Mara looks up at the lamp, rain on the glass"
        />
      </label>
      <label className={styles.wide}>
        First frame <span className={controls.optional}>optional</span>
        <textarea
          value={shot.firstFrame}
          onChange={(event) => onChange({ firstFrame: event.target.value })}
          rows={2}
          placeholder="Mara at the window, eyes down, rain on the glass"
          aria-describedby={`first-frame-${shot.key}`}
        />
      </label>
      <p id={`first-frame-${shot.key}`} className={`${controls.hint} ${styles.lineHint}`}>
        The picture the shot opens on, before what happens: its keyframe shows this, and its video starts from it. Empty, the
        keyframe pictures what happens, and picks a moment of it.
      </p>
      <label>
        Camera <span className={controls.optional}>optional</span>
        <input value={shot.camera} onChange={(event) => onChange({ camera: event.target.value })} placeholder="Slow push-in, low angle" />
      </label>
      <label>
        Location
        <select value={shot.location} onChange={(event) => onChange({ location: event.target.value })}>
          <option value="">None</option>
          {bible.locations.map((location) => (
            <option key={location.id} value={location.id}>
              {location.name}
            </option>
          ))}
        </select>
      </label>
      <label>
        Length in seconds <span className={controls.optional}>optional</span>
        <input
          inputMode="decimal"
          value={shot.seconds}
          onChange={(event) => onChange({ seconds: event.target.value })}
          placeholder="Just long enough for its line"
        />
      </label>

      <Chips
        label="Characters in it"
        choices={bible.characters}
        chosen={shot.characters}
        onChange={(characters) => onChange({ characters })}
      />
      <Chips label="Props in it" choices={bible.props} chosen={shot.props} onChange={(props) => onChange({ props })} />
      {shown.map((entry) => (
        <Chips
          key={entry.id}
          label={`Images of ${entry.name}`}
          hint="None chosen shows the main one."
          choices={[{ id: "main", name: "Main" }, ...entry.images.map(({ id, label }) => ({ id, name: label }))]}
          chosen={shot.images[entry.id] ?? []}
          onChange={(ids) => onChange({ images: { ...shot.images, [entry.id]: ids } })}
        />
      ))}
      {note && (
        <div className={`${styles.wide} ${styles.references}`} aria-live="polite">
          <p className={controls.hint}>{note.summary}</p>
          {note.leftOut.map((text) => (
            <p key={text} className={styles.leftOut}>
              {text}
            </p>
          ))}
        </div>
      )}

      <div className={styles.lineRow}>
        <label>
          Line
          <select
            value={shot.lineKind === "dialogue" ? shot.speaker || "?" : ""}
            onChange={(event) => {
              const speaker = event.target.value;
              onChange(speaker ? { lineKind: "dialogue", speaker: speaker === "?" ? "" : speaker } : { lineKind: "narration", speaker: "" });
            }}
          >
            <option value="">Spoken by the narrator</option>
            {bible.characters.map((character) => (
              <option key={character.id} value={character.id}>
                Said by {character.name}
              </option>
            ))}
            {shot.lineKind === "dialogue" && !shot.speaker && <option value="?">Said by…</option>}
          </select>
        </label>
        <label>
          Words <span className={controls.optional}>{shot.lineKind === "dialogue" ? "lip-synced" : "optional"}</span>
          <textarea
            value={shot.line}
            onChange={(event) => onChange({ line: event.target.value })}
            rows={2}
            placeholder={shot.lineKind === "dialogue" ? "Who's there?" : "Nobody had lit the lamp in years."}
          />
        </label>
        {shot.line.trim() && (
          <label>
            Starts at (s)
            <input
              inputMode="decimal"
              value={shot.lineStart}
              onChange={(event) => onChange({ lineStart: event.target.value })}
              aria-describedby={`line-start-${shot.key}`}
            />
          </label>
        )}
        {shot.line.trim() && (
          <p id={`line-start-${shot.key}`} className={`${controls.hint} ${styles.lineHint}`}>
            {shot.lineKind === "dialogue"
              ? "For action before the line, so the speaker's mouth is free when it starts. Changing it remakes the lip sync, and the video if the shot then needs a longer clip."
              : "For action before the line. Changing it remakes the video if the shot then needs a longer clip."}
          </p>
        )}
      </div>

      <div className={styles.wide}>
        <p className={controls.fieldLabel}>Sound effects</p>
        {shot.sounds.map((sound, number) => (
          <SoundRow
            key={sound.key}
            sound={sound}
            name={`${name}, sound effect ${number + 1}`}
            tracks={effectTracks}
            onChange={(change) => onChange({ sounds: changed(shot.sounds, sound.key, change) })}
            onRemove={() => onChange({ sounds: shot.sounds.filter((each) => each.key !== sound.key) })}
          />
        ))}
        <button type="button" className={styles.addSmall} onClick={() => onChange({ sounds: [...shot.sounds, blankSound()] })}>
          <Icon name="plus" size={14} />
          Add sound effect
        </button>
      </div>
    </fieldset>
  );
}

/** A sound effect: what it is (or one of the project's effect tracks), when it starts in the shot, how long it lasts. */
function SoundRow({
  sound,
  name,
  tracks,
  onChange,
  onRemove,
}: {
  sound: SoundInput;
  name: string;
  tracks: Bible["tracks"];
  onChange: (change: Partial<SoundInput>) => void;
  onRemove: () => void;
}) {
  return (
    <fieldset className={styles.sound} aria-label={name}>
      {tracks.length > 0 && (
        <label>
          Sound
          <select value={sound.track} onChange={(event) => onChange({ track: event.target.value })}>
            <option value="">New, as described</option>
            {tracks.map((track) => (
              <option key={track.id} value={track.id}>
                The track “{track.name}”
              </option>
            ))}
          </select>
        </label>
      )}
      {!sound.track && (
        <label className={styles.soundWhat}>
          What it is
          <input value={sound.description} onChange={(event) => onChange({ description: event.target.value })} placeholder="A door slams" />
        </label>
      )}
      <label className={styles.seconds}>
        Starts at (s)
        <input inputMode="decimal" value={sound.start} onChange={(event) => onChange({ start: event.target.value })} />
      </label>
      {!sound.track && (
        <label className={styles.seconds}>
          Lasts (s)
          <input inputMode="decimal" value={sound.duration} onChange={(event) => onChange({ duration: event.target.value })} />
        </label>
      )}
      <button type="button" className={styles.remove} onClick={onRemove} aria-label={`Remove ${name}`}>
        Remove
      </button>
    </fieldset>
  );
}

/** Checkboxes as chips: which of choices are chosen. */
function Chips({
  label,
  hint,
  choices,
  chosen,
  onChange,
}: {
  label: string;
  hint?: string;
  choices: { id: string; name: string }[];
  chosen: string[];
  onChange: (ids: string[]) => void;
}) {
  if (!choices.length) return null;
  return (
    <fieldset className={styles.chips}>
      <legend className={controls.fieldLabel}>
        {label} {hint && <span className={controls.optional}>{hint}</span>}
      </legend>
      {choices.map((choice) => (
        <label key={choice.id} className={styles.chip}>
          <input
            type="checkbox"
            checked={chosen.includes(choice.id)}
            onChange={(event) => onChange(toggled(chosen, choice.id, event.target.checked))}
          />
          {choice.name}
        </label>
      ))}
    </fieldset>
  );
}
