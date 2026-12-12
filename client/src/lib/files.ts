import type { SlotRef } from "@/lib/api";
import type { EntryKind } from "@/lib/project-form";

// The URLs the browser loads a project's files from, through the client's /files route
// (src/app/files/[...path]/route.ts), since only the Next server can call the API. A take's number in the URL keeps it
// to that file, so choosing another take changes the URL.

/** The URL of a project file by its path under the API's /projects/{id}/. */
export function fileUrl(projectId: string, ...path: string[]): string {
  return `/files/${[projectId, ...path].map(encodeURIComponent).join("/")}`;
}

/** A query string of the values given, such as "?shot=shot_01&take=2"; empty without any. */
export function query(values: Record<string, string | number | null | undefined>): string {
  const given = Object.entries(values).filter((entry): entry is [string, string | number] => entry[1] != null);
  return given.length ? `?${new URLSearchParams(given.map(([name, value]) => [name, String(value)]))}` : "";
}

/**
 * The URL of a take of an entry's reference image: its main one, or with image, an extra one. Without take, the one
 * in use.
 */
export function referenceUrl(
  projectId: string,
  kind: EntryKind,
  entryId: string,
  take: number | null,
  image?: string | null,
): string {
  return fileUrl(projectId, "assets", kind, entryId, "file") + query({ image, take });
}

/**
 * The URL of a project's graphic. Its content hash is in the URL (and dropped by the /files route), so a replaced
 * image is loaded again.
 */
export function graphicUrl(projectId: string, graphic: { id: string; content_hash: string }): string {
  return fileUrl(projectId, "graphics", graphic.id, "file") + query({ v: graphic.content_hash.slice(0, 12) });
}

/** How a take's file is fetched: saved rather than shown (download), and captions as SubRip (format "srt"). */
export type TakeFileOptions = { download?: boolean; format?: "srt" };

/**
 * The URL of a take of a scene's output (the scene's, a shot's or a sound effect's), or with scene null, of the
 * project's own (the whole film's). Without take, the one in use.
 */
export function takeUrl(
  projectId: string,
  { scene, step, shot, effect }: SlotRef,
  take: number | null,
  { download, format }: TakeFileOptions = {},
): string {
  const slot = scene === null ? ["slots", step] : ["scenes", String(scene), "slots", step];
  return fileUrl(projectId, ...slot, "file") + query({ shot, effect, take, download: download ? "true" : null, format });
}
