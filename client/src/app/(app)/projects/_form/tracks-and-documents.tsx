"use client";

import { useEffect, useMemo, useState } from "react";

import { Icon } from "@/components/icon";
import { useNumbering } from "@/components/numbering";
import { Section } from "@/components/section";
import type { ProjectRules } from "@/lib/api";
import { newKey } from "@/lib/keys";
import {
  DOCUMENT_EXTENSIONS,
  ENTRY_LABELS,
  trackError,
  trackKindRule,
  type DocumentInput,
  type EntryKind,
  type SuggestionField,
  type SuggestionRequest,
  type TrackInput,
  type TrackKind,
} from "@/lib/project-form";

import styles from "./project-form.module.css";
import { RemoveButton, scriptsOf } from "./remove-button";
import { useRules } from "./rules";
import { SuggestAudio, SuggestText } from "./suggestions";

// owner: the entry it belongs to by the form's key for it, which stays when other entries are removed. audioUrl,
// savedKind and scenes: a saved track's audio, which a chosen file replaces, its kind, and the scenes whose scripts
// use it.
export type Track = Omit<TrackInput, "owner"> & {
  key: number;
  owner: { kind: EntryKind; key: number } | null;
  audioUrl?: string;
  savedKind?: TrackKind;
  scenes?: number[];
};
export type Document = DocumentInput & { key: number };
// One of the project's rules, by its key in the form.
export type Rule = { key: number; text: string };
// The characters, locations and props a track can belong to, by kind, in the form's order.
export type Owners = Record<EntryKind, { key: number; name: string }[]>;
// What generating a track's audio (or suggesting its name or description) needs, by its kind.
export type TrackMaking = {
  request: (field: SuggestionField, track: number) => SuggestionRequest;
  // Whether the text model takes a seed, and the music or sound model of each kind; and the seeds of those models,
  // which suggestions get without one of their own.
  seedable: { text: boolean; audio: Record<TrackKind, boolean> };
  fallbackSeeds: { text: number | null; audio: Record<TrackKind, number | null> };
  // The longest audio each kind's model makes, in seconds; 0 when it isn't known.
  maxSeconds: Record<TrackKind, number>;
};

// Of the first kind the API lists.
const newTrack = ({ track_kinds: [first] }: ProjectRules): Track => ({
  key: newKey(),
  name: "",
  description: "",
  kind: first.kind,
  owner: null,
  seconds: first.default_seconds,
  file: null,
});
const newDocument = (): Document => ({ key: newKey(), name: "", text: "" });
const newRule = (): Rule => ({ key: newKey(), text: "" });

const OWNER_GROUPS: Record<EntryKind, string> = { character: "Characters", location: "Locations", prop: "Props" };

/** The track as the form sends it: its owner by place in its list, or none when that entry was removed. */
export function trackInput(track: Track, owners: Owners): TrackInput {
  const { name, description, kind, owner, seconds, file, id } = track;
  const index = owner ? owners[owner.kind].findIndex((entry) => entry.key === owner.key) : -1;
  return {
    ...{ name, description, kind, seconds, file, ...(id && { id }) },
    owner: owner && index >= 0 ? { kind: owner.kind, index } : null,
  };
}

/** Updates one item of a list, found by its key. */
function updater<T extends { key: number }>(items: T[], onChange: (items: T[]) => void) {
  return (key: number, change: Partial<T>) =>
    onChange(items.map((item) => (item.key === key ? { ...item, ...change } : item)));
}

/**
 * The project's own audio that scenes reuse: music (a jingle, a recurring theme), sound effects (a signature sound)
 * and ambience (a place's background sound), uploaded or generated, of the whole project or of one of its entries.
 */
