import "server-only";

import type { EntryKind, ModelType, SuggestionField, SuggestionRequest, TrackKind } from "@/lib/project-form";

// The Mythra API (server/api). Called from the Next server only; the browser never talks to it.
const API_URL = process.env.MYTHRA_API_URL ?? "http://127.0.0.1:8000";

export type User = {
  id: number;
  username: string;
  must_change_password: boolean;
};

export type Login = {
  token: string;
  user: User;
};

/** A project as GET /projects lists it, newest first. */
export type ProjectSummary = {
  id: string;
  title: string;
  premise: string;
  aspect_ratio: string;
  // ISO 8601.
  created_at: string;
};

/** A character, location or prop in the project's bible. */
export type BibleEntry = {
  id: string;
  name: string;
  description: string;
  extra_images: ExtraImage[];
  // Props only.
  must_match?: boolean;
  // Characters only: their voice by speech platform, and the recording one was cloned from, if any.
  voices?: Record<string, string>;
  voice_sample?: object | null;
};

/** What a model choice refers to, as the API takes and returns it. */
export type ApiModelChoice = { platform: string; model_id: string };

/** A project with its bible, as GET /projects/{id} returns it (only what the client uses). */
export type Project = {
  id: string;
  title: string;
  premise: string;
  style: string;
  aspect_ratio: string;
  characters: BibleEntry[];
  locations: BibleEntry[];
  props: BibleEntry[];
  tracks: Track[];
  documents: Document[];
  // The narrator's voice by speech platform, and the recording one was cloned from, if any.
  narrator_voices: Record<string, string>;
  narrator_voice_sample: object | null;
  // The model each step uses, by step (see ProjectRules.model_steps).
  model_choices: Record<string, ApiModelChoice>;
  // Counts the project's saves.
  version: number;
};

/**
 * Something of the project the scenes' scripts use, with the scenes whose script uses it: a character, location or
 * prop (with image, one of its extra images), or a track, used as_kind. Deleting it makes those scripts stale.
 */
export type ScriptUse = {
  kind: EntryKind | "track";
  id: string;
  image: string | null;
  as_kind: TrackKind | null;
  scenes: number[];
};

/** One reference image's takes; selected is the take in use, if there's one. */
export type AssetSlot = { takes: { number: number }[]; selected: number | null };

export type Track = {
  id: string;
  name: string;
  description: string;
  kind: TrackKind;
  // The character, location or prop it belongs to; null for the whole project.
  owner: { kind: EntryKind; id: string } | null;
  duration_seconds: number;
};

export type Document = {
  id: string;
  name: string;
  text: string;
};

export type Model = {
  platform: string;
  id: string;
  type: string;
  aspect_ratios: string[];
  // Speech models: whether a voice can be cloned from a recording.
  supports_voice_cloning: boolean;
  // Whether the model takes a seed, which makes a result repeatable.
  supports_seed: boolean;
  // Music and sound models: the longest audio they make, in seconds; 0 when it isn't known.
  max_seconds: number;
  is_default: boolean;
  // Speech models: the voice speakers without one get on the model's platform; null means each needs one.
  default_voice: string | null;
};

/** A kind of track a project can have, as the step that makes it describes it. */
export type TrackKindRule = {
  kind: TrackKind;
  // Such as "Sound effect", and in a sentence, "a sound effect".
  label: string;
  phrase: string;
  // The type of the model that makes its audio.
  model_type: ModelType;
  // How long a new track's generated audio is until changed, in seconds.
  default_seconds: number;
  // A track of the kind a project could have, shown in empty fields.
  example_name: string;
  example_description: string;
};

/** What a project can hold, for the form to check before sending it; the API checks everything again. */
export type ProjectRules = {
  max_seed: number;
  max_document_chars: number;
  max_total_document_chars: number;
  max_track_bytes: number;
  max_voice_sample_bytes: number;
  // The extensions of the audio formats tracks and voice recordings can be in, such as ".mp3".
  audio_extensions: string[];
  // A model is chosen for each type, for every step of that type.
  model_types: ModelType[];
  // The type of model each step that uses one takes, by step; a project's models are changed per step.
  model_steps: Record<string, ModelType>;
  track_kinds: TrackKindRule[];
};

/** A voice cloned from a recording, now the speaker's voice on platform. */
export type ClonedVoice = {
  platform: string;
  voice_id: string;
  duration_seconds: number;
};

/** A voice a speech model offers; voice IDs are stored per platform. */
export type Voice = {
  id: string;
  name: string;
  description: string;
  // A short recording of the voice, when the provider has one.
  sample_url: string | null;
  // The platform's default voice, used for speakers who have none set.
  is_default: boolean;
};

