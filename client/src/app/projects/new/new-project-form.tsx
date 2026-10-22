"use client";

import Link from "next/link";
import { startTransition, useActionState, useEffect, useMemo, useState, type FormEvent } from "react";

import type { Model, ProjectRules, Voice } from "@/lib/api";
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
  trackKindRule,
  validateProject,
  type EntryInput,
  type EntryKind,
  type EntryRef,
  type ExtraImageInput,
  type ModelChoices,
  type ModelRef,
  type ModelType,
  type SuggestionField,
  type SuggestionRequest,
  type TrackKind,
} from "@/lib/project-form";

import { createNewProject } from "./actions";
import { ModelChooser } from "./models";
import styles from "./new-project.module.css";
import { RulesProvider } from "./rules";
import { SuggestImage, SuggestText, type HeldSeed } from "./suggestions";
import {
  DocumentList,
  TrackList,
  trackInput,
  type Document,
  type Owners,
  type Track,
  type TrackMaking,
} from "./tracks-and-documents";
import { VoicePicker, type SpeechModel, type VoiceValue, type Voicing } from "./voices";
import { ZoomableImage } from "./zoomable-image";

// imageSeed: the main image's seed, which extra images start with.
type Entry = EntryInput & { key: number; imageSeed?: number | null };
// Whether the chosen text and image models take a seed, so their suggestions can be given one.
type Seedable = { text: boolean; image: boolean };
// Builds a suggestion request from the form as it is when the suggestion is asked for.
// imageLabel: for an extra image's suggestion, what it shows.
type RequestFor = (field: SuggestionField, entry?: EntryRef, imageLabel?: string) => SuggestionRequest;
type ExtraImage = ExtraImageInput & { key: number; seed?: number | null };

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
export default function NewProjectForm({ models, rules }: { models: Model[]; rules: ProjectRules }) {
  const [state, dispatch, pending] = useActionState(createNewProject, undefined);
  const [title, setTitle] = useState("");
  const [premise, setPremise] = useState("");
  const [style, setStyle] = useState("");
  const [chosenModels, setChosenModels] = useState(() => initialModels(models, rules.model_types));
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
  const owners: Owners = {
    character: characters.map(({ key, name }) => ({ key, name })),
    location: locations.map(({ key, name }) => ({ key, name })),
    prop: props.map(({ key, name }) => ({ key, name })),
  };
  const input = {
    title,
    premise,
    style,
    aspectRatio,
    characters,
    locations,
    props,
    tracks: tracks.map((track) => trackInput(track, owners)),
    documents,
    narratorVoice: narrator.voice,
    narratorVoiceSample: narrator.sample,
    narratorVoiceConsent: narrator.consent,
    models: chosenModels,
  };
  const requestFor: RequestFor = (field, entry, imageLabel) => suggestionRequest(input, field, { entry, imageLabel });
  // Each kind of track is made by the chosen model of its type.
  const audioModel = (kind: TrackKind) => chosenModel(models, chosenModels[trackKindRule(rules, kind).model_type]);
  const trackMaking: TrackMaking = {
    request: (field, track) => suggestionRequest(input, field, { track }),
    seedable: {
      text: seedable.text,
      audio: Object.fromEntries(
        rules.track_kinds.map(({ kind }) => [kind, !!audioModel(kind)?.supports_seed]),
      ) as Record<TrackKind, boolean>,
    },
    maxSeconds: Object.fromEntries(
      rules.track_kinds.map(({ kind }) => [kind, audioModel(kind)?.max_seconds ?? 0]),
    ) as Record<TrackKind, number>,
  };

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
    const problem = validateProject(input, rules, { voiceRequired: !!speech && !speech.defaultVoice });
    setInvalid(problem);
    if (problem) return;
    startTransition(() => dispatch(toFormData(input)));
  }

  const error = invalid ?? state?.error;
  return (
    <RulesProvider value={rules}>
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
        <TrackList tracks={tracks} onChange={setTracks} owners={owners} making={trackMaking} />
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
    </RulesProvider>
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
          <div className={styles.images}>
            <ImagePicker
              image={entry.image}
              onChange={(image) => update(entry.key, { image })}
              // A must-match prop's images have to be of the real thing.
              suggest={entry.mustMatch ? null : () => requestFor("image", { kind, index })}
              seedable={seedable.image}
              seed={{ seed: entry.imageSeed ?? null, onSeed: (imageSeed) => update(entry.key, { imageSeed }) }}
            />
            <ExtraImageList
              main={{ image: entry.image, seed: entry.imageSeed ?? null }}
              images={(entry.extraImages ?? []) as ExtraImage[]}
              onChange={(extraImages) => update(entry.key, { extraImages })}
              suggest={entry.mustMatch ? null : (label) => requestFor("image", { kind, index }, label)}
              seedable={seedable.image}
            />
          </div>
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

/**
 * Reference images besides the main one, such as a side view, each with a label saying what it shows. Another can be
 * added once the last image (main, when there are none) has a file, and starts with that image's seed.
 */
function ExtraImageList({
  main,
  images,
  onChange,
  suggest,
  seedable,
}: {
  main: { image: File | null; seed: number | null };
  images: ExtraImage[];
  onChange: (images: ExtraImage[]) => void;
  suggest: ((label: string) => SuggestionRequest) | null;
  seedable: boolean;
}) {
  const update = (key: number, change: Partial<ExtraImage>) =>
    onChange(images.map((image) => (image.key === key ? { ...image, ...change } : image)));
  const last = images.at(-1);
  const above = last ? { image: last.image, seed: last.seed ?? null } : main;
  return (
    <>
      {images.map((extra, index) => (
        <div key={extra.key} className={styles.extraImage} role="group" aria-label={`Image ${index + 2}`}>
          <label>
            Shows
            <input
              value={extra.label}
              onChange={(event) => update(extra.key, { label: event.target.value })}
              placeholder="Side view"
              required
            />
          </label>
          <ImagePicker
            image={extra.image}
            onChange={(image) => update(extra.key, { image })}
            suggest={suggest && (() => suggest(extra.label))}
            seedable={seedable}
            seed={{ seed: extra.seed ?? null, onSeed: (seed) => update(extra.key, { seed }) }}
            clearable={false}
          />
          <button
            type="button"
            className={styles.remove}
            onClick={() => onChange(images.filter((other) => other.key !== extra.key))}
          >
            Remove image {index + 2}
          </button>
        </div>
      ))}
      {above.image && (
        <>
          <button
            type="button"
            className={styles.imageButton}
            onClick={() => onChange([...images, { key: nextKey++, label: "", image: null, seed: above.seed }])}
          >
            Add image
          </button>
          {images.length === 0 && <p className={styles.hint}>More views or states, such as a side view.</p>}
        </>
      )}
    </>
  );
}

/** clearable: offers to remove the chosen file; an extra image is removed whole instead. seed: its suggestions'. */
function ImagePicker({
  image,
  onChange,
  suggest,
  seedable,
  seed,
  clearable = true,
}: {
  image: File | null;
  onChange: (image: File | null) => void;
  suggest: (() => SuggestionRequest) | null;
  seedable: boolean;
  seed: HeldSeed;
  clearable?: boolean;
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
        <ZoomableImage src={preview} alt={`Preview of ${image.name}`} />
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
      {suggest && <SuggestImage request={suggest} onUse={choose} seedable={seedable} seed={seed} />}
      {image && clearable && (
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
