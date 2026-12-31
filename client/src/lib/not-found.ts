import "server-only";

import { notFound } from "next/navigation";

import { ApiError } from "@/lib/api";

// When a page's address names a project or a scene that isn't there, the page is the not-found page. A scene's pages
// read its number from the address here, and a page's reads of the API end with one of the two below as their .catch:
// any other failure is thrown on, for the error page.

/** The scene's number as its page's address gives it ([n]): the not-found page unless it's a whole number from 1. */
export function sceneNumberOf(n: string): number {
  const number = Number(n);
  if (!Number.isInteger(number) || number < 1) notFound();
  return number;
}

/** The not-found page when the API says there's no such project or scene (404). */
export function unlessMissing(error: unknown): never {
  if (error instanceof ApiError && error.status === 404) notFound();
  throw error;
}

/**
 * For a scene's own reads, which give the API nothing to check but the address's project and scene (no query, no body;
 * the read of the script's takes names its step too, a fixed word the API takes as any text): the not-found page as
 * well when the API refuses the request (422). All it can refuse of such a read is the scene's number, one no scene
 * can have: past the largest the API takes, which it knows and the client doesn't. A 422 from any other read is about
 * something the page itself sent, so those don't end with this.
 */
export function unlessNoSuchScene(error: unknown): never {
  if (error instanceof ApiError && error.status === 422) notFound();
  return unlessMissing(error);
}
