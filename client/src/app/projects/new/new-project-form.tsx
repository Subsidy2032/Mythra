"use client";

import Link from "next/link";
import { startTransition, useActionState, useEffect, useMemo, useState, type FormEvent } from "react";

import {
  ENTRY_LABELS,
  IMAGE_TYPES,
  imageError,
  suggestionRequest,
  toFormData,
  validateProject,
  type EntryInput,
  type EntryKind,
  type EntryRef,
  type SuggestionField,
  type SuggestionRequest,
} from "@/lib/project-form";

import { createNewProject } from "./actions";
import styles from "./new-project.module.css";
import { SuggestImage, SuggestText } from "./suggestions";
import { DocumentList, TrackList, type Document, type Track } from "./tracks-and-documents";
import { offersVoices, VoicePicker, type SpeechVoices, type VoiceValue } from "./voices";

type Entry = EntryInput & { key: number };
// Builds a suggestion request from the form as it is when the suggestion is asked for.
type RequestFor = (field: SuggestionField, entry?: EntryRef) => SuggestionRequest;

let nextKey = 0;
const newEntry = (kind: EntryKind): Entry => ({
  key: nextKey++,
  name: "",
  description: "",
  image: null,
  ...(kind === "prop" && { mustMatch: false }),
  ...(kind === "character" && { voice: "", voiceSample: null, voiceConsent: false }),
});

const PLACEHOLDERS: Record<EntryKind, { name: string; description: string }> = {
  character: { name: "Mara Voss", description: "A weary lighthouse keeper in her sixties, grey braid, oilskin coat" },
  location: { name: "The lighthouse", description: "A white tower on a black rock, battered by waves, lamp room glowing" },
  prop: { name: "Fizz can", description: "A red 330 ml soda can with a white wave logo" },
};