/** A short line spoken in a voice, to hear it before choosing it: an MP3 file, base64-encoded. */
export type VoiceSample = {
  audio_base64: string;
  duration_seconds: number;
};

/** A voice a suggestion chose, without listing every voice. */
export type SuggestedVoice = Omit<Voice, "is_default">;

/**
 * Text for a text field (a voice's ID for a voice, with the voice), a base64-encoded image file (in the image model's
 * format) for an image, or a base64-encoded audio file for a track's audio, with its format (as an extension).
 */
export type Suggestion = {
  field: SuggestionField;
  text: string | null;
  image_base64: string | null;
  voice?: SuggestedVoice | null;
  audio_base64?: string | null;
  audio_extension?: string | null;
  // The seed the model was given, if it takes one.
  seed?: number | null;
};

/** An error response from the API, with its `detail` message. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

async function request<T>(
  path: string,
  { method = "GET", token, body }: { method?: string; token?: string; body?: unknown } = {},
): Promise<T> {
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  // FormData sets its own multipart Content-Type, with the boundary.
  const multipart = body instanceof FormData;
  if (body !== undefined && !multipart) headers["Content-Type"] = "application/json";
  const response = await fetch(`${API_URL}${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : multipart ? body : JSON.stringify(body),
    cache: "no-store",
  });
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    // Validation errors (422) have a list as detail; the others a message.
    const detail = typeof error?.detail === "string" ? error.detail : response.statusText;
    throw new ApiError(response.status, detail);
  }
  return response.status === 204 ? (undefined as T) : response.json();
}

export function login(username: string, password: string): Promise<Login> {
  return request("/auth/login", { method: "POST", body: { username, password } });
}

export function me(token: string): Promise<User> {
  return request("/auth/me", { token });
}

export function changePassword(token: string, currentPassword: string, newPassword: string): Promise<User> {
  return request("/auth/password", {
    method: "POST",
    token,
    body: { current_password: currentPassword, new_password: newPassword },
  });
}

export function createProject(
  token: string,
  project: {
    title: string;
    premise: string;
    style: string;
    aspect_ratio: string;
    // The model every step of a type uses, by type; the others use the default model of their type.
    models: Record<string, ApiModelChoice>;
  },
): Promise<Project> {
  return request("/projects", { method: "POST", token, body: project });
}

export function deleteProject(token: string, projectId: string): Promise<void> {
  return request(`/projects/${encodeURIComponent(projectId)}`, { method: "DELETE", token });
}

export function listProjects(token: string): Promise<ProjectSummary[]> {
  return request("/projects", { token });
}

export function getProject(token: string, projectId: string): Promise<Project> {
  return request(`/projects/${encodeURIComponent(projectId)}`, { token });
}

export function getScriptUses(token: string, projectId: string): Promise<ScriptUse[]> {
  return request(`/projects/${encodeURIComponent(projectId)}/script-uses`, { token });
}

/** Changes the fields given; the others stay. */
export function updateProject(
  token: string,
  projectId: string,
  fields: Partial<{ title: string; premise: string; style: string; aspect_ratio: string }>,
): Promise<Project> {
  return request(`/projects/${encodeURIComponent(projectId)}`, { method: "PATCH", token, body: fields });
}

/** Sets the model one step uses. */
export function setStepModel(token: string, projectId: string, step: string, model: ApiModelChoice): Promise<void> {
  const path = `/projects/${encodeURIComponent(projectId)}/models/${encodeURIComponent(step)}`;
  return request(path, { method: "PUT", token, body: model });
}

/** Changes the fields given of a character, location or prop; must_match is for props only. */
export function updateBibleEntry(
  token: string,
  projectId: string,
  kind: EntryKind,
  entryId: string,
  fields: Partial<{ name: string; description: string; must_match: boolean }>,
): Promise<BibleEntry> {
  const path = `/projects/${encodeURIComponent(projectId)}/${kind}s/${encodeURIComponent(entryId)}`;
  return request(path, { method: "PATCH", token, body: fields });
}

/**
 * Deletes a character, location or prop with its reference images (and a character's voice recording); its tracks
 * become the whole project's. Scenes that show it go stale until their script is redone.
 */
export function deleteBibleEntry(token: string, projectId: string, kind: EntryKind, entryId: string): Promise<void> {
  const path = `/projects/${encodeURIComponent(projectId)}/${kind}s/${encodeURIComponent(entryId)}`;
  return request(path, { method: "DELETE", token });
}

