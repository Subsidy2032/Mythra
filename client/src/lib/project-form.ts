// The new-project form's fields, how they travel as FormData to the Server Action, and the checks both
// sides run: the browser before submitting, the action again on what it receives.

export const MAX_IMAGE_BYTES = 10 * 1024 * 1024;
// Below serverActions.bodySizeLimit in next.config.ts, which also counts the form's other fields.
export const MAX_TOTAL_IMAGE_BYTES = 50 * 1024 * 1024;
// Converted to PNG before upload (src/lib/images.ts): reference images are stored as PNG.
export const IMAGE_TYPES = ["image/png", "image/jpeg", "image/webp"];
// Music tracks are sent as they are; the API reads their format and length (server/production/audio.py).
export const MAX_TRACK_BYTES = 30 * 1024 * 1024;
export const MAX_TOTAL_TRACK_BYTES = 60 * 1024 * 1024;
export const AUDIO_EXTENSIONS = [".mp3", ".wav", ".m4a", ".ogg", ".opus", ".flac"];
// Documents go into prompts whole; the API's limits (server/production/models.py).
export const MAX_DOCUMENT_CHARS = 20_000;
export const MAX_TOTAL_DOCUMENT_CHARS = 60_000;
export const DOCUMENT_EXTENSIONS = [".txt", ".md"];
// Offered when the default image and video models list no aspect ratios in common.
export const FALLBACK_ASPECT_RATIOS = ["16:9", "9:16", "1:1"];

export type EntryKind = "character" | "location" | "prop";

export type EntryInput = {
  name: string;
  description: string;
  image: File | null;
  // Props only: a real object (a product, logo or packaging) whose image is uploaded, never generated.
  mustMatch?: boolean;
};

/** A music track of the project's own, such as a jingle, that scenes can use as their music. */
export type TrackInput = {
  name: string;
  description: string;
  file: File | null;
};

/** Text that scripts and suggestions follow, such as a brief or brand guidelines. */
export type DocumentInput = {
  name: string;
  text: string;
};

export type ProjectInput = {
  title: string;
  premise: string;
  style: string;
  aspectRatio: string;
  characters: EntryInput[];
  locations: EntryInput[];
  props: EntryInput[];
  tracks: TrackInput[];
  documents: DocumentInput[];
};

export type SuggestionField = "title" | "premise" | "style" | "name" | "description" | "image";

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
    characters: { name: string; description: string }[];
    locations: { name: string; description: string }[];
    props: { name: string; description: string; must_match: boolean }[];
    documents: { name: string; text: string }[];
  };
  // For a character's, location's or prop's name, description or image.
  entry?: EntryRef;
};

export const ENTRY_LABELS: Record<EntryKind, { one: string; many: string }> = {
  character: { one: "Character", many: "Characters" },
  location: { one: "Location", many: "Locations" },
  prop: { one: "Prop", many: "Props and products" },
};

const KINDS: EntryKind[] = ["character", "location", "prop"];

const entriesOf = (input: ProjectInput, kind: EntryKind) =>
  ({ character: input.characters, location: input.locations, prop: input.props })[kind];

/** The ID the API makes from a name (_slug in server/production/pipeline.py), to find clashes early. */
export function idFromName(name: string, separator: string): string {
  return name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, separator)
    .split(separator)
    .filter(Boolean)
    .join(separator);
}

export function imageError(file: File): string | null {
  if (!IMAGE_TYPES.includes(file.type)) return `${file.name} isn't a PNG, JPEG or WebP image`;
  if (file.size > MAX_IMAGE_BYTES) return `${file.name} is larger than ${MAX_IMAGE_BYTES / 1024 / 1024} MB`;
  return null;
}

export function trackError(file: File): string | null {
  if (!AUDIO_EXTENSIONS.some((extension) => file.name.toLowerCase().endsWith(extension))) {
    return `${file.name} isn't an MP3, WAV, M4A, Ogg or FLAC file`;
  }
  if (file.size > MAX_TRACK_BYTES) return `${file.name} is larger than ${MAX_TRACK_BYTES / 1024 / 1024} MB`;
  return null;
}

/** Finds names that would make the same ID (the API makes IDs from names) within one list. */
function nameClash(label: string, names: string[]): string | null {
  const ids = new Map<string, string>();
  for (const [index, raw] of names.entries()) {
    const name = raw.trim();
    if (!name) return `${label} ${index + 1} needs a name`;
    const id = idFromName(name, "_");
    if (!id) return `${label} ${index + 1}'s name needs at least one Latin letter or digit`;
    const clash = ids.get(id);
    if (clash) return `${label}s "${clash}" and "${name}" are too alike: give them different names`;
    ids.set(id, name);
  }
  return null;
}

