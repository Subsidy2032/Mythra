import type {
  ApiModelChoice,
  Model,
  ProjectRules,
  ResolvedWorkflow,
  StepInfo,
  TrackKindRule,
  UnavailableKind,
} from "@/lib/api";
import { sameValue } from "@/lib/same-value";
import { asSentence } from "@/lib/sentences";

// The project form's fields (for a new project, or one being edited), how they travel as FormData to the Server
// Action, and the checks both sides run: the browser before submitting, the action again on what it receives. What
// the API decides (its limits, audio formats, model types and track kinds) comes from it as ProjectRules.
//
// When editing, what's already saved carries its ID (and whether it has an image); what doesn't is new.

export const MAX_IMAGE_BYTES = 10 * 1024 * 1024;
// Below serverActions.bodySizeLimit in next.config.ts, which also counts the form's other fields.
export const MAX_TOTAL_IMAGE_BYTES = 50 * 1024 * 1024;
// Converted to PNG before upload (src/lib/images.ts): reference images are stored as PNG.
export const IMAGE_TYPES = ["image/png", "image/jpeg", "image/webp"];
// Tracks and voice recordings are sent as they are, so these stay below the body size limit too.
export const MAX_TOTAL_TRACK_BYTES = 60 * 1024 * 1024;
export const MAX_TOTAL_VOICE_SAMPLE_BYTES = 30 * 1024 * 1024;
// Documents are read in the browser, as text.
export const DOCUMENT_EXTENSIONS = [".txt", ".md"];
// Offered when the image and video models in use list no aspect ratios in common.
export const FALLBACK_ASPECT_RATIOS = ["16:9", "9:16", "1:1"];

export type EntryKind = "character" | "location" | "prop";
// One of ProjectRules.model_types and ProjectRules.track_kinds.
export type ModelType = string;
export type TrackKind = string;

/** A model in the catalog, by its platform and ID. */
export type ModelRef = { platform: string; modelId: string };
export type ModelChoices = Partial<Record<ModelType, ModelRef>>;
/** The seed of every output made by a model of a type, by type; a type left out gets a new one each run. */
export type Seeds = Partial<Record<ModelType, number>>;

/**
 * A reference image besides an entry's main one, such as a side view: what it shows, optionally described in full (in
 * place of the entry's description), and its file if chosen.
 */
export type ExtraImageInput = {
  label: string;
  description?: string;
  image: File | null;
  // Saved: its ID, and whether it has an image, which a chosen file replaces (told as it's sent: withSavedImages).
  id?: string;
  hasImage?: boolean;
};

export type EntryInput = {
  name: string;
  description: string;
  // The main reference image.
  image: File | null;
  // Saved: its ID, and whether its main image is there, which a chosen file replaces (withSavedImages).
  id?: string;
  hasImage?: boolean;
  extraImages?: ExtraImageInput[];
  // The seed of its reference images, over the image model's; none (or null) for that. Not for must-match props.
  seed?: number | null;
  // Props only: a real object (a product, logo or packaging) whose image is uploaded, never generated.
  mustMatch?: boolean;
  // Characters only: the ID of the voice they speak in, on the project's speech platform. None uses its default voice.
  voice?: string;
  // Characters only: a recording of them to clone their voice from instead, with the user's confirmation that they
  // have the speaker's permission.
  voiceSample?: File | null;
  voiceConsent?: boolean;
};

/**
 * Audio of the project's own that scenes reuse: music (a jingle, a theme), a sound effect or ambience, uploaded or
 * generated. It can belong to a character, location or prop.
 */
export type TrackInput = {
  name: string;
  description: string;
  kind: TrackKind;
  owner: EntryRef | null;
  // How long its audio is made when it's generated.
  seconds: number;
  file: File | null;
  // Saved: its ID. A saved track keeps its kind and audio.
  id?: string;
};

/** Text that scripts and suggestions follow, such as a brief or brand guidelines. */
export type DocumentInput = {
  name: string;
  text: string;
  // Saved: its ID.
  id?: string;
};

export type ProjectInput = {
  title: string;
  premise: string;
  style: string;
  aspectRatio: string;
  // A loudness standard's name.
  loudness: string;
  characters: EntryInput[];
  locations: EntryInput[];
  props: EntryInput[];
  tracks: TrackInput[];
  documents: DocumentInput[];
  // What every script must keep to, in order (Project.rules), such as where each person sits at a table.
  rules: string[];
  // What the project had when the form was opened, as savedItems names it; none for a new project. Saving deletes only
  // what of it the form no longer has: what the project has besides was added since, by a script or in another tab.
  openedWith: string[];
  // Like characters' voices: "" uses the platform's default voice.
  narratorVoice: string;
  narratorVoiceSample: File | null;
  narratorVoiceConsent: boolean;
  // Types left out use the default model of their type. Voice IDs belong to the platform of the model that speaks
  // the lines (see speakingType). A new project's form holds every type's; only those of the types its workflow uses
  // are saved (workflowModels).
  models: ModelChoices;
  // The types whose model was chosen in the form. Saving a project sets only theirs: the other types' steps keep the
  // models they have, whatever models says.
  chosenTypes: ModelType[];
  seeds: Seeds;
  // The workflow it runs, and the option picked for each of its choices.
  workflow: string;
  workflowChoices: Record<string, string>;
};

export type SuggestionField = "title" | "premise" | "style" | "name" | "description" | "image" | "voice" | "audio";

/** A character, location or prop by its place in the form, since it has no ID before the project is created. */
export type EntryRef = { kind: EntryKind; index: number };

