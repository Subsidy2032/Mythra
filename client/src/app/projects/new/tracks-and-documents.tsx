"use client";

import { useEffect, useMemo, useState } from "react";

import {
  AUDIO_EXTENSIONS,
  DEFAULT_TRACK_SECONDS,
  DOCUMENT_EXTENSIONS,
  ENTRY_LABELS,
  MAX_DOCUMENT_CHARS,
  TRACK_KINDS,
  TRACK_LABELS,
  trackError,
  type DocumentInput,
  type EntryKind,
  type SuggestionField,
  type SuggestionRequest,
  type TrackInput,
  type TrackKind,
} from "@/lib/project-form";

import styles from "./new-project.module.css";
import { SuggestAudio, SuggestText } from "./suggestions";

// owner: the entry it belongs to by the form's key for it, which stays when other entries are removed.
export type Track = Omit<TrackInput, "owner"> & { key: number; owner: { kind: EntryKind; key: number } | null };
export type Document = DocumentInput & { key: number };
// The characters, locations and props a track can belong to, by kind, in the form's order.
export type Owners = Record<EntryKind, { key: number; name: string }[]>;
// What generating a track's audio (or suggesting its name or description) needs, by its kind.
export type TrackMaking = {
  request: (field: SuggestionField, track: number) => SuggestionRequest;
  // Whether the text model takes a seed, and the music or sound model of each kind.
  seedable: { text: boolean; audio: Record<TrackKind, boolean> };
  // The longest audio each kind's model makes, in seconds; 0 when it isn't known.
  maxSeconds: Record<TrackKind, number>;
};

let nextKey = 0;
const newTrack = (): Track => ({
  key: nextKey++,
  name: "",
  description: "",
  kind: "music",
  owner: null,
  seconds: DEFAULT_TRACK_SECONDS.music,
  file: null,
});
const newDocument = (): Document => ({ key: nextKey++, name: "", text: "" });

const PLACEHOLDERS: Record<TrackKind, { name: string; description: string }> = {
  music: { name: "Fizz jingle", description: "Upbeat whistled melody with ukulele, for the ending" },
  effect: { name: "The whisper", description: "A dry, rasping whisper that seems to come from right behind you" },
  ambience: { name: "Lighthouse surf", description: "Waves breaking on rocks, gulls, a distant foghorn" },
};
const OWNER_GROUPS: Record<EntryKind, string> = { character: "Characters", location: "Locations", prop: "Props" };

