"use client";

import { useEffect, useMemo, useState } from "react";

import {
  AUDIO_EXTENSIONS,
  DOCUMENT_EXTENSIONS,
  MAX_DOCUMENT_CHARS,
  trackError,
  type DocumentInput,
  type TrackInput,
} from "@/lib/project-form";

import styles from "./new-project.module.css";

export type Track = TrackInput & { key: number };
export type Document = DocumentInput & { key: number };

let nextKey = 0;
const newTrack = (): Track => ({ key: nextKey++, name: "", description: "", file: null });
const newDocument = (): Document => ({ key: nextKey++, name: "", text: "" });

/** Updates one item of a list, found by its key. */
function updater<T extends { key: number }>(items: T[], onChange: (items: T[]) => void) {
  return (key: number, change: Partial<T>) =>
    onChange(items.map((item) => (item.key === key ? { ...item, ...change } : item)));
}

/** The project's own music tracks, such as a jingle, that a scene's script can choose as its music. */
export function TrackList({ tracks, onChange }: { tracks: Track[]; onChange: (tracks: Track[]) => void }) {
  const update = updater(tracks, onChange);
  return (
    <section className={styles.section} aria-label="Music">
      <header>
        <h2>Music</h2>
        <p className={styles.hint}>
          Your own tracks, such as a jingle. A scene can use one instead of generated music.
        </p>
      </header>
      {tracks.map((track, index) => (
        <fieldset key={track.key} className={styles.item}>
          <legend>Track {index + 1}</legend>
          <label>
            Name
            <input
              value={track.name}
              onChange={(event) => update(track.key, { name: event.target.value })}
              placeholder="Fizz jingle"
              required
            />
          </label>
          <label>
            Description <span className={styles.optional}>optional</span>
            <input
              value={track.description}
              onChange={(event) => update(track.key, { description: event.target.value })}
              placeholder="Upbeat whistled melody, 15 seconds, for the ending"
            />
          </label>
          <AudioPicker file={track.file} onChange={(file) => update(track.key, { file })} />
          <button
            type="button"
            className={styles.remove}
            onClick={() => onChange(tracks.filter((other) => other.key !== track.key))}
          >
            Remove track
          </button>
        </fieldset>
      ))}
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