/** What the API's POST /suggestions takes: the field, and the form's text as it is now (images aren't sent). */
export type SuggestionRequest = {
  field: SuggestionField;
  draft: {
    title: string;
    premise: string;
    style: string;
    aspect_ratio: string;
    characters: { name: string; description: string; voice: string }[];
    locations: { name: string; description: string }[];
    props: { name: string; description: string; must_match: boolean }[];
    tracks: { name: string; description: string; kind: TrackKind; owner: EntryRef | null; seconds: number }[];
    documents: { name: string; text: string }[];
    narrator_voice: string;
  };
  // The models chosen so far, by type; suggestions use them rather than the defaults.
  models: Record<string, { platform: string; model_id: string }>;
  // The workflow chosen so far, which says whose voices a voice is chosen from.
  workflow: string;
  workflow_choices: Record<string, string>;
  // For a model that takes a seed: the same seed and form make the same suggestion.
  seed?: number;
  // For a character's, location's or prop's name, description or image, or a character's voice (without one, a
  // voice is the narrator's).
  entry?: EntryRef;
  // For an image: what an extra image shows, and its description, which it's drawn from in place of the entry's; left
  // out for the main image.
  image_label?: string;
  image_description?: string;
  // For a track's audio, name or description: its place in the form.
  track?: number;
};

export const ENTRY_LABELS: Record<EntryKind, { one: string; many: string }> = {
  character: { one: "Character", many: "Characters" },
  location: { one: "Location", many: "Locations" },
  prop: { one: "Prop", many: "Props and products" },
};

const KINDS: EntryKind[] = ["character", "location", "prop"];

const entriesOf = (input: ProjectInput, kind: EntryKind) =>
  ({ character: input.characters, location: input.locations, prop: input.props })[kind];

/**
 * A name's letters and digits (and the marks on them) in one case, in any script, with a space for whatever is between
 * them: two names are the same when these are, and it's "" for a name with none. The API refuses to add a name that's
 * the same as another in its list, and has the last word; comparing them here, the same way (_words in
 * server/production/ids.py), says so before anything is saved.
 */
export function nameWords(name: string): string {
  return name.normalize("NFKC").toLowerCase().replaceAll("ς", "σ").match(/[\p{L}\p{N}][\p{L}\p{M}\p{N}]*/gu)?.join(" ") ?? "";
}

export function imageError(file: File): string | null {
  if (!IMAGE_TYPES.includes(file.type)) return `${file.name} isn't a PNG, JPEG or WebP image`;
  return sizeError(file, MAX_IMAGE_BYTES);
}

/**
 * A size as it's said to a person ("150 MB", "1.5 MB", "102.3 KB", "1 byte"): in the largest unit it has at least a
 * tenth of, rounded down to one decimal, so a limit is never said as more than it is.
 */
export function formatBytes(bytes: number): string {
  for (const [unit, size] of [["MB", 1024 * 1024], ["KB", 1024]] as const) {
    if (bytes * 10 >= size) return `${Math.floor((bytes * 10) / size) / 10} ${unit}`;
  }
  return bytes === 1 ? "1 byte" : `${bytes} bytes`;
}

/** Why a file is too large to send, saying the limit ("clip.mov is larger than 150 MB"), or null. */
export function sizeError(file: File, maxBytes: number): string | null {
  return file.size > maxBytes ? `${file.name} is larger than ${formatBytes(maxBytes)}` : null;
}

/** How long a sound is, as it's said to a person: "60 minutes", "1.5 minutes", "45 seconds". */
function soundLength(seconds: number): string {
  if (seconds < 60) return seconds === 1 ? "1 second" : `${seconds} seconds`;
  const minutes = Math.floor(seconds / 6) / 10;
  return minutes === 1 ? "1 minute" : `${minutes} minutes`;
}

/**
 * How large a file uploaded as a take can be, by the media of the output's step, and the sentence that says so under
 * the field, with how much sound a sound can hold ("The file can be up to 150 MB and hold up to 60 minutes of sound.").
 * Captions have a smaller limit of their own. What the API doesn't say (one older than the client) is null, or left out
 * of the sentence: nothing is checked then, and the API has the last word.
 */
export function uploadLimit(
  rules: ProjectRules,
  media: StepInfo["media"],
): { maxBytes: number | null; hint: string | null } {
  const bytes = media === "captions" ? rules.max_caption_bytes : rules.max_upload_bytes;
  const maxBytes = Number.isFinite(bytes) ? bytes : null;
  const parts: string[] = [];
  if (maxBytes !== null) parts.push(`be up to ${formatBytes(maxBytes)}`);
  if (media === "audio" && Number.isFinite(rules.max_sound_seconds)) {
    parts.push(`hold up to ${soundLength(rules.max_sound_seconds)} of sound`);
  }
  return { maxBytes, hint: parts.length ? `The file can ${parts.join(" and ")}.` : null };
}

/** The rule for a kind of track; a kind the API doesn't have gets the first kind's (validateProject reports it). */
export function trackKindRule(rules: ProjectRules, kind: TrackKind): TrackKindRule {
  return rules.track_kinds.find((rule) => rule.kind === kind) ?? rules.track_kinds[0];
}

/** "a, b or c". */
export function orList(items: string[]): string {
  return items.length > 1 ? `${items.slice(0, -1).join(", ")} or ${items.at(-1)}` : (items[0] ?? "");
}

/** "a, b and c". */
export function andList(items: string[]): string {
  return items.length > 1 ? `${items.slice(0, -1).join(", ")} and ${items.at(-1)}` : (items[0] ?? "");
}

function audioError(file: File, maxBytes: number, extensions: string[]): string | null {
  if (!extensions.some((extension) => file.name.toLowerCase().endsWith(extension))) {
    return `${file.name} isn't ${orList(extensions.map((extension) => extension.slice(1).toUpperCase()))} audio`;
  }
  return sizeError(file, maxBytes);
}

export function trackError(file: File, rules: ProjectRules): string | null {
  return audioError(file, rules.max_track_bytes, rules.audio_extensions);
}

export function voiceSampleError(file: File, rules: ProjectRules): string | null {
  return audioError(file, rules.max_voice_sample_bytes, rules.audio_extensions);
}