/** The track as the form sends it: its owner by place in its list, or none when that entry was removed. */
export function trackInput(track: Track, owners: Owners): TrackInput {
  const { name, description, kind, owner, seconds, file } = track;
  const index = owner ? owners[owner.kind].findIndex((entry) => entry.key === owner.key) : -1;
  return { name, description, kind, seconds, file, owner: owner && index >= 0 ? { kind: owner.kind, index } : null };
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
  const update = updater(tracks, onChange);
  const inputs = tracks.map((track) => trackInput(track, owners));
  return (
    <section className={styles.section} aria-label="Music and sounds">
      <header>
        <h2>Music and sounds</h2>
        <p className={styles.hint}>
          Music, sound effects and ambience that scenes reuse, such as a jingle, a recurring theme, a creature&apos;s
          whisper or a place&apos;s background sound. Upload them or generate them.
        </p>
      </header>
      {tracks.map((track, index) => {
        const owner = inputs[index].owner;
        const max = making.maxSeconds[track.kind];
        return (
          <fieldset key={track.key} className={styles.item}>
            <legend>Track {index + 1}</legend>
            <div className={styles.trackSettings}>
              <label>
                Kind
                <select
                  value={track.kind}
                  onChange={(event) => {
                    const kind = event.target.value as TrackKind;
                    // A length left as it started follows the new kind's.
                    const seconds =
                      track.seconds === DEFAULT_TRACK_SECONDS[track.kind] ? DEFAULT_TRACK_SECONDS[kind] : track.seconds;
                    update(track.key, { kind, seconds });
                  }}
                >
                  {TRACK_KINDS.map((kind) => (
                    <option key={kind} value={kind}>
                      {TRACK_LABELS[kind]}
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
            <div className={styles.field}>
              <label>
                Name
                <input
                  value={track.name}
                  onChange={(event) => update(track.key, { name: event.target.value })}
                  placeholder={PLACEHOLDERS[track.kind].name}
                  required
                />
              </label>
              <SuggestText
                label="name"
                request={() => making.request("name", index)}
                onUse={(name) => update(track.key, { name })}
                seedable={making.seedable.text}
              />
            </div>
            <div className={styles.field}>
              <label>
                Description <span className={styles.optional}>optional</span>
                <textarea
                  value={track.description}
                  onChange={(event) => update(track.key, { description: event.target.value })}
                  rows={2}
                  placeholder={PLACEHOLDERS[track.kind].description}
                />
              </label>
              <SuggestText
                label="description"
                request={() => making.request("description", index)}
                onUse={(description) => update(track.key, { description })}
                seedable={making.seedable.text}
              />
            </div>
            <AudioPicker file={track.file} onChange={(file) => update(track.key, { file })} />
            <SuggestAudio
              request={() => making.request("audio", index)}
              onUse={(file) => update(track.key, { file })}
              seedable={making.seedable.audio[track.kind]}
            />
            <button
              type="button"
              className={styles.remove}
              onClick={() => onChange(tracks.filter((other) => other.key !== track.key))}
            >
              Remove track
            </button>
          </fieldset>
        );
      })}
      <button type="button" className={styles.secondary} onClick={() => onChange([...tracks, newTrack()])}>
        Add track
      </button>
    </section>
  );
}

function AudioPicker({ file, onChange }: { file: File | null; onChange: (file: File) => void }) {
  const [error, setError] = useState<string | null>(null);
  const preview = useMemo(() => (file ? URL.createObjectURL(file) : null), [file]);
  // Released when the file changes or the picker goes away.
  useEffect(() => () => (preview ? URL.revokeObjectURL(preview) : undefined), [preview]);

  return (
    <div className={styles.fileRow}>
      <label className={styles.imageButton}>
        {file ? "Replace audio file" : "Audio file"}
        <input
          type="file"
          accept={AUDIO_EXTENSIONS.join(",")}
          onChange={(event) => {
            const chosen = event.target.files?.[0] ?? null;
            // Cleared so choosing the same file again still fires onChange.
            event.target.value = "";
            if (!chosen) return;
            const problem = trackError(chosen);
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
  const update = updater(documents, onChange);
  return (
    <section className={styles.section} aria-label="Documents">
      <header>
        <h2>Documents</h2>
        <p className={styles.hint}>
          A brief or brand guidelines that every script and suggestion follows. Plain text or Markdown.
        </p>
      </header>
      {documents.map((document, index) => (
        <fieldset key={document.key} className={styles.item}>
          <legend>Document {index + 1}</legend>
          <label>
            Name
            <input
              value={document.name}
              onChange={(event) => update(document.key, { name: event.target.value })}
              placeholder="Brand brief"
              required
            />
          </label>
          <label>
            Text
            <textarea
              value={document.text}
              onChange={(event) => update(document.key, { text: event.target.value })}
              rows={8}
              placeholder="Tone of voice, what to show and what to avoid, lines that must be said"
              required
            />
          </label>
          <p className={document.text.length > MAX_DOCUMENT_CHARS ? styles.error : styles.hint}>
            {document.text.length.toLocaleString("en")} / {MAX_DOCUMENT_CHARS.toLocaleString("en")} characters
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
      <button type="button" className={styles.secondary} onClick={() => onChange([...documents, newDocument()])}>
        Add document
      </button>
    </section>
  );
}