export default function NewProjectForm({ aspectRatios, speech }: { aspectRatios: string[]; speech: SpeechVoices }) {
  const [state, dispatch, pending] = useActionState(createNewProject, undefined);
  const [title, setTitle] = useState("");
  const [premise, setPremise] = useState("");
  const [style, setStyle] = useState("");
  const [aspectRatio, setAspectRatio] = useState(aspectRatios[0]);
  const [characters, setCharacters] = useState<Entry[]>([]);
  const [locations, setLocations] = useState<Entry[]>([]);
  const [props, setProps] = useState<Entry[]>([]);
  const [tracks, setTracks] = useState<Track[]>([]);
  const [documents, setDocuments] = useState<Document[]>([]);
  const [narrator, setNarrator] = useState<VoiceValue>({ voice: "", sample: null, consent: false });
  const [invalid, setInvalid] = useState<string | null>(null);
  const input = {
    title,
    premise,
    style,
    aspectRatio,
    characters,
    locations,
    props,
    tracks,
    documents,
    narratorVoice: narrator.voice,
    narratorVoiceSample: narrator.sample,
    narratorVoiceConsent: narrator.consent,
    voicePlatform: speech.platform,
  };
  const requestFor: RequestFor = (field, entry) => suggestionRequest(input, field, entry);

  // Sent by hand rather than through <form action>, which would clear the fields (and chosen files) on an error.
  function submit(event: FormEvent) {
    event.preventDefault();
    const problem = validateProject(input, speech.voices);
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
            The bible every scene is written and drawn from. Everything but the title and premise can be added
            later too.
          </p>
        </header>

        <section className={styles.section}>
          <div className={styles.field}>
            <label>
              Title
              <input value={title} onChange={(event) => setTitle(event.target.value)} required autoFocus />
            </label>
            <SuggestText label="title" request={() => requestFor("title")} onUse={setTitle} />
          </div>
          <div className={styles.field}>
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
            <SuggestText label="premise" request={() => requestFor("premise")} onUse={setPremise} />
          </div>
          <div className={styles.field}>
            <label>
              Style <span className={styles.optional}>optional</span>
              <textarea
                value={style}
                onChange={(event) => setStyle(event.target.value)}
                rows={2}
                placeholder="Muted film look, handheld camera, cold blue light"
              />
            </label>
            <SuggestText label="style" request={() => requestFor("style")} onUse={setStyle} />
          </div>
          <label className={styles.narrow}>
            Aspect ratio
            <select value={aspectRatio} onChange={(event) => setAspectRatio(event.target.value)}>
              {aspectRatios.map((ratio) => (
                <option key={ratio}>{ratio}</option>
              ))}
            </select>
          </label>
        </section>

        <EntryList
          kind="character"
          entries={characters}
          onChange={setCharacters}
          requestFor={requestFor}
          speech={speech}
        />
        {offersVoices(speech) && (
          <section className={styles.section} aria-label="Narrator">
            <header>
              <h2>Narrator</h2>
              <p className={styles.hint}>Speaks the narration lines.</p>
            </header>
            <VoicePicker
              speech={speech}
              value={narrator}
              onChange={setNarrator}
              request={() => requestFor("voice")}
            />
          </section>
        )}
        <EntryList kind="location" entries={locations} onChange={setLocations} requestFor={requestFor} />
        <EntryList kind="prop" entries={props} onChange={setProps} requestFor={requestFor} />
        <TrackList tracks={tracks} onChange={setTracks} />
        <DocumentList documents={documents} onChange={setDocuments} />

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
  requestFor,
  speech,
}: {
  kind: EntryKind;
  entries: Entry[];
  onChange: (entries: Entry[]) => void;
  requestFor: RequestFor;
  // Characters only: the voices they can speak in.
  speech?: SpeechVoices;
}) {
  const label = ENTRY_LABELS[kind];
  const update = (key: number, change: Partial<Entry>) =>
    onChange(entries.map((entry) => (entry.key === key ? { ...entry, ...change } : entry)));
  return (
    <section className={styles.section} aria-label={label.many}>
      {kind === "prop" ? (
        <header>
          <h2>{label.many}</h2>
          <p className={styles.hint}>Products, props and logos to show in the shots.</p>
        </header>
      ) : (
        <h2>{label.many}</h2>
      )}
      {entries.map((entry, index) => (
        <fieldset key={entry.key} className={styles.entry}>
          <legend>
            {label.one} {index + 1}
          </legend>
          <div className={styles.entryFields}>
            <div className={styles.field}>
              <label>
                Name
                <input
                  value={entry.name}
                  onChange={(event) => update(entry.key, { name: event.target.value })}
                  placeholder={PLACEHOLDERS[kind].name}
                  required
                />
              </label>
              <SuggestText
                label="name"
                request={() => requestFor("name", { kind, index })}
                onUse={(name) => update(entry.key, { name })}
              />
            </div>
            <div className={styles.field}>
              <label>
                Description <span className={styles.optional}>optional</span>
                <textarea
                  value={entry.description}
                  onChange={(event) => update(entry.key, { description: event.target.value })}
                  rows={3}
                  placeholder={PLACEHOLDERS[kind].description}
                />
              </label>
              <SuggestText
                label="description"
                request={() => requestFor("description", { kind, index })}
                onUse={(description) => update(entry.key, { description })}
              />
            </div>
            {kind === "prop" && (
              <div>
                <label className={styles.checkbox}>
                  <input
                    type="checkbox"
                    checked={!!entry.mustMatch}
                    onChange={(event) => update(entry.key, { mustMatch: event.target.checked })}
                  />
                  Must match exactly
                </label>
                <p className={styles.hint}>
                  A real product, logo or packaging. Its image has to be a photo of it; one isn&apos;t drawn.
                </p>
              </div>
            )}
            {kind === "character" && speech && offersVoices(speech) && (
              <VoicePicker
                speech={speech}
                value={{ voice: entry.voice ?? "", sample: entry.voiceSample ?? null, consent: !!entry.voiceConsent }}
                onChange={({ voice, sample, consent }) =>
                  update(entry.key, { voice, voiceSample: sample, voiceConsent: consent })
                }
                request={() => requestFor("voice", { kind, index })}
              />
            )}
          </div>
          <ImagePicker
            image={entry.image}
            onChange={(image) => update(entry.key, { image })}
            // A must-match prop's image has to be of the real thing.
            suggest={entry.mustMatch ? null : () => requestFor("image", { kind, index })}
          />
          <button
            type="button"
            className={styles.remove}
            onClick={() => onChange(entries.filter((other) => other.key !== entry.key))}
          >
            Remove {label.one.toLowerCase()}
          </button>
        </fieldset>
      ))}
      <button type="button" className={styles.secondary} onClick={() => onChange([...entries, newEntry(kind)])}>
        Add {label.one.toLowerCase()}
      </button>
    </section>
  );
}

function ImagePicker({
  image,
  onChange,
  suggest,
}: {
  image: File | null;
  onChange: (image: File | null) => void;
  suggest: (() => SuggestionRequest) | null;
}) {
  const [error, setError] = useState<string | null>(null);
  const preview = useMemo(() => (image ? URL.createObjectURL(image) : null), [image]);
  // Released when the image changes or the picker goes away.
  useEffect(() => () => (preview ? URL.revokeObjectURL(preview) : undefined), [preview]);

  function choose(file: File) {
    const problem = imageError(file);
    setError(problem);
    if (!problem) onChange(file);
  }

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
            if (file) choose(file);
          }}
        />
      </label>
      {suggest && <SuggestImage request={suggest} onUse={choose} />}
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
