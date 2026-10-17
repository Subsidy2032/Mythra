// The new-project form's fields, how they travel as FormData to the Server Action, and the checks both
// sides run: the browser before submitting, the action again on what it receives.

export const MAX_IMAGE_BYTES = 10 * 1024 * 1024;
// Below serverActions.bodySizeLimit in next.config.ts, which also counts the form's other fields.
export const MAX_TOTAL_IMAGE_BYTES = 50 * 1024 * 1024;
// Converted to PNG before upload (src/lib/images.ts): reference images are stored as PNG.
export const IMAGE_TYPES = ["image/png", "image/jpeg", "image/webp"];
// Offered when the default image and video models list no aspect ratios in common.
export const FALLBACK_ASPECT_RATIOS = ["16:9", "9:16", "1:1"];

export type EntryKind = "character" | "location";

export type EntryInput = {
  name: string;
  description: string;
  image: File | null;
};

export type ProjectInput = {
  title: string;
  premise: string;
  style: string;
  aspectRatio: string;
  characters: EntryInput[];
  locations: EntryInput[];
};

export type SuggestionField = "title" | "premise" | "style" | "name" | "description" | "image";

/** A character or location by its place in the form, since it has no ID before the project is created. */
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
  };
  // For a character's or location's name, description or image.
  entry?: EntryRef;
};

export const ENTRY_LABELS: Record<EntryKind, { one: string; many: string }> = {
  character: { one: "Character", many: "Characters" },
  location: { one: "Location", many: "Locations" },
};

const KINDS: EntryKind[] = ["character", "location"];

const entriesOf = (input: ProjectInput, kind: EntryKind) =>
  kind === "character" ? input.characters : input.locations;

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

/** The first problem with the form, or null when it can be sent. */
export function validateProject(input: ProjectInput): string | null {
  if (!input.title.trim()) return "Give the project a title";
  if (!idFromName(input.title, "-")) return "The title needs at least one Latin letter or digit, to make the project's ID";
  if (!input.premise.trim()) return "Describe the premise";
  if (!/^[1-9][0-9]*:[1-9][0-9]*$/.test(input.aspectRatio)) return "Choose an aspect ratio";

  let totalBytes = 0;
  for (const kind of KINDS) {
    const label = ENTRY_LABELS[kind].one;
    const ids = new Map<string, string>();
    for (const [index, entry] of entriesOf(input, kind).entries()) {
      const name = entry.name.trim();
      if (!name) return `${label} ${index + 1} needs a name`;
      const id = idFromName(name, "_");
      if (!id) return `${label} ${index + 1}'s name needs at least one Latin letter or digit`;
      const clash = ids.get(id);
      if (clash) return `${label}s "${clash}" and "${name}" are too alike: give them different names`;
      ids.set(id, name);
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
  return null;
}

/** Fields: title, premise, style, aspect_ratio, and character.<n>.name / .description / .image (and location). */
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
    }
  }
  return data;
}

/** The input toFormData sent; entries keep their order. */
export function fromFormData(data: FormData): ProjectInput {
  const text = (name: string) => {
    const value = data.get(name);
    return typeof value === "string" ? value : "";
  };
  const entries = (kind: EntryKind): EntryInput[] => {
    const indexes = new Set<number>();
    for (const key of data.keys()) {
      const match = key.match(new RegExp(`^${kind}\\.(\\d+)\\.name$`));
      if (match) indexes.add(Number(match[1]));
    }
    return [...indexes]
      .sort((a, b) => a - b)
      .map((index) => {
        const image = data.get(`${kind}.${index}.image`);
        return {
          name: text(`${kind}.${index}.name`),
          description: text(`${kind}.${index}.description`),
          // A file input left empty sends a nameless, empty file.
          image: image instanceof File && image.size > 0 ? image : null,
        };
      });
  };
  return {
    title: text("title"),
    premise: text("premise"),
    style: text("style"),
    aspectRatio: text("aspect_ratio"),
    characters: entries("character"),
    locations: entries("location"),
  };
}

/** The request for a suggestion of a project field, or (with entry) of a character's or location's field. */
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
    },
    ...(entry && { entry }),
  };
}

/** Ratios both default models can produce, in the video model's order; see FALLBACK_ASPECT_RATIOS. */
export function commonAspectRatios(imageRatios: string[], videoRatios: string[]): string[] {
  const common = videoRatios.filter((ratio) => imageRatios.includes(ratio));
  return common.length ? common : FALLBACK_ASPECT_RATIOS;
}
