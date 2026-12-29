import "server-only";

import { redirect } from "next/navigation";

import { ApiError, type Job } from "@/lib/api";
import { InvalidImageError, toPng } from "@/lib/images";
import { getSessionToken } from "@/lib/session";

// What the Server Actions share besides the actions themselves, which a "use server" file can only export.

/** What a form's saving action returns: nothing when it went home, or why it couldn't save. */
export type SaveState = { error: string } | undefined;

/**
 * What an action the page runs returns (useRun, in the project's use-run.ts): why it failed, if it did, and the jobs
 * it queued, by ID, for the page to follow. One that queues several can have queued some before it failed.
 */
export type ActionState = { error?: string; queued?: number[] } | undefined;

export type ExtraPng = { label: string; description: string; png: Uint8Array | null };

/** The image as PNG, null without one, or undefined when it can't be read. */
export async function readablePng(image: File | null): Promise<Uint8Array | null | undefined> {
  if (!image) return null;
  try {
    return await toPng(image);
  } catch (error) {
    if (!(error instanceof InvalidImageError)) throw error;
    return undefined;
  }
}

/** What to say when the API refuses what a page sent (422), which the page checks first, so isn't the user's doing. */
export function refusedMessage(error: ApiError): string {
  if (error.info.outdated) {
    return "Mythra has been updated since this page was opened, so it can't save from it. Reload the page and try again.";
  }
  const ref = error.info.ref ? ` (ref ${error.info.ref})` : "";
  return `Mythra couldn't take what this page sent${ref}. This is a problem in Mythra, not in what you entered.`;
}

/**
 * The message to show for an API error; sends the user to log in again when their session ended. A provider that
 * couldn't make something (502 with a kind) is told as the API words it; another 5xx goes to the error page.
 */
export function errorState(error: unknown): { error: string } {
  if (error instanceof ApiError) {
    if (error.status === 401) redirect("/login");
    if (error.status === 403) redirect("/change-password");
    // Refused, gone (such as a scene deleted elsewhere), busy or out of date: the API says which.
    if ([400, 404, 409].includes(error.status)) return { error: error.message };
    if (error.status === 422) return { error: refusedMessage(error) };
    if (error.status === 502 && error.info.kind) return { error: error.message };
  }
  throw error;
}

/** Runs the call with the session's token, as an action's result: nothing, or why it failed. */
export async function act(call: (token: string) => Promise<unknown>): Promise<SaveState> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  try {
    await call(token);
  } catch (error) {
    return errorState(error);
  }
}

/**
 * Makes the calls, which each queue a job, one after another, with the session's token. An action that queues jobs
 * goes through this rather than act, which drops them, so one that fails at once would never be told.
 */
export async function queueJobs(calls: ((token: string) => Promise<Job>)[]): Promise<ActionState> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  const queued: number[] = [];
  try {
    for (const call of calls) queued.push((await call(token)).id);
  } catch (error) {
    return { ...errorState(error), queued };
  }
  return { queued };
}