/** Finds names that are the same within one list, which the API refuses, and those without a letter or digit. */
function nameClash(label: string, names: string[]): string | null {
  const seen = new Map<string, string>();
  for (const [index, raw] of names.entries()) {
    const name = raw.trim();
    if (!name) return `${label} ${index + 1} needs a name`;
    const words = nameWords(name);
    if (!words) return `${label} ${index + 1}'s name needs at least one letter or digit`;
    const clash = seen.get(words);
    if (clash) return `${label}s "${clash}" and "${name}" are too alike: give them different names`;
    seen.set(words, name);
  }
  return null;
}

/**
 * An entry's extra images each need a label, and like names, the API refuses two the same, so labels must differ and
 * not be "main", the main image's. A must-match entry's images all have to be photos of the real thing.
 */
function extraImagesProblem(entry: EntryInput): string | null {
  const name = entry.name.trim();
  const seen = new Set(["main"]);
  for (const [index, extra] of (entry.extraImages ?? []).entries()) {
    const label = extra.label.trim();
    if (!label) return `Image ${index + 2} of "${name}" needs a label saying what it shows`;
    const words = nameWords(label);
    if (!words) return `The label of image ${index + 2} of "${name}" needs at least one letter or digit`;
    if (seen.has(words)) return `"${name}" has more than one image called "${label}": give them different labels`;
    seen.add(words);
    if (entry.mustMatch && !extra.image && !extra.hasImage) {
      return `"${name}" must match exactly, so its image "${label}" needs a photo of the real thing`;
    }
  }
  return null;
}

/**
 * A recording to clone a voice from must be audio, with the speaker's permission confirmed. Without one, when the
 * speech platform has no default voice (voiceRequired), every speaker needs a voice, or their lines can't be spoken.
 */
function voiceProblem(input: ProjectInput, rules: ProjectRules, voiceRequired: boolean): string | null {
  const speakers = [
    ...input.characters.map((character, index) => ({
      who: character.name.trim() || `character ${index + 1}`,
      voice: character.voice ?? "",
      sample: character.voiceSample ?? null,
      consent: !!character.voiceConsent,
    })),
    {
      who: "the narrator",
      voice: input.narratorVoice,
      sample: input.narratorVoiceSample,
      consent: input.narratorVoiceConsent,
    },
  ];
  let sampleBytes = 0;
  for (const { who, voice, sample, consent } of speakers) {
    if (sample) {
      const error = voiceSampleError(sample, rules);
      if (error) return error;
      if (!consent) return `Confirm that you have permission to clone the voice of ${who}`;
      sampleBytes += sample.size;
    } else if (!voice && voiceRequired) {
      return `Choose a voice for ${who}`;
    }
  }
  if (sampleBytes > MAX_TOTAL_VOICE_SAMPLE_BYTES) {
    return `The voice recordings add up to more than ${formatBytes(MAX_TOTAL_VOICE_SAMPLE_BYTES)}`;
  }
  return null;
}

/**
 * The first problem with the form, or null when it can be sent. voiceRequired: the chosen speech model's platform has
 * no default voice.
 */
export function validateProject(
  input: ProjectInput,
  rules: ProjectRules,
  { voiceRequired = false } = {},
): string | null {
  if (!input.title.trim()) return "Give the project a title";
  if (!nameWords(input.title)) return "The title needs at least one letter or digit";
  if (!input.premise.trim()) return "Describe the premise";
  if (!/^[1-9][0-9]*:[1-9][0-9]*$/.test(input.aspectRatio)) return "Choose an aspect ratio";
  if (!rules.loudness_standards.some((standard) => standard.name === input.loudness)) return "Choose where it will play";
  const seedProblem = `A seed is a whole number from 0 to ${rules.max_seed}`;
  if (Object.values(input.seeds).some((seed) => !isSeed(seed, rules.max_seed))) return seedProblem;

  let totalBytes = 0;
  for (const kind of KINDS) {
    const entries = entriesOf(input, kind);
    const clash = nameClash(ENTRY_LABELS[kind].one, entries.map((entry) => entry.name));
    if (clash) return clash;
    for (const entry of entries) {
      if (entry.mustMatch && !entry.image && !entry.hasImage) {
        return `"${entry.name.trim()}" must match exactly, so it needs an image of the real thing`;
      }
      if (typeof entry.seed === "number" && !isSeed(entry.seed, rules.max_seed)) return seedProblem;
      const problem = extraImagesProblem(entry);
      if (problem) return problem;
      for (const image of [entry.image, ...(entry.extraImages ?? []).map((extra) => extra.image)]) {
        if (!image) continue;
        const error = imageError(image);
        if (error) return error;
        totalBytes += image.size;
      }
    }
  }
  if (totalBytes > MAX_TOTAL_IMAGE_BYTES) {
    return `The images add up to more than ${formatBytes(MAX_TOTAL_IMAGE_BYTES)}`;
  }

  const trackClash = nameClash("Track", input.tracks.map((track) => track.name));
  if (trackClash) return trackClash;
  let trackBytes = 0;
  for (const track of input.tracks) {
    const name = track.name.trim();
    if (!rules.track_kinds.some(({ kind }) => kind === track.kind)) {
      return `Choose whether track "${name}" is ${orList(rules.track_kinds.map(({ phrase }) => phrase))}`;
    }
    if (track.owner && track.owner.index >= entriesOf(input, track.owner.kind).length) {
      return `Track "${name}" belongs to a ${track.owner.kind} that isn't in the project`;
    }
    // A saved track keeps its audio.
    if (track.id) continue;
    if (!track.file) return `Upload or generate the audio of track "${name}"`;
    const error = trackError(track.file, rules);
    if (error) return error;
    trackBytes += track.file.size;
  }
  if (trackBytes > MAX_TOTAL_TRACK_BYTES) {
    return `The tracks add up to more than ${formatBytes(MAX_TOTAL_TRACK_BYTES)}`;
  }

  const documentClash = nameClash("Document", input.documents.map((document) => document.name));
  if (documentClash) return documentClash;
  let characters = 0;
  for (const document of input.documents) {
    if (!document.text.trim()) return `Document "${document.name.trim()}" is empty`;
    if (document.text.length > rules.max_document_chars) {
      return `Document "${document.name.trim()}" is longer than ${rules.max_document_chars} characters`;
    }
    characters += document.text.length;
  }
  if (characters > rules.max_total_document_chars) {
    return `The documents add up to more than ${rules.max_total_document_chars} characters`;
  }
  const ruleProblem = rulesProblem(input.rules, rules);
  if (ruleProblem) return ruleProblem;
  return voiceProblem(input, rules, voiceRequired);
}