const assetPath = (projectId: string, kind: EntryKind, assetId: string) =>
  `/projects/${encodeURIComponent(projectId)}/assets/${kind}/${encodeURIComponent(assetId)}`;

/** The takes of an entry's reference image: its main one, or with image, an extra one. */
export async function getAssetSlot(
  token: string,
  projectId: string,
  kind: EntryKind,
  assetId: string,
  image?: string,
): Promise<AssetSlot> {
  const path = assetPath(projectId, kind, assetId);
  const asset = await request<{ slot: AssetSlot }>(image ? `${path}?image=${encodeURIComponent(image)}` : path, { token });
  return asset.slot;
}

/** Relabels one of an entry's extra images; its ID stays. */
export function updateExtraImage(
  token: string,
  projectId: string,
  kind: EntryKind,
  assetId: string,
  imageId: string,
  label: string,
): Promise<ExtraImage> {
  const path = `${assetPath(projectId, kind, assetId)}/images/${encodeURIComponent(imageId)}`;
  return request(path, { method: "PATCH", token, body: { label } });
}

/** Deletes one of an entry's extra images with its takes; shots that chose it show the main image instead. */
export function deleteExtraImage(
  token: string,
  projectId: string,
  kind: EntryKind,
  assetId: string,
  imageId: string,
): Promise<void> {
  const path = `${assetPath(projectId, kind, assetId)}/images/${encodeURIComponent(imageId)}`;
  return request(path, { method: "DELETE", token });
}

/** Changes a track's name, description, kind or owner (null: the whole project's). */
export function updateTrack(
  token: string,
  projectId: string,
  trackId: string,
  fields: Partial<{
    name: string;
    description: string;
    kind: TrackKind;
    owner: { kind: EntryKind; id: string } | null;
  }>,
): Promise<Track> {
  const path = `/projects/${encodeURIComponent(projectId)}/tracks/${encodeURIComponent(trackId)}`;
  return request(path, { method: "PATCH", token, body: fields });
}

/** Gives a track other audio, keeping its ID; the API reads its format and length. */
export function replaceTrackFile(
  token: string,
  projectId: string,
  trackId: string,
  file: Blob,
  fileName: string,
): Promise<Track> {
  const body = new FormData();
  body.set("file", file, fileName);
  const path = `/projects/${encodeURIComponent(projectId)}/tracks/${encodeURIComponent(trackId)}/file`;
  return request(path, { method: "PUT", token, body });
}

/** Deletes a track and its file; scenes that use it keep their copy. */
export function deleteTrack(token: string, projectId: string, trackId: string): Promise<void> {
  const path = `/projects/${encodeURIComponent(projectId)}/tracks/${encodeURIComponent(trackId)}`;
  return request(path, { method: "DELETE", token });
}

export function updateDocument(
  token: string,
  projectId: string,
  documentId: string,
  fields: Partial<{ name: string; text: string }>,
): Promise<Document> {
  const path = `/projects/${encodeURIComponent(projectId)}/documents/${encodeURIComponent(documentId)}`;
  return request(path, { method: "PATCH", token, body: fields });
}

export function deleteDocument(token: string, projectId: string, documentId: string): Promise<void> {
  const path = `/projects/${encodeURIComponent(projectId)}/documents/${encodeURIComponent(documentId)}`;
  return request(path, { method: "DELETE", token });
}

/**
 * A file of a project as the API serves it (a reference image's take, a track, a voice recording), by its path under
 * /projects/, for the browser to load through the client: the API's response as it is, errors included. range: the
 * browser's Range header, so audio can be played from any point.
 */
export function fetchProjectFile(token: string, path: string, range: string | null): Promise<Response> {
  const headers: Record<string, string> = { Authorization: `Bearer ${token}` };
  if (range) headers.Range = range;
  return fetch(`${API_URL}/projects/${path}`, { headers, cache: "no-store" });
}

/** must_match is for props only: a real object whose reference image is uploaded, never generated. */
export function addBibleEntry(
  token: string,
  projectId: string,
  kind: EntryKind,
  entry: { name: string; description: string; must_match?: boolean },
): Promise<BibleEntry> {
  return request(`/projects/${encodeURIComponent(projectId)}/${kind}s`, { method: "POST", token, body: entry });
}