export function TrackList({
  tracks,
  onChange,
  owners,
  making,
}: {
  tracks: Track[];
  onChange: (tracks: Track[]) => void;
  owners: Owners;
  making: TrackMaking;
}) {
  const rules = useRules();
  const numbering = useNumbering();
  const update = updater(tracks, onChange);
  const inputs = tracks.map((track) => trackInput(track, owners));
  return (
    <Section
      id="tracks"
      icon="track"
      title="Music and sounds"
      hint={
        <>
          Music, sound effects and ambience that scenes reuse, such as a jingle, a recurring theme, a creature&apos;s
          whisper or a place&apos;s background sound. Upload them or generate them.
        </>
      }
    >
      {tracks.map((track, index) => {
        const owner = inputs[index].owner;
        const max = making.maxSeconds[track.kind];
        const kindRule = trackKindRule(rules, track.kind);
        return (
          <fieldset key={track.key} className={styles.item}>
            <legend>
              <Icon name="track" size={14} />
              Track {index + 1}
            </legend>
            <div className={styles.trackSettings}>
              <label>
                Kind
                <select
                  value={track.kind}
                  onChange={(event) => {
                    const kind = event.target.value;
                    // A length left as it started follows the new kind's.
                    const seconds =
                      track.seconds === kindRule.default_seconds
                        ? trackKindRule(rules, kind).default_seconds
                        : track.seconds;
                    update(track.key, { kind, seconds });
                  }}
                >
                  {rules.track_kinds.map(({ kind, label }) => (
                    <option key={kind} value={kind}>
                      {label}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Belongs to
                <select
                  value={owner ? `${owner.kind}.${track.owner!.key}` : ""}
                  onChange={(event) => {
                    const [kind, key] = event.target.value.split(".");
                    update(track.key, { owner: key ? { kind: kind as EntryKind, key: Number(key) } : null });
                  }}
                >
                  <option value="">The whole project</option>
                  {(Object.keys(OWNER_GROUPS) as EntryKind[])
                    .filter((kind) => owners[kind].length > 0)
                    .map((kind) => (
                      <optgroup key={kind} label={OWNER_GROUPS[kind]}>
                        {owners[kind].map((entry, number) => (
                          <option key={entry.key} value={`${kind}.${entry.key}`}>
                            {entry.name.trim() || `${ENTRY_LABELS[kind].one} ${number + 1}`}
                          </option>
                        ))}
                      </optgroup>
                    ))}
                </select>
              </label>
              {/* How long generated audio is made. */}
              <label>
                Length (seconds)
                <input
                  type="number"
                  min={1}
                  max={max || undefined}
                  step={1}
                  value={track.seconds || ""}
                  onChange={(event) => update(track.key, { seconds: Number(event.target.value) })}
                />
              </label>
            </div>
            {track.scenes?.length && track.kind !== track.savedKind ? (
              <p className={styles.hint}>
                {scriptsOf(track.scenes, numbering)} {track.scenes.length === 1 ? "uses" : "use"} it as{" "}
                {trackKindRule(rules, track.savedKind ?? track.kind).phrase}. Once you save,{" "}
                {track.scenes.length === 1 ? "that script" : "those scripts"} will be out of date.
              </p>
            ) : null}
            <div className={styles.field}>
              <label>
                Name
                <input
                  dir="auto"
                  value={track.name}
                  onChange={(event) => update(track.key, { name: event.target.value })}
                  placeholder={kindRule.example_name}
                  required
                />
              </label>
              <SuggestText
                label="name"
                request={() => making.request("name", index)}
                onUse={(name) => update(track.key, { name })}
                seedable={making.seedable.text}
                fallbackSeed={making.fallbackSeeds.text}
              />
            </div>
            <div className={styles.field}>
              <label>
                Description <span className={styles.optional}>optional</span>
                <textarea
                  dir="auto"
                  value={track.description}
                  onChange={(event) => update(track.key, { description: event.target.value })}
                  rows={2}
                  placeholder={kindRule.example_description}
                />
              </label>
              <SuggestText
                label="description"
                request={() => making.request("description", index)}
                onUse={(description) => update(track.key, { description })}
                seedable={making.seedable.text}
                fallbackSeed={making.fallbackSeeds.text}
              />
            </div>
            {track.audioUrl && !track.file && (
              <div className={styles.fileRow} role="group" aria-label="Saved audio">
                <p className={styles.fieldLabel}>Saved audio</p>
                <audio controls preload="none" src={track.audioUrl} aria-label={`The audio of ${track.name}`} />
              </div>
            )}
            <AudioPicker
              file={track.file}
              saved={!!track.audioUrl}
              onChange={(file) => update(track.key, { file })}
            />
            <SuggestAudio
              request={() => making.request("audio", index)}
              onUse={(file) => update(track.key, { file })}
              seedable={making.seedable.audio[track.kind]}
              fallbackSeed={making.fallbackSeeds.audio[track.kind] ?? null}
            />
            <RemoveButton
              label="Remove track"
              name={track.name.trim() || "this track"}
              scenes={track.scenes}
              onRemove={() => onChange(tracks.filter((other) => other.key !== track.key))}
            />
          </fieldset>
        );
      })}
      <button type="button" className={styles.add} onClick={() => onChange([...tracks, newTrack(rules)])}>
        <Icon name="plus" />
        Add track
      </button>
    </Section>
  );
}

/** saved: the track has saved audio, which a chosen file replaces. */
function AudioPicker({ file, saved, onChange }: { file: File | null; saved: boolean; onChange: (file: File) => void }) {
  const rules = useRules();
  const [error, setError] = useState<string | null>(null);
  const preview = useMemo(() => (file ? URL.createObjectURL(file) : null), [file]);
  // Released when the file changes or the picker goes away.
  useEffect(() => () => (preview ? URL.revokeObjectURL(preview) : undefined), [preview]);

  return (
    <div className={styles.fileRow}>
      <label className={styles.imageButton}>
        {file || saved ? "Replace audio file" : "Audio file"}
        <input
          type="file"
          accept={rules.audio_extensions.join(",")}
          onChange={(event) => {
            const chosen = event.target.files?.[0] ?? null;
            // Cleared so choosing the same file again still fires onChange.
            event.target.value = "";
            if (!chosen) return;
            const problem = trackError(chosen, rules);
            setError(problem);
            if (!problem) onChange(chosen);
          }}
        />
      </label>
      {file && preview && <audio controls src={preview} aria-label={`Preview of ${file.name}`} />}
      {error && (
        <p className={styles.error} role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

/** Text scripts and suggestions follow, such as a brief or brand guidelines: pasted, or loaded from a file. */
export function DocumentList({
  documents,
  onChange,
}: {
  documents: Document[];
  onChange: (documents: Document[]) => void;
}) {
  const maxChars = useRules().max_document_chars;
  const update = updater(documents, onChange);
  return (
    <Section
      id="documents"
      icon="document"
      title="Documents"
      hint="A brief or brand guidelines that every script and suggestion follows. Plain text or Markdown."
    >
      {documents.map((document, index) => (
        <fieldset key={document.key} className={styles.item}>
          <legend>
            <Icon name="document" size={14} />
            Document {index + 1}
          </legend>
          <label>
            Name
            <input
              dir="auto"
              value={document.name}
              onChange={(event) => update(document.key, { name: event.target.value })}
              placeholder="Brand brief"
              required
            />
          </label>
          <label>
            Text
            <textarea
              dir="auto"
              value={document.text}
              onChange={(event) => update(document.key, { text: event.target.value })}
              rows={8}
              placeholder="Tone of voice, what to show and what to avoid, lines that must be said"
              required
            />
          </label>
          <p className={document.text.length > maxChars ? styles.error : styles.hint}>
            {document.text.length.toLocaleString("en")} / {maxChars.toLocaleString("en")} characters
          </p>
          <label className={styles.imageButton}>
            Load from file
            <input
              type="file"
              accept={DOCUMENT_EXTENSIONS.join(",")}
              onChange={async (event) => {
                const file = event.target.files?.[0] ?? null;
                event.target.value = "";
                if (!file) return;
                const name = document.name || file.name.replace(/\.[^.]+$/, "");
                update(document.key, { name, text: await file.text() });
              }}
            />
          </label>
          <button
            type="button"
            className={styles.remove}
            onClick={() => onChange(documents.filter((other) => other.key !== document.key))}
          >
            Remove document
          </button>
        </fieldset>
      ))}
      <button type="button" className={styles.add} onClick={() => onChange([...documents, newDocument()])}>
        <Icon name="plus" />
        Add document
      </button>
    </Section>
  );
}

/**
 * What every script must keep to, in the user's words, such as where each person sits at a table. Unlike a document,
 * changing them leaves the scripts already written as they are: a scene's script offers to apply a rule it wasn't
 * written with.
 */
export function RuleList({ rules, onChange }: { rules: Rule[]; onChange: (rules: Rule[]) => void }) {
  const { max_rules: maxRules, max_rule_chars: maxChars } = useRules();
  const update = updater(rules, onChange);
  return (
    <Section
      id="rules"
      icon="rule"
      title="Rules"
      hint="What every shot of every script must keep to, such as where each person sits. Scripts already written stay as they are until you apply a rule to them from the scene's script."
    >
      {rules.map((rule, index) => (
        <fieldset key={rule.key} className={styles.item}>
          <legend>
            <Icon name="rule" size={14} />
            Rule {index + 1}
          </legend>
          <label>
            Rule
            <textarea
              aria-label={`Rule ${index + 1}`}
              dir="auto"
              value={rule.text}
              onChange={(event) => update(rule.key, { text: event.target.value })}
              rows={3}
              placeholder="At the boardroom table, Victor sits at the head; Thomas, Margaret and Daniel down his left, in that order"
              required
            />
          </label>
          {rule.text.length > maxChars && (
            <p className={styles.error}>
              {rule.text.length.toLocaleString("en")} / {maxChars.toLocaleString("en")} characters
            </p>
          )}
          <button
            type="button"
            className={styles.remove}
            onClick={() => onChange(rules.filter((other) => other.key !== rule.key))}
          >
            Remove rule
          </button>
        </fieldset>
      ))}
      <button
        type="button"
        className={styles.add}
        disabled={rules.length >= maxRules}
        onClick={() => onChange([...rules, newRule()])}
      >
        <Icon name="plus" />
        Add rule
      </button>
    </Section>
  );
}