/** What's wrong with a project's rules, as the API checks them (each is kept without the space around it), or null. */
export function rulesProblem(rules: string[], limits: Pick<ProjectRules, "max_rules" | "max_rule_chars">): string | null {
  const trimmed = rules.map((rule) => rule.trim());
  if (trimmed.length > limits.max_rules) return `A project can have at most ${limits.max_rules} rules`;
  for (const [index, rule] of trimmed.entries()) {
    if (!rule) return `Rule ${index + 1} is empty`;
    if (rule.length > limits.max_rule_chars) return `Rule ${index + 1} is longer than ${limits.max_rule_chars} characters`;
    if (trimmed.indexOf(rule) < index) return `Rule ${index + 1} is the same as rule ${trimmed.indexOf(rule) + 1}`;
  }
  return null;
}

/**
 * Fields: title, premise, style, aspect_ratio, loudness, narrator_voice, narrator_voice_sample, narrator_voice_consent,
 * model.<type> ("<platform>/<model ID>"), chosen_model.<type> (for a type whose model was chosen in the form),
 * seed.<type>, workflow, choice.<choice ID> (the option); character.<n>.name / .description / .image / .seed /
 * .extra.<m>.label / .extra.<m>.description / .extra.<m>.image / .voice / .voice_sample / .voice_consent (and location,
 * and prop with .must_match, without .seed when it's set);
 * track.<n>.name / .description / .kind / .owner ("<kind>.<n>") / .seconds / .file; document.<n>.name / .text;
 * rule.<n>.text; opened.<n>.item (what the form was opened with).
 * Saved items also have .id, and saved images .has_image.
 */
export function toFormData(input: ProjectInput): FormData {
  const data = new FormData();
  data.set("title", input.title);
  data.set("premise", input.premise);
  data.set("style", input.style);
  data.set("aspect_ratio", input.aspectRatio);
  data.set("loudness", input.loudness);
  data.set("narrator_voice", input.narratorVoice);
  if (input.narratorVoiceSample) data.set("narrator_voice_sample", input.narratorVoiceSample);
  if (input.narratorVoiceConsent) data.set("narrator_voice_consent", "on");
  for (const [type, model] of Object.entries(input.models)) if (model) data.set(`model.${type}`, modelKey(model));
  for (const type of input.chosenTypes) data.set(`chosen_model.${type}`, "on");
  for (const [type, seed] of Object.entries(input.seeds)) if (seed !== undefined) data.set(`seed.${type}`, String(seed));
  data.set("workflow", input.workflow);
  for (const [choice, option] of Object.entries(input.workflowChoices)) data.set(`choice.${choice}`, option);
  for (const kind of KINDS) {
    for (const [index, entry] of entriesOf(input, kind).entries()) {
      data.set(`${kind}.${index}.name`, entry.name);
      data.set(`${kind}.${index}.description`, entry.description);
      if (entry.id) data.set(`${kind}.${index}.id`, entry.id);
      if (entry.hasImage) data.set(`${kind}.${index}.has_image`, "on");
      if (entry.image) data.set(`${kind}.${index}.image`, entry.image);
      // A must-match prop's images are never generated, so it has no seed.
      if (typeof entry.seed === "number" && !entry.mustMatch) data.set(`${kind}.${index}.seed`, String(entry.seed));
      if (entry.mustMatch) data.set(`${kind}.${index}.must_match`, "on");
      if (entry.voice) data.set(`${kind}.${index}.voice`, entry.voice);
      if (entry.voiceSample) data.set(`${kind}.${index}.voice_sample`, entry.voiceSample);
      if (entry.voiceConsent) data.set(`${kind}.${index}.voice_consent`, "on");
      for (const [extra, { label, description, image, id, hasImage }] of (entry.extraImages ?? []).entries()) {
        data.set(`${kind}.${index}.extra.${extra}.label`, label);
        if (description) data.set(`${kind}.${index}.extra.${extra}.description`, description);
        if (image) data.set(`${kind}.${index}.extra.${extra}.image`, image);
        if (id) data.set(`${kind}.${index}.extra.${extra}.id`, id);
        if (hasImage) data.set(`${kind}.${index}.extra.${extra}.has_image`, "on");
      }
    }
  }
  for (const [index, track] of input.tracks.entries()) {
    data.set(`track.${index}.name`, track.name);
    data.set(`track.${index}.description`, track.description);
    data.set(`track.${index}.kind`, track.kind);
    if (track.owner) data.set(`track.${index}.owner`, `${track.owner.kind}.${track.owner.index}`);
    data.set(`track.${index}.seconds`, String(track.seconds));
    if (track.file) data.set(`track.${index}.file`, track.file);
    if (track.id) data.set(`track.${index}.id`, track.id);
  }
  for (const [index, document] of input.documents.entries()) {
    data.set(`document.${index}.name`, document.name);
    data.set(`document.${index}.text`, document.text);
    if (document.id) data.set(`document.${index}.id`, document.id);
  }
  for (const [index, rule] of input.rules.entries()) data.set(`rule.${index}.text`, rule);
  for (const [index, item] of input.openedWith.entries()) data.set(`opened.${index}.item`, item);
  return data;
}

