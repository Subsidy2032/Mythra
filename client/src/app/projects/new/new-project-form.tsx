"use client";

import Link from "next/link";
import { startTransition, useActionState, useEffect, useMemo, useState, type FormEvent } from "react";

import {
  ENTRY_LABELS,
  IMAGE_TYPES,
  imageError,
  toFormData,
  validateProject,
  type EntryInput,
  type EntryKind,
} from "@/lib/project-form";

import { createNewProject } from "./actions";
import styles from "./new-project.module.css";

type Entry = EntryInput & { key: number };

let nextKey = 0;
const newEntry = (): Entry => ({ key: nextKey++, name: "", description: "", image: null });

const PLACEHOLDERS: Record<EntryKind, { name: string; description: string }> = {
  character: { name: "Mara Voss", description: "A weary lighthouse keeper in her sixties, grey braid, oilskin coat" },
  location: { name: "The lighthouse", description: "A white tower on a black rock, battered by waves, lamp room glowing" },
};

export default function NewProjectForm({ aspectRatios }: { aspectRatios: string[] }) {
  const [state, dispatch, pending] = useActionState(createNewProject, undefined);
  const [title, setTitle] = useState("");
  const [premise, setPremise] = useState("");
  const [style, setStyle] = useState("");
  const [aspectRatio, setAspectRatio] = useState(aspectRatios[0]);
  const [characters, setCharacters] = useState<Entry[]>([]);
  const [locations, setLocations] = useState<Entry[]>([]);
  const [invalid, setInvalid] = useState<string | null>(null);

  // Sent by hand rather than through <form action>, which would clear the fields (and chosen files) on an error.
  function submit(event: FormEvent) {
    event.preventDefault();
    const input = { title, premise, style, aspectRatio, characters, locations };
    const problem = validateProject(input);
    setInvalid(problem);
    if (problem) return;
    startTransition(() => dispatch(toFormData(input)));
  }

  const error = invalid ?? state?.error;
  return (
    <main className={styles.page}>
      <form className={styles.form} onSubmit={submit} noValidate>
        <header>
          <h1>New project</h1>
          <p className={styles.hint}>
            The bible every scene is written and drawn from. Characters and locations can be added later too.
          </p>
        </header>

        <section className={styles.section}>
          <label>
            Title
            <input value={title} onChange={(event) => setTitle(event.target.value)} required autoFocus />
          </label>
          <label>
            Premise
            <textarea
              value={premise}
              onChange={(event) => setPremise(event.target.value)}
              rows={4}
              placeholder="What the story is about, in a few sentences"
              required
            />
          </label>
          <label>
            Style <span className={styles.optional}>optional</span>
            <textarea
              value={style}
              onChange={(event) => setStyle(event.target.value)}
              rows={2}
              placeholder="Muted film look, handheld camera, cold blue light"
            />
          </label>
          <label className={styles.narrow}>
            Aspect ratio
            <select value={aspectRatio} onChange={(event) => setAspectRatio(event.target.value)}>
              {aspectRatios.map((ratio) => (
                <option key={ratio}>{ratio}</option>
              ))}
            </select>
          </label>
        </section>

        <EntryList kind="character" entries={characters} onChange={setCharacters} />
        <EntryList kind="location" entries={locations} onChange={setLocations} />

        <footer className={styles.footer}>
          {error && (
            <p className={styles.error} role="alert">
              {error}
            </p>
          )}
          <div className={styles.actions}>
            <Link href="/" className={styles.secondary}>
              Cancel
            </Link>
            <button type="submit" disabled={pending}>
              {pending ? "Creating…" : "Create project"}
            </button>
          </div>
        </footer>
      </form>
    </main>
  );
}

function EntryList({
  kind,
  entries,
  onChange,
}: {
  kind: EntryKind;
  entries: Entry[];
  onChange: (entries: Entry[]) => void;
}) {
  const label = ENTRY_LABELS[kind];
  const update = (key: number, change: Partial<Entry>) =>
    onChange(entries.map((entry) => (entry.key === key ? { ...entry, ...change } : entry)));
  return (
    <section className={styles.section} aria-label={label.many}>
      <h2>{label.many}</h2>
      {entries.map((entry, index) => (
        <fieldset key={entry.key} className={styles.entry}>
          <legend>
            {label.one} {index + 1}
          </legend>
          <div className={styles.entryFields}>
            <label>
              Name
              <input
                value={entry.name}
                onChange={(event) => update(entry.key, { name: event.target.value })}
                placeholder={PLACEHOLDERS[kind].name}
                required
              />
            </label>
            <label>
              Description <span className={styles.optional}>optional</span>
              <textarea
                value={entry.description}
                onChange={(event) => update(entry.key, { description: event.target.value })}
                rows={3}
                placeholder={PLACEHOLDERS[kind].description}
              />
            </label>
          </div>
          <ImagePicker image={entry.image} onChange={(image) => update(entry.key, { image })} />
          <button
            type="button"
            className={styles.remove}
            onClick={() => onChange(entries.filter((other) => other.key !== entry.key))}
          >
            Remove {label.one.toLowerCase()}
          </button>
        </fieldset>
      ))}
      <button type="button" className={styles.secondary} onClick={() => onChange([...entries, newEntry()])}>
        Add {label.one.toLowerCase()}
      </button>
    </section>
  );
}

function ImagePicker({ image, onChange }: { image: File | null; onChange: (image: File | null) => void }) {
  const [error, setError] = useState<string | null>(null);
  const preview = useMemo(() => (image ? URL.createObjectURL(image) : null), [image]);
  // Released when the image changes or the picker goes away.
  useEffect(() => () => (preview ? URL.revokeObjectURL(preview) : undefined), [preview]);

  return (
    <div className={styles.image}>
      {image && preview ? (
        // eslint-disable-next-line @next/next/no-img-element -- a local blob preview; next/image can't optimize it
        <img src={preview} alt={`Preview of ${image.name}`} />
      ) : (
        <div className={styles.imagePlaceholder}>No image</div>
      )}
      <label className={styles.imageButton}>
        {image ? "Replace image" : "Reference image"}
        <input
          type="file"
          accept={IMAGE_TYPES.join(",")}
          onChange={(event) => {
            const file = event.target.files?.[0] ?? null;
            // Cleared so choosing the same file again still fires onChange.
            event.target.value = "";
            if (!file) return;
            const problem = imageError(file);
            setError(problem);
            if (!problem) onChange(file);
          }}
        />
      </label>
      {image && (
        <button
          type="button"
          className={styles.remove}
          onClick={() => {
            setError(null);
            onChange(null);
          }}
        >
          Remove image
        </button>
      )}
      {error && (
        <p className={styles.error} role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