/** Adds the image as a new take of an entry's reference image: its main one, or with image, an extra one. */
export function uploadReferenceImage(
  token: string,
  projectId: string,
  kind: EntryKind,
  assetId: string,
  png: Uint8Array,
  image?: string,
): Promise<unknown> {
  const body = new FormData();
  body.set("file", new Blob([png as Uint8Array<ArrayBuffer>], { type: "image/png" }), `${assetId}.png`);
  const path = `${assetPath(projectId, kind, assetId)}/takes`;
  return request(image ? `${path}?image=${encodeURIComponent(image)}` : path, { method: "POST", token, body });
}

/** A reference image besides an entry's main one; its ID is made from its label. */
export type ExtraImage = { id: string; label: string };

/** Adds a reference image besides the entry's main one, labelled with what it shows; its takes come next. */
export function addExtraImage(
  token: string,
  projectId: string,
  kind: EntryKind,
  assetId: string,
  label: string,
): Promise<ExtraImage> {
  const path = `${assetPath(projectId, kind, assetId)}/images`;
  return request(path, { method: "POST", token, body: { label } });
}

/** Adds music, a sound effect or ambience of the project's own; the API reads its format and length. */
export function uploadTrack(
  token: string,
  projectId: string,
  track: { name: string; description: string; kind: TrackKind; owner: { kind: EntryKind; id: string } | null },
  file: Blob,
  fileName: string,
): Promise<Track> {
  const body = new FormData();
  body.set("name", track.name);
  body.set("description", track.description);
  body.set("kind", track.kind);
  if (track.owner) {
    body.set("owner_kind", track.owner.kind);
    body.set("owner_id", track.owner.id);
  }
  body.set("file", file, fileName);
  return request(`/projects/${encodeURIComponent(projectId)}/tracks`, { method: "POST", token, body });
}

export function addDocument(
  token: string,
  projectId: string,
  document: { name: string; text: string },
): Promise<Document> {
  return request(`/projects/${encodeURIComponent(projectId)}/documents`, { method: "POST", token, body: document });
}

/** Sets a character's voice on a speech platform. */
export function setCharacterVoice(
  token: string,
  projectId: string,
  characterId: string,
  platform: string,
  voiceId: string,
): Promise<void> {
  const path = `/projects/${encodeURIComponent(projectId)}/characters/${encodeURIComponent(characterId)}/voices`;
  return request(`${path}/${encodeURIComponent(platform)}`, { method: "PUT", token, body: { voice_id: voiceId } });
}

/** Sets the narrator's voice on a speech platform. */
export function setNarratorVoice(token: string, projectId: string, platform: string, voiceId: string): Promise<void> {
  const path = `/projects/${encodeURIComponent(projectId)}/narrator/voices/${encodeURIComponent(platform)}`;
  return request(path, { method: "PUT", token, body: { voice_id: voiceId } });
}

/**
 * Clones a character's (or, with null, the narrator's) voice from a recording, with the project's speech model; the
 * new voice becomes theirs. consent: the user confirmed they have the speaker's permission.
 */
export function cloneVoice(
  token: string,
  projectId: string,
  characterId: string | null,
  recording: Blob,
  fileName: string,
  consent: boolean,
): Promise<ClonedVoice> {
  const body = new FormData();
  body.set("file", recording, fileName);
  body.set("consent", String(consent));
  const speaker = characterId === null ? "narrator" : `characters/${encodeURIComponent(characterId)}`;
  return request(`/projects/${encodeURIComponent(projectId)}/${speaker}/voice-sample`, { method: "PUT", token, body });
}

export function getProjectRules(token: string): Promise<ProjectRules> {
  return request("/project-rules", { token });
}

/** Models that can run, of one type or of every type. */
export function listModels(token: string, type?: string): Promise<Model[]> {
  return request(type ? `/models?type=${encodeURIComponent(type)}` : "/models", { token });
}

/** The voices a speech model offers. */
export function listVoices(token: string, platform: string, modelId: string): Promise<Voice[]> {
  return request(`/models/${encodeURIComponent(platform)}/${encodeURIComponent(modelId)}/voices`, { token });
}

/** A short line spoken in one of a speech model's voices; it runs the model. */
export function speakVoiceSample(token: string, platform: string, modelId: string, voiceId: string): Promise<VoiceSample> {
  const path = `/models/${encodeURIComponent(platform)}/${encodeURIComponent(modelId)}/voices/${encodeURIComponent(voiceId)}/sample`;
  return request(path, { method: "POST", token });
}

/** Asks the model for a value for one field of a project being created or edited; the API saves nothing. */
export function suggest(token: string, suggestion: SuggestionRequest): Promise<Suggestion> {
  return request("/suggestions", { method: "POST", token, body: suggestion });
}