/** The input toFormData sent; entries keep their order. */
export function fromFormData(data: FormData): ProjectInput {
  // Multipart encoding sends line breaks as CRLF; the form had LF.
  const text = (name: string) => {
    const value = data.get(name);
    return typeof value === "string" ? value.replace(/\r\n/g, "\n") : "";
  };
  // A file input left empty sends a nameless, empty file.
  const file = (name: string) => {
    const value = data.get(name);
    return value instanceof File && value.size > 0 ? value : null;
  };
  // A number, or undefined when it isn't sent (validateProject checks it's a seed).
  const number = (name: string) => (data.has(name) ? Number(text(name)) : undefined);
  // A saved item's ID and whether it has an image, left out for new ones.
  const saved = (prefix: string) => {
    const id = text(`${prefix}.id`);
    return { ...(id && { id }), ...(data.get(`${prefix}.has_image`) === "on" && { hasImage: true }) };
  };
  // The numbers of a list's items, in order, found by their name fields.
  // Numbered by the field every item has: name, or label for extra images.
  const indexes = (prefix: string, field = "name") => {
    const found = new Set<number>();
    for (const key of data.keys()) {
      const match = key.match(new RegExp(`^${prefix.replaceAll(".", "\\.")}\\.(\\d+)\\.${field}$`));
      if (match) found.add(Number(match[1]));
    }
    return [...found].sort((a, b) => a - b);
  };
  const entries = (kind: EntryKind): EntryInput[] =>
    indexes(kind).map((index) => {
      const voice = text(`${kind}.${index}.voice`);
      const voiceSample = file(`${kind}.${index}.voice_sample`);
      const voiceConsent = data.get(`${kind}.${index}.voice_consent`) === "on";
      const seed = number(`${kind}.${index}.seed`);
      const extra = `${kind}.${index}.extra`;
      const extraImages = indexes(extra, "label").map((number) => ({
        label: text(`${extra}.${number}.label`),
        ...(data.has(`${extra}.${number}.description`) && { description: text(`${extra}.${number}.description`) }),
        image: file(`${extra}.${number}.image`),
        ...saved(`${extra}.${number}`),
      }));
      return {
        name: text(`${kind}.${index}.name`),
        description: text(`${kind}.${index}.description`),
        image: file(`${kind}.${index}.image`),
        ...saved(`${kind}.${index}`),
        ...(seed !== undefined && { seed }),
        ...(kind === "prop" && { mustMatch: data.get(`${kind}.${index}.must_match`) === "on" }),
        ...(kind === "character" && voice && { voice }),
        ...(kind === "character" && voiceSample && { voiceSample }),
        ...(kind === "character" && voiceConsent && { voiceConsent }),
        ...(extraImages.length > 0 && { extraImages }),
      };
    });
  return {
    title: text("title"),
    premise: text("premise"),
    style: text("style"),
    aspectRatio: text("aspect_ratio"),
    loudness: text("loudness"),
    characters: entries("character"),
    locations: entries("location"),
    props: entries("prop"),
    tracks: indexes("track").map((index) => ({
      name: text(`track.${index}.name`),
      description: text(`track.${index}.description`),
      // Checked by validateProject.
      kind: text(`track.${index}.kind`),
      owner: entryRef(text(`track.${index}.owner`)),
      seconds: Number(text(`track.${index}.seconds`)) || 0,
      file: file(`track.${index}.file`),
      ...saved(`track.${index}`),
    })),
    documents: indexes("document").map((index) => ({
      name: text(`document.${index}.name`),
      text: text(`document.${index}.text`),
      ...saved(`document.${index}`),
    })),
    rules: indexes("rule", "text").map((index) => text(`rule.${index}.text`)),
    openedWith: indexes("opened", "item").map((index) => text(`opened.${index}.item`)),
    narratorVoice: text("narrator_voice"),
    narratorVoiceSample: file("narrator_voice_sample"),
    narratorVoiceConsent: data.get("narrator_voice_consent") === "on",
    models: Object.fromEntries(
      [...data.keys()]
        .filter((key) => key.startsWith("model.") && text(key))
        .map((key) => [key.slice("model.".length), modelRef(text(key))]),
    ),
    chosenTypes: [...data.keys()]
      .filter((key) => key.startsWith("chosen_model."))
      .map((key) => key.slice("chosen_model.".length)),
    seeds: Object.fromEntries(
      [...data.keys()].filter((key) => key.startsWith("seed.")).map((key) => [key.slice("seed.".length), number(key)]),
    ),
    workflow: text("workflow"),
    workflowChoices: Object.fromEntries(
      [...data.keys()].filter((key) => key.startsWith("choice.")).map((key) => [key.slice("choice.".length), text(key)]),
    ),
  };
}

/** "<kind>.<n>", as toFormData sends a track's owner, or null for none (or anything else). */
function entryRef(value: string): EntryRef | null {
  const match = value.match(/^(character|location|prop)\.(\d+)$/);
  return match ? { kind: match[1] as EntryKind, index: Number(match[2]) } : null;
}

/**
 * The request for a suggestion of a project field, of a character's, location's or prop's field (with entry), or of a
 * track's (with track). A voice without entry is the narrator's. image: for an extra image's suggestion, what it shows,
 * and its description.
 */
export function suggestionRequest(
  input: ProjectInput,
  field: SuggestionField,
  { entry, image, track }: { entry?: EntryRef; image?: ImageShown; track?: number } = {},
): SuggestionRequest {
  const text = (entries: EntryInput[]) => entries.map(({ name, description }) => ({ name, description }));
  return {
    field,
    draft: {
      title: input.title,
      premise: input.premise,
      style: input.style,
      aspect_ratio: input.aspectRatio,
      characters: input.characters.map(({ name, description, voice }) => ({ name, description, voice: voice ?? "" })),
      locations: text(input.locations),
      props: input.props.map(({ name, description, mustMatch }) => ({ name, description, must_match: !!mustMatch })),
      tracks: input.tracks.map(({ name, description, kind, owner, seconds }) => ({
        name,
        description,
        kind,
        owner,
        seconds,
      })),
      documents: input.documents.map(({ name, text }) => ({ name, text })),
      narrator_voice: input.narratorVoice,
    },
    models: apiModels(input.models),
    workflow: input.workflow,
    workflow_choices: input.workflowChoices,
    ...(entry && { entry }),
    ...(image?.label.trim() && { image_label: image.label.trim() }),
    ...(image?.description?.trim() && { image_description: image.description.trim() }),
    ...(track !== undefined && { track }),
  };
}

