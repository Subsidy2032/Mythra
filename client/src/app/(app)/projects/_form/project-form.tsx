"use client";

import {
  startTransition,
  useCallback,
  useEffect,
  useMemo,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";

import { ActionBar } from "@/components/action-bar";
import controls from "@/components/controls.module.css";
import { Icon } from "@/components/icon";
import { LeaveLink } from "@/components/leave-link";
import { useLeaveWarning } from "@/components/leave-warning";
import { RailLayout, type RailItem } from "@/components/rail";
import { Section } from "@/components/section";
import type { ProjectSaveState } from "@/lib/action-errors";
import type { Model, ProjectRules, ResolvedWorkflow, Voice, Workflow } from "@/lib/api";
import { newKey } from "@/lib/keys";
import type { Refusal } from "@/lib/live-jobs";
import {
  addedSince,
  andList,
  chosenModel,
  commonAspectRatios,
  ENTRY_LABELS,
  formChanged,
  IMAGE_TYPES,
  imageError,
  initialModels,
  modelKey,
  modelsByType,
  modelsInUse,
  pictureSoundProblem,
  removedItems,
  savedImages,
  savedItems,
  speakingType,
  stepModels,
  suggestionRequest,
  toFormData,
  trackKindRule,
  validateProject,
  withAdded,
  withSavedImages,
  type EntryInput,
  type EntryKind,
  type EntryRef,
  type ExtraImageInput,
  type ImageShown,
  type ModelChoices,
  type ModelRef,
  type ModelType,
  type OwnModels,
  type Seeds,
  type SuggestionField,
  type SuggestionRequest,
  type TrackKind,
} from "@/lib/project-form";
import type { SavedEntry, SavedProject, UsedBy } from "@/lib/saved-project";
import { EDITS_WAIT } from "@/lib/scene-board";

import { RefusedSession } from "../[id]/refused-session";
import { sessionHeard } from "../[id]/use-live-jobs";
import { useFormSave } from "../use-form-save";
import { resolveWorkflow } from "./actions";
import { ModelChooser } from "./models";
import styles from "./project-form.module.css";
import { RemoveButton } from "./remove-button";
import { RulesProvider } from "./rules";
import { ShownSuggestionsProvider, SuggestImage, SuggestText, type HeldSeed } from "./suggestions";
import {
  DocumentList,
  RuleList,
  TrackList,
  trackInput,
  type Document,
  type Rule,
  type Owners,
  type Track,
  type TrackMaking,
} from "./tracks-and-documents";
import { VoicePicker, type SpeechModel, type VoiceValue, type Voicing } from "./voices";
import { WorkflowChooser } from "./workflow";
import { ZoomableImage } from "./zoomable-image";

// Saved: savedVoices, a character's voice by speech platform; recording, the URL of the recording a character's voice
// was cloned from; usedBy, the scenes whose scripts use it. Not its image, which a job can make meanwhile (savedImages).
type Entry = EntryInput & {
  key: number;
  savedVoices?: Record<string, string>;
  recording?: string | null;
  usedBy?: UsedBy;
};
// Whether the chosen text and image models take a seed, so their suggestions can be given one, and the seeds of those
// models, which suggestions get without one of their own.
type Seedable = { text: boolean; image: boolean };
type FallbackSeeds = { text: number | null; image: number | null };
// Builds a suggestion request from the form as it is when the suggestion is asked for.
// image: for an extra image's suggestion, what it shows.
type RequestFor = (field: SuggestionField, entry?: EntryRef, image?: ImageShown) => SuggestionRequest;
// seed: its suggestions' own, kept by the form only; without one, they get the entry's.
type ExtraImage = ExtraImageInput & { key: number; seed?: number | null; usedBy?: UsedBy };

const newEntry = (kind: EntryKind): Entry => ({
  key: newKey(),
  name: "",
  description: "",
  image: null,
  ...(kind === "prop" && { mustMatch: false }),
  ...(kind === "character" && { voice: "", voiceSample: null, voiceConsent: false }),
});

const ENTRY_HINTS: Record<EntryKind, string> = {
  character: "The cast: who appears, how they look and how they sound.",
  location: "Where the scenes take place.",
  prop: "Products, props and logos to show in the shots.",
};

const PLACEHOLDERS: Record<EntryKind, { name: string; description: string }> = {
  character: { name: "Mara Voss", description: "A weary lighthouse keeper in her sixties, grey braid, oilskin coat" },
  location: { name: "The lighthouse", description: "A white tower on a black rock, battered by waves, lamp room glowing" },
  prop: { name: "Fizz can", description: "A red 330 ml soda can with a white wave logo" },
};

/** "3 characters", "1 location": a count with the word for one or many. */
const counted = (count: number, one: string) => `${count} ${one}${count === 1 ? "" : "s"}`;

/** The video and image models in use: those chosen in the form, or else those a saved project's steps use. */
const picturing = (own: OwnModels | undefined, chosen: ModelChoices) =>
  ["video", "image"].flatMap((type) => modelsInUse(own, chosen, type));

/**
 * The aspect ratios that every image and video model in use can make, in the video model's order. One that isn't offered
 * any more is left out, since its ratios aren't known, unless it's still its type's default (listUnofferedModels).
 */
function ratiosFor(models: Model[], own: OwnModels | undefined, chosen: ModelChoices): string[] {
  const offered = picturing(own, chosen).flatMap((model) => chosenModel(models, model) ?? []);
  return commonAspectRatios(offered.map((model) => model.aspect_ratios));
}

/**
 * The chosen model that speaks the lines (a speech model, or a video model that takes voices), if one can run and has
 * voices to choose from; its voices are listed by the fields that ask for them.
 */
function speechFor(models: Model[], choice: ModelRef | undefined): SpeechModel | null {
  const model = chosenModel(models, choice);
  if (!model?.has_voices) return null;
  return {
    platform: model.platform,
    modelId: model.id,
    defaultVoice: model.default_voice,
    canClone: model.supports_voice_cloning,
  };
}

/**
 * A speaker's voice as far as another speech model can keep it: voice IDs belong to a platform, so the voice is kept
 * on the same platform, or else is the one saved for the new platform, if any. A recording needs a model that clones.
 */
function keptVoice(
  value: VoiceValue,
  from: SpeechModel | null,
  to: SpeechModel | null,
  saved: Record<string, string> = {},
): VoiceValue {
  const canClone = !!to?.canClone;
  const samePlatform = from && to && from.platform === to.platform;
  return {
    voice: samePlatform ? value.voice : ((to && saved[to.platform]) ?? ""),
    sample: canClone ? value.sample : null,
    consent: canClone && value.consent,
  };
}

/**
 * The form's lists as a saved project has them, each item with a key; tracks find their owners by those keys. The keys
 * count down from -1, apart from newKey's, and the same on the server and in the browser: a track's owner is rendered
 * by its key.
 */
function startingLists(saved: SavedProject | undefined, speech: SpeechModel | null) {
  let last = 0;
  const startingKey = () => --last;
  const entry = (kind: EntryKind) => (from: SavedEntry): Entry => ({
    key: startingKey(),
    id: from.id,
    name: from.name,
    description: from.description,
    seed: from.seed,
    image: null,
    extraImages: from.extraImages.map(({ id, label, description, usedBy }) => ({
      ...{ key: startingKey(), id, label, description, image: null, usedBy },
    })) as ExtraImage[],
    usedBy: from.usedBy,
    ...(kind === "prop" && { mustMatch: from.mustMatch }),
    ...(kind === "character" && {
      voice: (speech && from.voices[speech.platform]) ?? "",
      ...{ voiceSample: null, voiceConsent: false, savedVoices: from.voices, recording: from.recording },
    }),
  });
  const characters = (saved?.characters ?? []).map(entry("character"));
  const locations = (saved?.locations ?? []).map(entry("location"));
  const props = (saved?.props ?? []).map(entry("prop"));
  const lists = { character: characters, location: locations, prop: props };
  const tracks = (saved?.tracks ?? []).map(
    ({ id, name, description, kind, owner, seconds, audio, usedBy }): Track => {
      const ownerEntry = owner && lists[owner.kind].find((entry) => entry.id === owner.id);
      return {
        ...{ key: startingKey(), id, name, description, kind, seconds, file: null, audioUrl: audio, savedKind: kind },
        usedBy,
        owner: ownerEntry ? { kind: owner.kind, key: ownerEntry.key } : null,
      };
    },
  );
  const documents = (saved?.documents ?? []).map((document): Document => ({ key: startingKey(), ...document }));
  const rules = (saved?.rules ?? []).map((text): Rule => ({ key: startingKey(), text }));
  return { characters, locations, props, tracks, documents, rules };
}

/**
 * The project form: a new project's, or with saved, one being edited. action: the Server Action that saves it.
 * models: those to choose from, of every type. unoffered: those no client lists, which can't be chosen: a new project's
 * form says so where a type's default is one, and a saved project that uses such a default goes on using it. seeds: a
 * new project's, to start with (a saved one has its own).
 * workflows: every workflow; workflow: the one it starts with, as it runs with the options it starts with. notice: what
 * to know before saving, over the buttons: a saved project's jobs, while any runs. waits: a script is being written, so
 * the API would refuse a save.
 */
export default function ProjectForm({
  models,
  unoffered = [],
  rules,
  action,
  saved,
  seeds: newSeeds = {},
  workflows,
  workflow: startingWorkflow,
  notice,
  waits = false,
}: {
  models: Model[];
  unoffered?: Model[];
  rules: ProjectRules;
  action: (state: ProjectSaveState, data: FormData) => Promise<ProjectSaveState>;
  saved?: SavedProject;
  seeds?: Seeds;
  workflows: Workflow[];
  workflow: ResolvedWorkflow;
  notice?: ReactNode;
  waits?: boolean;
}) {
  const [state, dispatch, pending] = useFormSave(saved?.id ?? null, action, {
    // Sending it again could add what's there already.
    unheard: saved
      ? "Mythra didn't answer, so this may or may not be saved. Look at the project in another tab before you save again."
      : "Mythra didn't answer, so the project may have been created. Look for it among your projects in another tab before you create it again.",
  });
  const refusal = useRefusal(saved?.id ?? null, state);
  const [title, setTitle] = useState(saved?.title ?? "");
  const [premise, setPremise] = useState(saved?.premise ?? "");
  const [style, setStyle] = useState(saved?.style ?? "");
  const [seeds, setSeeds] = useState<Seeds>(saved?.seeds ?? newSeeds);
  // The workflow as it runs with the options chosen, which says what makes the lines and which models are used.
  const [workflow, setWorkflow] = useState(startingWorkflow);
  const [workflowProblem, setWorkflowProblem] = useState<string | null>(null);
  // The models chosen in the form. A saved project's types start without one: their steps keep the models they have.
  const [picked, setPicked] = useState<ModelChoices>(() => (saved ? {} : initialModels(models, rules.model_types)));
  const own = saved && stepModels(saved.modelChoices, rules, workflow, models);
  // What the models in use can do is told from these: one that can't be chosen any more can still be in use.
  const known = [...models, ...unoffered];
  // The model in use of each type, which suggestions, voices and tracks go by.
  const ownModels = modelsByType(own ?? {});
  const chosenModels: ModelChoices = { ...ownModels, ...picked };
  const speaking = speakingType(workflow, rules);
  const speech = speaking ? speechFor(known, chosenModels[speaking]) : null;
  // The types whose model a save from this form was sent for, whether it went through or not.
  const [sentTypes, setSentTypes] = useState<ModelType[]>([]);
  // The ratio saved or picked. The form goes by another while the models in use can't make it, except that a saved
  // project's own models keep the saved ratio even if they can't.
  const [wantedRatio, setWantedRatio] = useState(() => saved?.aspectRatio ?? ratiosFor(known, own, picked)[0]);
  const offeredRatios = ratiosFor(known, own, picked);
  const picturingKeys = (choices: ModelChoices) => picturing(own, choices).map((used) => used && modelKey(used)).join();
  const asSaved = wantedRatio === saved?.aspectRatio && picturingKeys(picked) === picturingKeys({});
  const keepsRatio = asSaved || offeredRatios.includes(wantedRatio);
  const aspectRatio = keepsRatio ? wantedRatio : (offeredRatios[0] ?? wantedRatio);
  const aspectRatios = offeredRatios.includes(aspectRatio) ? offeredRatios : [aspectRatio, ...offeredRatios];
  const [loudness, setLoudness] = useState(() => saved?.loudness ?? rules.loudness_standards[0]?.name ?? "");
  const [starting] = useState(() => startingLists(saved, speech));
  // What the project had as the form opened; saved follows the project as it is now, as its jobs move on.
  const [openedWith] = useState(() => (saved ? [...savedItems(saved).keys()] : []));
  // The reference images the project has now, which its jobs can make while the form is open: not part of what's filled
  // in, so one that's made meanwhile is no change of the form's.
  const images = saved ? savedImages(saved) : new Map<string, string>();
  const [characters, setCharacters] = useState<Entry[]>(starting.characters);
  const [locations, setLocations] = useState<Entry[]>(starting.locations);
  const [props, setProps] = useState<Entry[]>(starting.props);
  const [tracks, setTracks] = useState<Track[]>(starting.tracks);
  const [documents, setDocuments] = useState<Document[]>(starting.documents);
  const [projectRules, setProjectRules] = useState<Rule[]>(starting.rules);
  const [narrator, setNarrator] = useState<VoiceValue>({
    voice: (speech && saved?.narratorVoices[speech.platform]) ?? "",
    sample: null,
    consent: false,
  });
  // Each speech model's voices, by modelKey, once a field asked for them: then every voice field shows them.
  const [voiceLists, setVoiceLists] = useState<Record<string, Voice[]>>({});
  const seedable: Seedable = {
    text: !!chosenModel(known, chosenModels.text)?.supports_seed,
    image: !!chosenModel(known, chosenModels.image)?.supports_seed,
  };
  const fallbackSeeds: FallbackSeeds = { text: seeds.text ?? null, image: seeds.image ?? null };
  const voicing: Voicing | null = speech && {
    speech,
    seedable: seedable.text,
    fallbackSeed: fallbackSeeds.text,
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
    loudness,
    characters,
    locations,
    props,
    tracks: tracks.map((track) => trackInput(track, owners)),
    documents,
    rules: projectRules.map(({ text }) => text),
    openedWith,
    narratorVoice: narrator.voice,
    narratorVoiceSample: narrator.sample,
    narratorVoiceConsent: narrator.consent,
    models: chosenModels,
    chosenTypes: Object.keys(picked),
    seeds,
    workflow: workflow.id,
    workflowChoices: workflow.choices,
  };
  // The form as it started (empty, or the project as saved), to tell what's changed since.
  const [started] = useState(input);
  // Suggestions being made, or shown but neither used nor dismissed: paid for, and kept only on the page.
  const [shownSuggestions, setShownSuggestions] = useState(0);
  const showSuggestion = useCallback(() => {
    setShownSuggestions((count) => count + 1);
    return () => setShownSuggestions((count) => count - 1);
  }, []);
  const unsaved = formChanged(started, input) || shownSuggestions > 0;
  useLeaveWarning(unsaved, {
    saving: pending,
    notSaved: saved ? undefined : "The project isn't created yet",
    stillSaving: saved ? undefined : "The project is still being created",
    alsoLost: shownSuggestions > 0 ? ", and suggestions not used yet would cost again to make" : "",
  });
  const requestFor: RequestFor = (field, entry, image) => suggestionRequest(input, field, { entry, image });
  // Each kind of track is made by the chosen model of its type.
  const audioModel = (kind: TrackKind) => chosenModel(known, chosenModels[trackKindRule(rules, kind).model_type]);
  const trackMaking: TrackMaking = {
    request: (field, track) => suggestionRequest(input, field, { track }),
    seedable: {
      text: seedable.text,
      audio: Object.fromEntries(
        rules.track_kinds.map(({ kind }) => [kind, !!audioModel(kind)?.supports_seed]),
      ) as Record<TrackKind, boolean>,
    },
    fallbackSeeds: {
      text: fallbackSeeds.text,
      audio: Object.fromEntries(
        rules.track_kinds.map(({ kind, model_type }) => [kind, seeds[model_type] ?? null]),
      ) as Record<TrackKind, number | null>,
    },
    maxSeconds: Object.fromEntries(
      rules.track_kinds.map(({ kind }) => [kind, audioModel(kind)?.max_seconds ?? 0]),
    ) as Record<TrackKind, number>,
  };

  // Another model can offer other voices, so those it can't keep are reset. Null takes the choice back, and so does the
  // one model that all the type's steps use: a saved project's steps keep the models they have. Once a save was sent
  // for the type, some of those may have changed, so that model is a choice like any other.
  function chooseModel(type: ModelType, model: ModelRef | null) {
    const next = { ...picked };
    const used = own?.[type] ?? [];
    const only = used.length === 1 ? used[0].model : null;
    const takenBack = !sentTypes.includes(type) && model && only && modelKey(model) === modelKey(only);
    if (model && !takenBack) next[type] = model;
    else delete next[type];
    setPicked(next);
    if (type === speaking) keepVoices(speechFor(known, model ?? ownModels[type]));
  }

  /** Speakers' voices as far as the model that now speaks the lines can keep them (see keptVoice). */
  function keepVoices(nextSpeech: SpeechModel | null) {
    setNarrator(keptVoice(narrator, speech, nextSpeech, saved?.narratorVoices));
    setCharacters(
      characters.map((character) => {
        const { voice = "", voiceSample = null, voiceConsent = false, savedVoices } = character;
        const value = { voice, sample: voiceSample, consent: voiceConsent };
        const kept = keptVoice(value, speech, nextSpeech, savedVoices);
        return { ...character, voice: kept.voice, voiceSample: kept.sample, voiceConsent: kept.consent };
      }),
    );
  }

  // Another workflow, or other options, can have another model speak the lines, which offers other voices.
  async function chooseWorkflow(id: string, choices: Record<string, string>) {
    const result = await resolveWorkflow(id, choices);
    if ("error" in result) {
      setWorkflowProblem(result.error);
      return;
    }
    setWorkflowProblem(null);
    setWorkflow(result.workflow);
    const nextSpeaking = speakingType(result.workflow, rules);
    if (nextSpeaking !== speaking) keepVoices(nextSpeaking ? speechFor(known, chosenModels[nextSpeaking]) : null);
  }

  // A type without a seed gets a new one each time.
  function chooseSeed(type: ModelType, seed: number | null) {
    setSeeds((current) => {
      const next = { ...current };
      if (seed === null) delete next[type];
      else next[type] = seed;
      return next;
    });
  }

  // Sent by hand rather than through <form action>, which would clear the fields (and chosen files) on an error.
  function submit(event: FormEvent) {
    event.preventDefault();
    const sent = withSavedImages(input, images);
    const problem =
      workflowProblem ??
      pictureSoundProblem(workflow, chosenModel(known, chosenModels.video)) ??
      validateProject(sent, rules, { voiceRequired: !!speech && !speech.defaultVoice && speaking === "speech" });
    setInvalid(problem);
    if (problem) return;
    setSentTypes((types) => [...new Set([...types, ...input.chosenTypes])]);
    startTransition(() => dispatch(toFormData(sent)));
  }

  const error = invalid ?? state?.error;
  // What was added since the form was opened, other than by its own saves, and is kept by the next; not told during one,
  // which may be adding it. A rule isn't named: it can be a paragraph.
  const mine = state?.added ?? [];
  const now = saved && { ...saved, rules: [] };
  const since =
    now && !pending
      ? addedSince(now, [...openedWith, ...mine], removedItems(withAdded(input, now, mine), openedWith, mine))
      : [];
  // Back to the project's page, or home when there's no project yet.
  const cancelHref = saved ? `/projects/${encodeURIComponent(saved.id)}` : "/";
  const rail: RailItem[] = [
    { id: "story", label: "Story", icon: "story" },
    { id: "workflow", label: "Workflow", icon: "workflow" },
    { id: "models", label: "Models", icon: "models" },
    { id: "characters", label: "Characters", icon: "character", count: characters.length },
    ...(voicing ? [{ id: "narrator", label: "Narrator", icon: "narrator" as const }] : []),
    { id: "locations", label: "Locations", icon: "location", count: locations.length },
    { id: "props", label: "Props", icon: "prop", count: props.length },
    { id: "tracks", label: "Music and sounds", icon: "track", count: tracks.length },
    { id: "documents", label: "Documents", icon: "document", count: documents.length },
    { id: "rules", label: "Rules", icon: "rule", count: projectRules.length },
  ];
  return (
    <RulesProvider value={rules}>
      <ShownSuggestionsProvider value={showSuggestion}>
        <RailLayout title="Production bible" items={rail}>
          <form
            className={`${styles.form} ${controls.fields}`}
            onSubmit={submit}
            noValidate
            // A refresh or Back mustn't put back what the state doesn't have (Fields start afresh in docs/client.md).
            autoComplete="off"
          >
            <header className={styles.hero}>
              <div>
                {saved ? (
                  <>
                    <p className={styles.eyebrow}>Edit production</p>
                    <h1 dir="auto">{saved.title}</h1>
                    <p className={styles.hint}>
                      The bible every scene is written and drawn from. Once saved, scenes made from what changed are
                      out of date.
                    </p>
                  </>
                ) : (
                  <>
                    <p className={styles.eyebrow}>New production</p>
                    <h1>New project</h1>
                    <p className={styles.hint}>
                      The bible every scene is written and drawn from. Everything but the title and premise can be
                      added later too.
                    </p>
                  </>
                )}
              </div>
              <Slate
                title={title}
                aspectRatio={aspectRatio}
                counts={{
                  Cast: characters.length,
                  Locations: locations.length,
                  Props: props.length,
                  Tracks: tracks.length,
                  Docs: documents.length,
                }}
              />
            </header>

            <Section id="story" icon="story" title="Story" hint="What the movie is about and how it looks.">
              <div className={styles.field}>
                <label>
                  Title
                  <input
                    className={styles.titleInput}
                    dir="auto"
                    value={title}
                    onChange={(event) => setTitle(event.target.value)}
                    placeholder="Night Signal"
                    required
                    autoFocus={!saved}
                  />
                </label>
                <SuggestText
                  label="title"
                  request={() => requestFor("title")}
                  onUse={setTitle}
                  seedable={seedable.text}
                  fallbackSeed={fallbackSeeds.text}
                />
              </div>
              <div className={styles.field}>
                <label>
                  Premise
                  <textarea
                    dir="auto"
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
                  fallbackSeed={fallbackSeeds.text}
                />
              </div>
              <div className={styles.field}>
                <label>
                  Style <span className={styles.optional}>optional</span>
                  <textarea
                    dir="auto"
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
                  fallbackSeed={fallbackSeeds.text}
                />
              </div>
              <div className={styles.ratioRow}>
                <label className={styles.narrow}>
                  Aspect ratio
                  <select
                    value={aspectRatio}
                    onChange={(event) => setWantedRatio(event.target.value)}
                  >
                    {aspectRatios.map((ratio) => (
                      <option key={ratio}>{ratio}</option>
                    ))}
                  </select>
                </label>
                <Frame ratio={aspectRatio} />
              </div>
              <label className={styles.narrow}>
                Where it will play
                <select value={loudness} onChange={(event) => setLoudness(event.target.value)}>
                  {rules.loudness_standards.map((standard) => (
                    <option key={standard.name} value={standard.name}>
                      {standard.label} ({formatLufs(standard.lufs)} LUFS)
                    </option>
                  ))}
                </select>
                <span className={controls.hint}>
                  Scenes are mixed to the loudness it expects, so they play as loud as what&apos;s around them.
                </span>
              </label>
            </Section>

            <WorkflowChooser
              workflows={workflows}
              workflow={workflow.id}
              choices={workflow.choices}
              onChoose={(id, choices) => void chooseWorkflow(id, choices)}
              saved={!!saved}
            />
            <ModelChooser
              models={models}
              unoffered={unoffered}
              types={workflow.model_types}
              own={own}
              chosen={picked}
              onChoose={chooseModel}
              seeds={seeds}
              onSeed={chooseSeed}
            />

            <EntryList
              kind="character"
              entries={characters}
              images={images}
              onChange={setCharacters}
              requestFor={requestFor}
              seedable={seedable}
              fallbackSeeds={fallbackSeeds}
              voicing={voicing}
            />
            {voicing && (
              <Section id="narrator" icon="narrator" title="Narrator" hint="Speaks the narration lines.">
                {/* In a card like the other sections' characters, tracks and documents. */}
                <div className={styles.speaker}>
                  <VoicePicker
                    {...voicing}
                    value={narrator}
                    onChange={setNarrator}
                    request={() => requestFor("voice")}
                    recording={saved?.narratorRecording ?? null}
                  />
                </div>
              </Section>
            )}
            <EntryList
              kind="location"
              entries={locations}
              images={images}
              onChange={setLocations}
              requestFor={requestFor}
              seedable={seedable}
              fallbackSeeds={fallbackSeeds}
            />
            <EntryList
              kind="prop"
              entries={props}
              images={images}
              onChange={setProps}
              requestFor={requestFor}
              seedable={seedable}
              fallbackSeeds={fallbackSeeds}
            />
            <TrackList tracks={tracks} onChange={setTracks} owners={owners} making={trackMaking} />
            <DocumentList documents={documents} onChange={setDocuments} />
            <RuleList rules={projectRules} onChange={setProjectRules} />

            <ActionBar
              notice={
                <>
                  {refusal && !pending && <RefusedSession refusal={refusal} className={styles.refused} />}
                  {notice}
                  {since.length > 0 && (
                    <p role="status">
                      Added since this was opened, and kept when you save: <bdi>{andList(since)}</bdi>.
                    </p>
                  )}
                </>
              }
              error={error}
              summary={
                <>
                  <bdi>{title.trim() || "Untitled"}</bdi> · {aspectRatio} · {counted(characters.length, "character")},{" "}
                  {counted(locations.length, "location")}, {counted(props.length, "prop")}
                </>
              }
            >
              <LeaveLink href={cancelHref} className={controls.secondary}>
                Cancel
              </LeaveLink>
              <button
                type="submit"
                className={controls.primary}
                disabled={pending || waits}
                title={waits ? EDITS_WAIT : undefined}
              >
                <Icon name="story" size={16} />
                {saved ? (pending ? "Saving…" : "Save changes") : pending ? "Creating…" : "Create project"}
              </button>
            </ActionBar>
          </form>
        </RailLayout>
      </ShownSuggestionsProvider>
    </RulesProvider>
  );
}

/**
 * Where the person has to go before the API takes their session again, as the last save found (state), or as it was heard
 * since when they came back to this page, such as from logging in again in another tab. Null once it's taken.
 */
function useRefusal(projectId: string | null, state: ProjectSaveState): Refusal | null {
  const [since, setSince] = useState<{ state: ProjectSaveState; refusal: Refusal | null } | null>(null);
  const refusal = (since?.state === state ? since?.refusal : state?.refusal) ?? null;
  useEffect(() => {
    if (!refusal) return;
    const look = () => {
      if (document.visibilityState !== "visible") return;
      void sessionHeard(projectId ?? "new").then((heard) => heard && setSince({ state, refusal: heard.refusal }));
    };
    window.addEventListener("focus", look);
    document.addEventListener("visibilitychange", look);
    return () => {
      window.removeEventListener("focus", look);
      document.removeEventListener("visibilitychange", look);
    };
  }, [projectId, refusal, state]);
  return refusal;
}

/** A loudness in LUFS, with a true minus sign: "−14". */
function formatLufs(lufs: number): string {
  return String(lufs).replace("-", "\u2212");
}

/** A frame of the aspect ratio, such as "16:9", to see its shape. */
function Frame({ ratio }: { ratio: string }) {
  const [width, height] = ratio.split(":").map(Number);
  return (
    <div className={styles.frame} aria-hidden>
      <span style={{ aspectRatio: width && height ? `${width} / ${height}` : undefined }}>{ratio}</span>
    </div>
  );
}

/** The project at a glance, chalked on a clapperboard; it repeats the form, so it's hidden from screen readers. */
function Slate({ title, aspectRatio, counts }: { title: string; aspectRatio: string; counts: Record<string, number> }) {
  return (
    <div className={styles.slate} aria-hidden>
      <div className={styles.slateBar} />
      <dl className={styles.slateGrid}>
        <div className={styles.slateTitle}>
          <dt>Production</dt>
          <dd dir="auto">{title.trim() || "Untitled"}</dd>
        </div>
        <div>
          <dt>Ratio</dt>
          <dd>{aspectRatio}</dd>
        </div>
        {Object.entries(counts).map(([label, count]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{count}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

function EntryList({
  kind,
  entries,
  images,
  onChange,
  requestFor,
  seedable,
  fallbackSeeds,
  voicing,
}: {
  kind: EntryKind;
  entries: Entry[];
  // The project's reference images as they are now (savedImages).
  images: ReadonlyMap<string, string>;
  onChange: (entries: Entry[]) => void;
  requestFor: RequestFor;
  seedable: Seedable;
  fallbackSeeds: FallbackSeeds;
  // Characters only: the voices they can speak in.
  voicing?: Voicing | null;
}) {
  const label = ENTRY_LABELS[kind];
  const update = (key: number, change: Partial<Entry>) =>
    onChange(entries.map((entry) => (entry.key === key ? { ...entry, ...change } : entry)));
  // The URL of the image a saved entry has now, or its extra image; null for one without, or not saved yet.
  const savedImage = (entry: Entry) => (entry.id && images.get(`${kind}/${entry.id}`)) || null;
  const savedExtra = (entry: Entry, extra: ExtraImage) =>
    (entry.id && extra.id && images.get(`${kind}/${entry.id}/${extra.id}`)) || null;
  return (
    <Section id={`${kind}s`} icon={kind} title={label.many} hint={ENTRY_HINTS[kind]}>
      {entries.map((entry, index) => (
        <fieldset key={entry.key} className={styles.entry} data-kind={kind}>
          <legend>
            <Icon name={kind} size={14} />
            {label.one} {index + 1}
          </legend>
          <div className={styles.entryFields}>
            <div className={styles.field}>
              <label>
                Name
                <input
                  dir="auto"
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
                fallbackSeed={fallbackSeeds.text}
              />
            </div>
            <div className={styles.field}>
              <label>
                Description <span className={styles.optional}>optional</span>
                <textarea
                  dir="auto"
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
                fallbackSeed={fallbackSeeds.text}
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
                recording={entry.recording ?? null}
              />
            )}
          </div>
          <div className={styles.images}>
            <ImagePicker
              image={entry.image}
              saved={savedImage(entry)}
              onChange={(image) => update(entry.key, { image })}
              // A must-match prop's images have to be of the real thing.
              suggest={entry.mustMatch ? null : () => requestFor("image", { kind, index })}
              seedable={seedable.image}
              // The entry's seed, saved with it: its extra images' suggestions get it too, and so do its images
              // made later, in the project.
              seed={{ seed: entry.seed ?? null, onSeed: (seed) => update(entry.key, { seed }) }}
              fallbackSeed={fallbackSeeds.image}
              seedHint={`Saved with this ${label.one.toLowerCase()}: all its images are made with it, here and later.`}
            />
            <ExtraImageList
              hasMain={!!(entry.image || savedImage(entry))}
              images={(entry.extraImages ?? []) as ExtraImage[]}
              savedImage={(extra) => savedExtra(entry, extra)}
              onChange={(extraImages) => update(entry.key, { extraImages })}
              suggest={entry.mustMatch ? null : (image) => requestFor("image", { kind, index }, image)}
              seedable={seedable.image}
              fallbackSeed={entry.seed ?? fallbackSeeds.image}
            />
          </div>
          {/* A saved one is deleted with its images when the form is saved. */}
          <RemoveButton
            label={`Remove ${label.one.toLowerCase()}`}
            name={entry.name.trim() || `this ${label.one.toLowerCase()}`}
            usedBy={entry.usedBy}
            onRemove={() => onChange(entries.filter((other) => other.key !== entry.key))}
          />
        </fieldset>
      ))}
      <button type="button" className={styles.add} onClick={() => onChange([...entries, newEntry(kind)])}>
        <Icon name="plus" />
        Add {label.one.toLowerCase()}
      </button>
    </Section>
  );
}

/**
 * Reference images besides the main one, such as a side view, each with a label saying what it shows, and optionally a
 * description of it in full, which stands in for the entry's. Another can be added once the last image (main, when
 * there are none) has a file or a saved image. savedImage: the URL of the image a saved one has now. fallbackSeed: the
 * seed their suggestions get without one of their own (the entry's, or the image model's).
 */
function ExtraImageList({
  hasMain,
  images,
  savedImage,
  onChange,
  suggest,
  seedable,
  fallbackSeed,
}: {
  hasMain: boolean;
  images: ExtraImage[];
  savedImage: (extra: ExtraImage) => string | null;
  onChange: (images: ExtraImage[]) => void;
  suggest: ((image: ImageShown) => SuggestionRequest) | null;
  seedable: boolean;
  fallbackSeed: number | null;
}) {
  const update = (key: number, change: Partial<ExtraImage>) =>
    onChange(images.map((image) => (image.key === key ? { ...image, ...change } : image)));
  const last = images.at(-1);
  const canAdd = last ? !!(last.image || savedImage(last)) : hasMain;
  return (
    <>
      {images.map((extra, index) => (
        <div key={extra.key} className={styles.extraImage} role="group" aria-label={`Image ${index + 2}`}>
          <label>
            Shows
            <input
              dir="auto"
              value={extra.label}
              onChange={(event) => update(extra.key, { label: event.target.value })}
              placeholder="Side view"
              required
            />
          </label>
          <label>
            Described as <span className={styles.optional}>optional</span>
            <textarea
              dir="auto"
              value={extra.description ?? ""}
              onChange={(event) => update(extra.key, { description: event.target.value })}
              rows={2}
              placeholder="Leave empty to draw the description above, showing this"
            />
          </label>
          <p className={styles.hint}>
            What this image shows, in full. It&apos;s used instead of the description above, for this image and the shots
            that choose it, so say who or what it is too.
          </p>
          <ImagePicker
            image={extra.image}
            saved={savedImage(extra)}
            onChange={(image) => update(extra.key, { image })}
            suggest={suggest && (() => suggest(extra))}
            seedable={seedable}
            seed={{ seed: extra.seed ?? null, onSeed: (seed) => update(extra.key, { seed }) }}
            fallbackSeed={fallbackSeed}
            clearable={false}
          />
          <RemoveButton
            label={`Remove image ${index + 2}`}
            name={extra.label.trim() ? `the image "${extra.label.trim()}"` : "this image"}
            usedBy={extra.usedBy}
            onRemove={() => onChange(images.filter((other) => other.key !== extra.key))}
          />
        </div>
      ))}
      {canAdd && (
        <>
          <button
            type="button"
            className={styles.imageButton}
            onClick={() => onChange([...images, { key: newKey(), label: "", image: null }])}
          >
            Add image
          </button>
          {images.length === 0 && <p className={styles.hint}>More views or states, such as a side view.</p>}
        </>
      )}
    </>
  );
}

/**
 * clearable: offers to remove the chosen file; an extra image is removed whole instead. seed: its suggestions', and
 * fallbackSeed the one they get without it; seedHint: what else the seed is for. saved: the URL of the image a saved
 * entry has, shown until a file replaces it.
 */
function ImagePicker({
  image,
  saved,
  onChange,
  suggest,
  seedable,
  seed,
  fallbackSeed,
  seedHint,
  clearable = true,
}: {
  image: File | null;
  saved: string | null;
  onChange: (image: File | null) => void;
  suggest: (() => SuggestionRequest) | null;
  seedable: boolean;
  seed: HeldSeed;
  fallbackSeed: number | null;
  seedHint?: string;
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
      ) : saved ? (
        <ZoomableImage src={saved} alt="Saved image" />
      ) : (
        <div className={styles.imagePlaceholder}>
          <Icon name="image" size={22} />
          No image
        </div>
      )}
      <label className={styles.imageButton}>
        {image || saved ? "Replace image" : "Reference image"}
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
      {suggest && (
        <SuggestImage
          request={suggest}
          onUse={choose}
          seedable={seedable}
          seed={seed}
          fallbackSeed={fallbackSeed}
          seedHint={seedHint}
        />
      )}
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
