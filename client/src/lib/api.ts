import "server-only";

import type { EntryKind, SuggestionField, SuggestionRequest } from "@/lib/project-form";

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

export type Project = {
  id: string;
  title: string;
  premise: string;
  style: string;
  aspect_ratio: string;
};

/** A character, location or prop in the project's bible. */
export type BibleEntry = {
  id: string;
  name: string;
  description: string;
};

export type Track = {
  id: string;
  name: string;
  description: string;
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
  is_default: boolean;
};

/** Text for a text field, or a base64-encoded image file (in the image model's format) for an image. */
export type Suggestion = {
  field: SuggestionField;
  text: string | null;
  image_base64: string | null;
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
  project: { title: string; premise: string; style: string; aspect_ratio: string },
): Promise<Project> {
  return request("/projects", { method: "POST", token, body: project });
}

export function deleteProject(token: string, projectId: string): Promise<void> {
  return request(`/projects/${encodeURIComponent(projectId)}`, { method: "DELETE", token });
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

/** Adds the image as a new take of the character's or location's reference image. */
export function uploadReferenceImage(
  token: string,
  projectId: string,
  kind: EntryKind,
  assetId: string,
  png: Uint8Array,
): Promise<unknown> {
  const body = new FormData();
  body.set("file", new Blob([png as Uint8Array<ArrayBuffer>], { type: "image/png" }), `${assetId}.png`);
  const path = `/projects/${encodeURIComponent(projectId)}/assets/${kind}/${encodeURIComponent(assetId)}/takes`;
  return request(path, { method: "POST", token, body });
}

/** Adds a music track of the project's own; the API reads its format and length. */
export function uploadTrack(
  token: string,
  projectId: string,
  track: { name: string; description: string },
  file: Blob,
  fileName: string,
): Promise<Track> {
  const body = new FormData();
  body.set("name", track.name);
  body.set("description", track.description);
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

/** Models that can run, of one type. */
export function listModels(token: string, type: string): Promise<Model[]> {
  return request(`/models?type=${encodeURIComponent(type)}`, { token });
}

/** Asks the model for a value for one field of a project being created or edited; the API saves nothing. */
export function suggest(token: string, suggestion: SuggestionRequest): Promise<Suggestion> {
  return request("/suggestions", { method: "POST", token, body: suggestion });
}