/** What an extra image shows, for its suggestion: its label, and its description, which stands in for the entry's. */
export type ImageShown = Pick<ExtraImageInput, "label" | "description">;

/** A seed from 0 to maxSeed (ProjectRules.max_seed), drawn with random (a number from 0 up to 1, like Math.random's). */
export function randomSeed(maxSeed: number, random: () => number = Math.random): number {
  return Math.floor(random() * (maxSeed + 1));
}

/** Whether value is a seed: a whole number from 0 to maxSeed. */
export function isSeed(value: unknown, maxSeed: number): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= 0 && value <= maxSeed;
}

/** A new project's seeds: one at random for each model type, so its outputs are repeatable from the start. */
export function initialSeeds(modelTypes: ModelType[], maxSeed: number, random: () => number = Math.random): Seeds {
  return Object.fromEntries(modelTypes.map((type) => [type, randomSeed(maxSeed, random)]));
}

/** The types whose seed has to change from saved to seeds, each with its new seed (null to unset it). */
export function changedSeeds(saved: Seeds, seeds: Seeds): [ModelType, number | null][] {
  const types = new Set([...Object.keys(saved), ...Object.keys(seeds)]);
  return [...types].flatMap((type) => (saved[type] === seeds[type] ? [] : [[type, seeds[type] ?? null]]));
}

/** "<platform>/<model ID>": platforms have no slashes, but model IDs may. */
export function modelKey({ platform, modelId }: ModelRef): string {
  return `${platform}/${modelId}`;
}

export function modelRef(key: string): ModelRef {
  const [platform, ...id] = key.split("/");
  return { platform, modelId: id.join("/") };
}

/** Model choices as the API takes them. */
export function apiModels(models: ModelChoices): Record<string, ApiModelChoice> {
  return Object.fromEntries(
    Object.entries(models).flatMap(([type, model]) =>
      model ? [[type, { platform: model.platform, model_id: model.modelId }]] : [],
    ),
  );
}

/** The model each type starts with: its default model, or where that can't run, the first one that can. */
export function initialModels(models: Model[], modelTypes: ModelType[]): ModelChoices {
  const choices: ModelChoices = {};
  for (const type of modelTypes) {
    // A model that can't run here isn't chosen for the user, whatever the reason: its provider's API key isn't set, its
    // libraries or the service it runs on aren't on this server, or a public demo doesn't run it.
    const offered = models.filter((model) => model.type === type && model.unavailable === null);
    const model = offered.find((candidate) => candidate.is_default) ?? offered[0];
    if (model) choices[type] = { platform: model.platform, modelId: model.id };
  }
  return choices;
}

/**
 * What a new project's form says by a type whose default model can't run here, with the API's reason, while another is
 * chosen for it: initialModels takes the first that can run, which may be one that's paid for. Null otherwise. models:
 * those that aren't offered too (listUnofferedModels), since the default can be one.
 */
export function defaultModelNote(models: Model[], type: ModelType, choice: ModelRef | undefined): string | null {
  const standard = models.find((model) => model.type === type && model.is_default);
  if (!standard?.unavailable || !choice) return null;
  if (modelKey(choice) === modelKey({ platform: standard.platform, modelId: standard.id })) return null;
  return `The default, ${standard.id} (${standard.platform}), can't run here, so another is chosen. ${asSentence(standard.unavailable)}`;
}

/**
 * The models a new project is saved with: those of the types its workflow's steps use, which are the ones the form
 * shows. The form holds a model for every type (initialModels), for a type the workflow's options bring in later, but
 * says that a default can't run, so another is chosen, only by the types it shows. A type left out is the API's to fill:
 * its steps take the default model, and once the workflow runs them, the edit form and the project's page say if that
 * can't run, rather than a model nobody saw being used, which may be one that's paid for.
 */
export function workflowModels(models: ModelChoices, workflow: Pick<ResolvedWorkflow, "model_types">): ModelChoices {
  return Object.fromEntries(Object.entries(models).filter(([type]) => workflow.model_types.includes(type)));
}

/** The catalog model a choice refers to, if it's offered. */
export function chosenModel(models: Model[], choice: ModelRef | undefined): Model | undefined {
  return choice && models.find((model) => model.platform === choice.platform && model.id === choice.modelId);
}

/** The ratios in every model's list, in the first one's order; see FALLBACK_ASPECT_RATIOS. */
export function commonAspectRatios([first = [], ...others]: string[][]): string[] {
  const common = first.filter((ratio) => others.every((ratios) => ratios.includes(ratio)));
  return common.length ? common : FALLBACK_ASPECT_RATIOS;
}

/**
 * The models a type's steps use, each with the labels of its steps, the first step's first. model: null for the type's
 * default when that isn't offered any more, since GET /models then doesn't say which it is.
 */
export type StepModels = { model: ModelRef | null; steps: string[] }[];
export type OwnModels = Partial<Record<ModelType, StepModels>>;

/**
 * The models a saved project's steps use, by type: those of the steps its workflow runs, or where it runs none of a
 * type, of all of them. A step without a saved model, such as one added since, uses its type's default.
 */
export function stepModels(
  choices: Record<string, ApiModelChoice>,
  rules: Pick<ProjectRules, "model_steps" | "steps">,
  workflow: Pick<ResolvedWorkflow, "steps" | "model_types">,
  models: Model[],
): OwnModels {
  const own: Record<ModelType, StepModels> = {};
  for (const [step, type] of Object.entries(rules.model_steps)) {
    if (workflow.model_types.includes(type) && !workflow.steps.includes(step)) continue;
    const choice = choices[step];
    const standard = models.find((model) => model.type === type && model.is_default);
    const model = choice
      ? { platform: choice.platform, modelId: choice.model_id }
      : standard ? { platform: standard.platform, modelId: standard.id } : null;
    const label = rules.steps.find(({ name }) => name === step)?.label ?? step;
    const used = (own[type] ??= []);
    const same = used.find((each) => (each.model && modelKey(each.model)) === (model && modelKey(model)));
    if (same) same.steps.push(label);
    else used.push({ model, steps: [label] });
  }
  return own;
}

