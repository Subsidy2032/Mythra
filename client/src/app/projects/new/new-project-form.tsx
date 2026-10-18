"use client";

import Link from "next/link";
import { startTransition, useActionState, useEffect, useMemo, useState, type FormEvent } from "react";

import type { Model, Voice } from "@/lib/api";
import {
  chosenModel,
  commonAspectRatios,
  ENTRY_LABELS,
  IMAGE_TYPES,
  imageError,
  initialModels,
  modelKey,
  suggestionRequest,
  toFormData,
  validateProject,
  type EntryInput,
  type EntryKind,
  type EntryRef,
  type ModelChoices,
  type ModelRef,
  type ModelType,
  type SuggestionField,
  type SuggestionRequest,
} from "@/lib/project-form";

import { createNewProject } from "./actions";
import { ModelChooser } from "./models";
import styles from "./new-project.module.css";
import { SuggestImage, SuggestText } from "./suggestions";
import { DocumentList, TrackList, type Document, type Track } from "./tracks-and-documents";
import { VoicePicker, type SpeechModel, type VoiceValue, type Voicing } from "./voices";

type Entry = EntryInput & { key: number };
// Whether the chosen text and image models take a seed, so their suggestions can be given one.
type Seedable = { text: boolean; image: boolean };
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

/** The aspect ratios the chosen image and video models can both make. */
function ratiosFor(models: Model[], choices: ModelChoices): string[] {
  const ratiosOf = (type: ModelType) => chosenModel(models, choices[type])?.aspect_ratios ?? [];
  return commonAspectRatios(ratiosOf("image"), ratiosOf("video"));
}

/** The chosen speech model, if one can run; its voices are listed by the fields that ask for them. */
function speechFor(models: Model[], choice: ModelRef | undefined): SpeechModel | null {
  const model = chosenModel(models, choice);
  if (!model) return null;
  return {
    platform: model.platform,
    modelId: model.id,
    defaultVoice: model.default_voice,
    canClone: model.supports_voice_cloning,
  };
}

/**
 * A speaker's voice as far as another speech model can keep it: voice IDs belong to a platform, and a recording needs
 * a model that clones.
 */
function keptVoice(value: VoiceValue, from: SpeechModel | null, to: SpeechModel | null): VoiceValue {
  const canClone = !!to?.canClone;
  return {
    voice: from && to && from.platform === to.platform ? value.voice : "",
    sample: canClone ? value.sample : null,
    consent: canClone && value.consent,
  };
}

/** models: those that can run, of every type. */
export default function NewProjectForm({ models }: { models: Model[] }) {
  const [state, dispatch, pending] = useActionState(createNewProject, undefined);
  const [title, setTitle] = useState("");
  const [premise, setPremise] = useState("");
  const [style, setStyle] = useState("");
  const [chosenModels, setChosenModels] = useState(() => initialModels(models));
  const aspectRatios = ratiosFor(models, chosenModels);
  const speech = speechFor(models, chosenModels.speech);
  const [aspectRatio, setAspectRatio] = useState(aspectRatios[0]);
  const [characters, setCharacters] = useState<Entry[]>([]);
  const [locations, setLocations] = useState<Entry[]>([]);
  const [props, setProps] = useState<Entry[]>([]);
  const [tracks, setTracks] = useState<Track[]>([]);
  const [documents, setDocuments] = useState<Document[]>([]);
  const [narrator, setNarrator] = useState<VoiceValue>({ voice: "", sample: null, consent: false });
  // Each speech model's voices, by modelKey, once a field asked for them: then every voice field shows them.
  const [voiceLists, setVoiceLists] = useState<Record<string, Voice[]>>({});
  const seedable: Seedable = {
    text: !!chosenModel(models, chosenModels.text)?.supports_seed,
    image: !!chosenModel(models, chosenModels.image)?.supports_seed,
  };
  const voicing: Voicing | null = speech && {
    speech,
    seedable: seedable.text,
    listed: voiceLists[modelKey(speech)] ?? null,
    onListed: (voices) => setVoiceLists((lists) => ({ ...lists, [modelKey(speech)]: voices })),
  };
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
    models: chosenModels,
  };
  const requestFor: RequestFor = (field, entry) => suggestionRequest(input, field, entry);

  // Another model can make other aspect ratios and offer other voices, so choices it can't keep are reset.
  function chooseModel(type: ModelType, model: ModelRef) {
    const next = { ...chosenModels, [type]: model };
    setChosenModels(next);
    const ratios = ratiosFor(models, next);
    if (!ratios.includes(aspectRatio)) setAspectRatio(ratios[0]);
    if (type !== "speech") return;
    const nextSpeech = speechFor(models, model);
    setNarrator(keptVoice(narrator, speech, nextSpeech));
    setCharacters(
      characters.map((character) => {
        const { voice = "", voiceSample = null, voiceConsent = false } = character;
        const kept = keptVoice({ voice, sample: voiceSample, consent: voiceConsent }, speech, nextSpeech);
        return { ...character, voice: kept.voice, voiceSample: kept.sample, voiceConsent: kept.consent };
      }),
    );
  }

  // Sent by hand rather than through <form action>, which would clear the fields (and chosen files) on an error.
  function submit(event: FormEvent) {
    event.preventDefault();
    const problem = validateProject(input, { voiceRequired: !!speech && !speech.defaultVoice });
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
            <SuggestText
              label="title"
              request={() => requestFor("title")}
              onUse={setTitle}
              seedable={seedable.text}
            />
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
            <SuggestText
              label="premise"
              request={() => requestFor("premise")}
              onUse={setPremise}
              seedable={seedable.text}
            />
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
            <SuggestText
              label="style"
              request={() => requestFor("style")}
              onUse={setStyle}
              seedable={seedable.text}
            />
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

        <ModelChooser models={models} chosen={chosenModels} onChoose={chooseModel} />

        <EntryList
          kind="character"
          entries={characters}
          onChange={setCharacters}
          requestFor={requestFor}
          seedable={seedable}
          voicing={voicing}
        />
        {voicing && (
          <section className={styles.section} aria-label="Narrator">
            <header>
              <h2>Narrator</h2>
              <p className={styles.hint}>Speaks the narration lines.</p>
            </header>
            <VoicePicker
              {...voicing}
              value={narrator}
              onChange={setNarrator}
              request={() => requestFor("voice")}
            />
          </section>
        )}
        <EntryList
          kind="location"
          entries={locations}
          onChange={setLocations}
          requestFor={requestFor}
          seedable={seedable}
        />
        <EntryList kind="prop" entries={props} onChange={setProps} requestFor={requestFor} seedable={seedable} />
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
  seedable,
  voicing,
}: {
  kind: EntryKind;
  entries: Entry[];
  onChange: (entries: Entry[]) => void;
  requestFor: RequestFor;
  seedable: Seedable;
  // Characters only: the voices they can speak in.
  voicing?: Voicing | null;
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
                seedable={seedable.text}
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
                seedable={seedable.text}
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
            {kind === "character" && voicing && (
              <VoicePicker
                {...voicing}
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
            seedable={seedable.image}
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
  seedable,
}: {
  image: File | null;
  onChange: (image: File | null) => void;
  suggest: (() => SuggestionRequest) | null;
  seedable: boolean;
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
      {suggest && <SuggestImage request={suggest} onUse={choose} seedable={seedable} />}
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
