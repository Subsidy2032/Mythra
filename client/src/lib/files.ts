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

/**
 * What a view's URL says it's a view of, so it changes when that does: the place, whose stagings count their takes for
 * themselves, the take in use of its set (set), since a staging that still fits stays when its set changes, and the
 * staging's own. The browser shows what it has for an address it has seen.
 */
export function viewVersion(location: string, set: number | null | undefined, staging: number | null): string {
  return [location, set, staging].filter((part) => part != null).join("-");
}

/**
 * The URL of a staged shot's view: its location's set from its camera, with its characters as plain figures where the
 * staging places them. version (see viewVersion) changes the URL when what's seen does; the /files route drops it. size: how long
 * the picture's longer side is, in pixels, where it's shown small.
 */
export function shotViewUrl(
  projectId: string,
  scene: number,
  shot: string,
  version: string | number | null,
  { size }: { size?: number } = {},
): string {
  return fileUrl(projectId, "scenes", String(scene), "shots", shot, "view") + query({ size, v: version });
}

/**
 * The URL of a location's set seen from above, with a scene's staging as it starts when scene is given; or with image
 * (a reference image's ID, "main" for the main one), from where that image's camera stood. size: how long the picture's
 * longer side is, in pixels, where it's shown small. version (the take in use of the set, with the staging's when
 * it's shown, see viewVersion, or with image, that image's) changes the URL when what's seen does; the /files route
 * drops it.
 */
export function setViewUrl(
  projectId: string,
  location: string,
  scene: number | null,
  version: number | string | null,
  { image, size }: { image?: string; size?: number } = {},
): string {
  return fileUrl(projectId, "locations", location, "set", "view") + query({ scene, image, size, v: version });
}