/** The model the form goes by for each type of a saved project: the first step's, where its steps use different ones. */
export function modelsByType(own: OwnModels): ModelChoices {
  return Object.fromEntries(Object.entries(own).map(([type, used]) => [type, used?.[0]?.model ?? undefined]));
}

/**
 * A type's models in use: the one chosen in the form, or else those a saved project's steps use, undefined for a default
 * that isn't known (see StepModels).
 */
export function modelsInUse(
  own: OwnModels | undefined,
  chosen: ModelChoices,
  type: ModelType,
): (ModelRef | undefined)[] {
  const choice = chosen[type];
  return choice ? [choice] : (own?.[type] ?? []).map(({ model }) => model ?? undefined);
}

// What an option says after the name of a model that can't run, by the kind of reason the API gives.
const WHY: Partial<Record<UnavailableKind, string>> = {
  not_run: ", not in this demo",
  not_installed: ", not installed here",
  api_key: ", needs an API key",
};

/**
 * What a listed model's option says in a model select: its name, that it's its type's default, and for one that can't
 * run here, why in a few words (", can't run" for a kind of reason without words of its own).
 */
export function modelOptionText(model: Model): string {
  const name = `${model.id} (${model.platform})${model.is_default ? ", default" : ""}`;
  if (model.unavailable === null) return name;
  return name + ((model.unavailable_kind && WHY[model.unavailable_kind]) ?? ", can't run");
}

/**
 * What the edit form offers and says by a type whose steps use what can't be chosen as one of the models: the option
 * that keeps it, and a note. That's when they use different models, or one that isn't offered any more (retired, or
 * without a client), or one that's listed but can't run here (its key was removed, say), which the API refuses to set,
 * for a step that has it too. The option is the way back to it once another is chosen; choosing it is no choice, so
 * nothing is sent for the type. The note also says which of different ones can't run here. Null otherwise. chosen: the
 * model chosen for the type in the form, if any. listed: the listed model the option stands for, which the select
 * leaves out of the others.
 */
export function keptModels(
  models: Model[],
  used: StepModels,
  chosen: ModelRef | undefined,
): { option: string; note: string; listed?: Model } | null {
  const named = (model: ModelRef | null) => (model ? `${model.modelId} (${model.platform})` : "the default");
  const offered = (model: ModelRef | null) => !!chosenModel(models, model ?? undefined);
  const problem = (model: ModelRef | null) => {
    if (!offered(model)) return ", not offered any more";
    return chosenModel(models, model ?? undefined)?.unavailable ? ", can't run here" : "";
  };
  if (used.length > 1) {
    const list = used
      .map(({ model, steps }) => `${steps.join(", ")}: ${named(model)}${problem(model)}`)
      .join("; ");
    return {
      option: "Each step keeps its own",
      note: chosen
        ? `Saving sets this model for all its steps, which use different ones now. ${list}.`
        : `Its steps use different models. ${list}. A model chosen here is set for all of them.`,
    };
  }
  if (!used.length) return null;
  const name = named(used[0].model);
  const listed = chosenModel(models, used[0].model ?? undefined);
  if (listed) {
    // One that can run is chosen like the others, and choosing it again takes the choice back.
    if (listed.unavailable === null) return null;
    return {
      option: modelOptionText(listed),
      note: chosen
        ? `Saving replaces ${name}, which can't run here, so it can't be chosen again until it can run.`
        : `${name} can't run here. ${asSentence(listed.unavailable)} The project keeps it until you choose another.`,
      listed,
    };
  }
  const starting = used[0].model ? name : "The default";
  return {
    option: `${starting}, not offered any more`,
    note: chosen
      ? `Saving replaces ${name}, which isn't offered any more, so it can't be chosen again.`
      : used[0].model
        ? `${starting} isn't offered any more. The project keeps it until you choose another.`
        : "The default isn't offered any more. The project goes by the default until you choose a model.",
  };
}

/**
 * The steps whose model a save has to change, each with its new one: those of a type chosen in the form that use another
 * or have none saved. The form says which types were chosen, since after a save that stopped partway the project can't.
 * One that can't run is sent too, for the API to say why.
 */
export function changedStepModels(
  choices: Record<string, ApiModelChoice>,
  modelSteps: Record<string, ModelType>,
  { models, chosenTypes }: Pick<ProjectInput, "models" | "chosenTypes">,
): [string, ApiModelChoice][] {
  return Object.entries(modelSteps).flatMap(([step, type]) => {
    const model = chosenTypes.includes(type) ? models[type] : undefined;
    const current = choices[step];
    if (!model || (current?.platform === model.platform && current.model_id === model.modelId)) return [];
    return [[step, { platform: model.platform, model_id: model.modelId }]];
  });
}

/**
 * Whether the form holds anything it didn't start with: a value typed, chosen, added or removed, or a file chosen.
 * Values are compared whole, so something typed and taken back leaves the form as it started; files are compared as
 * themselves, since another file is another choice whatever its name.
 */
export function formChanged(start: ProjectInput, now: ProjectInput): boolean {
  return !sameValue(start, now);
}

type Listed = { id?: string; name: string; extraImages?: { id?: string; label: string }[] };
/** The lists of a saved project, or of the form. */
type Lists = Record<"characters" | "locations" | "props" | "tracks" | "documents", Listed[]> & { rules: string[] };

/**
 * The saved items of the lists, each with its name: "character/mara", "character/mara/side" for an extra image,
 * "track/theme", "document/brief", and a rule by its text ("rule/Nobody smiles."), since it has no ID and no two are
 * the same. The form's new items have no ID yet, so they aren't among them.
 */