/** The first problem with the form, or null when it can be sent. */
export function validateProject(input: ProjectInput): string | null {
  if (!input.title.trim()) return "Give the project a title";
  if (!idFromName(input.title, "-")) return "The title needs at least one Latin letter or digit, to make the project's ID";
  if (!input.premise.trim()) return "Describe the premise";
  if (!/^[1-9][0-9]*:[1-9][0-9]*$/.test(input.aspectRatio)) return "Choose an aspect ratio";

  let totalBytes = 0;
  for (const kind of KINDS) {
    const entries = entriesOf(input, kind);
    const clash = nameClash(ENTRY_LABELS[kind].one, entries.map((entry) => entry.name));
    if (clash) return clash;
    for (const entry of entries) {
      if (entry.mustMatch && !entry.image) {
        return `"${entry.name.trim()}" must match exactly, so it needs an image of the real thing`;
      }
      if (entry.image) {
        const error = imageError(entry.image);
        if (error) return error;
        totalBytes += entry.image.size;
      }
    }
  }
  if (totalBytes > MAX_TOTAL_IMAGE_BYTES) {
    return `The images add up to more than ${MAX_TOTAL_IMAGE_BYTES / 1024 / 1024} MB`;
  }

  const trackClash = nameClash("Track", input.tracks.map((track) => track.name));
  if (trackClash) return trackClash;
  let trackBytes = 0;
  for (const track of input.tracks) {
    if (!track.file) return `Choose the audio file of track "${track.name.trim()}"`;
    const error = trackError(track.file);
    if (error) return error;
    trackBytes += track.file.size;
  }
  if (trackBytes > MAX_TOTAL_TRACK_BYTES) {
    return `The tracks add up to more than ${MAX_TOTAL_TRACK_BYTES / 1024 / 1024} MB`;
  }

  const documentClash = nameClash("Document", input.documents.map((document) => document.name));
  if (documentClash) return documentClash;
  let characters = 0;
  for (const document of input.documents) {
    if (!document.text.trim()) return `Document "${document.name.trim()}" is empty`;
    if (document.text.length > MAX_DOCUMENT_CHARS) {
      return `Document "${document.name.trim()}" is longer than ${MAX_DOCUMENT_CHARS} characters`;
    }
    characters += document.text.length;
  }
  if (characters > MAX_TOTAL_DOCUMENT_CHARS) {
    return `The documents add up to more than ${MAX_TOTAL_DOCUMENT_CHARS} characters`;
  }
  return null;
}

/**
 * Fields: title, premise, style, aspect_ratio; character.<n>.name / .description / .image (and location, and prop
 * with .must_match); track.<n>.name / .description / .file; document.<n>.name / .text.
 */
export function toFormData(input: ProjectInput): FormData {
  const data = new FormData();
  data.set("title", input.title);
  data.set("premise", input.premise);
  data.set("style", input.style);
  data.set("aspect_ratio", input.aspectRatio);
  for (const kind of KINDS) {
    for (const [index, entry] of entriesOf(input, kind).entries()) {
      data.set(`${kind}.${index}.name`, entry.name);
      data.set(`${kind}.${index}.description`, entry.description);
      if (entry.image) data.set(`${kind}.${index}.image`, entry.image);
      if (entry.mustMatch) data.set(`${kind}.${index}.must_match`, "on");
    }
  }
  for (const [index, track] of input.tracks.entries()) {
    data.set(`track.${index}.name`, track.name);
    data.set(`track.${index}.description`, track.description);
    if (track.file) data.set(`track.${index}.file`, track.file);
  }
  for (const [index, document] of input.documents.entries()) {
    data.set(`document.${index}.name`, document.name);
    data.set(`document.${index}.text`, document.text);
  }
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
  // The numbers of a list's items, in order, found by their name fields.
  const indexes = (prefix: string) => {
    const found = new Set<number>();
    for (const key of data.keys()) {
      const match = key.match(new RegExp(`^${prefix}\\.(\\d+)\\.name$`));
      if (match) found.add(Number(match[1]));
    }
    return [...found].sort((a, b) => a - b);
  };
  const entries = (kind: EntryKind): EntryInput[] =>
    indexes(kind).map((index) => ({
      name: text(`${kind}.${index}.name`),
      description: text(`${kind}.${index}.description`),
      image: file(`${kind}.${index}.image`),
      ...(kind === "prop" && { mustMatch: data.get(`${kind}.${index}.must_match`) === "on" }),
    }));
  return {
    title: text("title"),
    premise: text("premise"),
    style: text("style"),
    aspectRatio: text("aspect_ratio"),
    characters: entries("character"),
    locations: entries("location"),
    props: entries("prop"),
    tracks: indexes("track").map((index) => ({
      name: text(`track.${index}.name`),
      description: text(`track.${index}.description`),
      file: file(`track.${index}.file`),
    })),
    documents: indexes("document").map((index) => ({
      name: text(`document.${index}.name`),
      text: text(`document.${index}.text`),
    })),
  };
}

/** The request for a suggestion of a project field, or (with entry) of a character's, location's or prop's field. */
export function suggestionRequest(input: ProjectInput, field: SuggestionField, entry?: EntryRef): SuggestionRequest {
  const text = (entries: EntryInput[]) => entries.map(({ name, description }) => ({ name, description }));
  return {
    field,
    draft: {
      title: input.title,
      premise: input.premise,
      style: input.style,
      aspect_ratio: input.aspectRatio,
      characters: text(input.characters),
      locations: text(input.locations),
      props: input.props.map(({ name, description, mustMatch }) => ({ name, description, must_match: !!mustMatch })),
      documents: input.documents.map(({ name, text }) => ({ name, text })),
    },
    ...(entry && { entry }),
  };
}

/** Ratios both default models can produce, in the video model's order; see FALLBACK_ASPECT_RATIOS. */
export function commonAspectRatios(imageRatios: string[], videoRatios: string[]): string[] {
  const common = videoRatios.filter((ratio) => imageRatios.includes(ratio));
  return common.length ? common : FALLBACK_ASPECT_RATIOS;
}