export function savedItems({ characters, locations, props, tracks, documents, rules }: Lists): Map<string, string> {
  const lists = { character: characters, location: locations, prop: props, track: tracks, document: documents };
  const items = new Map<string, string>();
  for (const [kind, list] of Object.entries(lists)) {
    for (const { id, name, extraImages = [] } of list) {
      if (!id) continue;
      items.set(`${kind}/${id}`, name);
      for (const image of extraImages) {
        if (image.id) items.set(`${kind}/${id}/${image.id}`, `${name}'s image "${image.label}"`);
      }
    }
  }
  for (const rule of rules) items.set(`rule/${rule}`, rule);
  return items;
}

type SavedImage = { id: string; image: string | null };
/** A saved project's entries, for the URLs of their images in use. */
type SavedImages = Record<"characters" | "locations" | "props", (SavedImage & { extraImages: SavedImage[] })[]>;

/** The URLs of a saved project's reference images in use, by savedItems' keys; those without one are left out. */
export function savedImages({ characters, locations, props }: SavedImages): Map<string, string> {
  const images = new Map<string, string>();
  for (const [kind, entries] of Object.entries({ character: characters, location: locations, prop: props })) {
    for (const { id, image, extraImages } of entries) {
      if (image) images.set(`${kind}/${id}`, image);
      for (const extra of extraImages) if (extra.image) images.set(`${kind}/${id}/${extra.id}`, extra.image);
    }
  }
  return images;
}

/**
 * The form's input with whether each saved entry and extra image has an image now (images: savedImages of the project).
 * The form itself doesn't hold that, since a job can make one while it's open.
 */
export function withSavedImages(input: ProjectInput, images: ReadonlyMap<string, string>): ProjectInput {
  const marked = (kind: EntryKind) =>
    entriesOf(input, kind).map((entry) => ({
      ...entry,
      hasImage: !!entry.id && images.has(`${kind}/${entry.id}`),
      extraImages: entry.extraImages?.map((extra) => ({
        ...extra,
        hasImage: !!entry.id && !!extra.id && images.has(`${kind}/${entry.id}/${extra.id}`),
      })),
    }));
  return { ...input, characters: marked("character"), locations: marked("location"), props: marked("prop") };
}

/**
 * The form's lists with what its failed saves added (added, by savedItems' keys) as saved: a new item gets the ID of the
 * one the project now has by its name, so saving the form again goes on with that one, and keeps what was made for it
 * since. One that was renamed in the form in between isn't found, and is a new item still. project: the project's lists
 * as they are now.
 */
export function withAdded<T extends Lists>(form: T, project: Lists, added: string[]): T {
  const mine = savedItems(form);
  const idOf = (path: string, name: string, saved: { id?: string; name: string }[]) =>
    saved.find(
      ({ id, name: other }) =>
        added.includes(`${path}/${id}`) && !mine.has(`${path}/${id}`) && nameWords(other) === nameWords(name),
    )?.id;
  const listed = <L extends Listed>(kind: string, items: L[], saved: Listed[]): L[] =>
    items.map((item) => {
      const id = item.id ?? idOf(kind, item.name, saved);
      const images = saved.find((other) => other.id === id)?.extraImages ?? [];
      const extraImages = item.extraImages?.map((image) => ({
        ...image,
        id: image.id ?? idOf(`${kind}/${id}`, image.label, images.map((other) => ({ id: other.id, name: other.label }))),
      }));
      return { ...item, id, ...(extraImages && { extraImages }) };
    });
  return {
    ...form,
    characters: listed("character", form.characters, project.characters),
    locations: listed("location", form.locations, project.locations),
    props: listed("prop", form.props, project.props),
    tracks: listed("track", form.tracks, project.tracks),
    documents: listed("document", form.documents, project.documents),
  };
}

/**
 * What a save deletes, by savedItems' keys: what the form was opened with (openedWith), or its failed saves added, and
 * it no longer has. What else the project has was added since, by a script or in another tab, and stays.
 */
export function removedItems(form: Lists, openedWith: string[], added: string[]): Set<string> {
  const mine = savedItems(form);
  return new Set([...openedWith, ...added].filter((item) => !mine.has(item)));
}

/**
 * The names of what the project has besides what's known (by savedItems' keys) that saving the form keeps: not an image
 * of an entry it deletes (removed). An added entry's own images go unsaid.
 */
export function addedSince(lists: Lists, known: string[], removed: ReadonlySet<string>): string[] {
  const added = new Map([...savedItems(lists)].filter(([item]) => !known.includes(item)));
  const entryOf = (item: string) => item.slice(0, item.lastIndexOf("/"));
  return [...added].filter(([item]) => !added.has(entryOf(item)) && !removed.has(entryOf(item))).map(([, name]) => name);
}

/**
 * The type of the model that speaks a workflow's lines, whose voices speakers choose from (speech, or video when the
 * video says them); null for a workflow without lines.
 */
export function speakingType(workflow: ResolvedWorkflow, rules: ProjectRules): ModelType | null {
  return workflow.speaking_step ? (rules.model_steps[workflow.speaking_step] ?? null) : null;
}

/** Why the chosen video model can't run the workflow (it makes sound with the picture, and the model can't), or null. */
export function pictureSoundProblem(workflow: ResolvedWorkflow, videoModel: Model | undefined): string | null {
  const kinds = (Object.entries(workflow.sounds) as [string, string | null][])
    .filter(([, maker]) => maker === workflow.picture)
    .map(([kind]) => SOUND_NAMES[kind] ?? kind);
  if (!kinds.length || !videoModel || videoModel.supports_sound) return null;
  return `${videoModel.platform}/${videoModel.id} makes no sound, and the ${andList(kinds)} are made with the video; choose a video model that makes sound, or have them made on their own`;
}

const SOUND_NAMES: Record<string, string> = {
  line: "lines",
  effect: "sound effects",
  ambience: "ambience",
  music: "music",
};
