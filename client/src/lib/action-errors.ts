import "server-only";

import { redirect } from "next/navigation";

import { ApiError, type Job } from "@/lib/api";
import { InvalidImageError, toPng } from "@/lib/images";
import { refusalOf, type Refusal } from "@/lib/live-jobs";
import { getSessionToken } from "@/lib/session";

// What the Server Actions share besides the actions themselves, which a "use server" file can only export.

/** What an action that changes something returns: nothing when it did, or why it couldn't. */
export type SaveState = { error: string } | undefined;

/**
 * What a long form's saving action returns: nothing when it went home, or why it couldn't save, or where the person has
 * to go before the API takes their session again (refusal), which the form says rather than going there (useFormSave).
 */
export type FormSaveState = { error?: string; refusal?: Refusal } | undefined;

/**
 * What saving the edit form returns when it couldn't (see FormSaveState): with what it added before it failed, and what the
 * form's failed saves before it did, as savedItems (src/lib/project-form.ts) names it. The form doesn't have those as
 * saved; it gives them back with its next save, which goes on with them.
 */
export type ProjectSaveState = { error?: string; refusal?: Refusal; added?: string[] } | undefined;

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
 * What to tell the person of an answer the API gave in words: what it refused, as it says it, what the page sent that
 * it can't take (422), in the client's words, or a provider that couldn't make something (502 with a kind), as the API
 * words it. Null for anything else: a failure of the API itself (another 5xx, an answer no action expects, no answer
 * at all), whose text isn't for the person, and a session it refuses, which errorState acts on, or the jobs bar.
 */
export function messageFor(error: unknown): string | null {
  if (!(error instanceof ApiError)) return null;
  // Refused, gone (such as a scene deleted elsewhere), busy or out of date: the API says which.
  if ([400, 404, 409].includes(error.status)) return error.message;
  if (error.status === 422) return refusedMessage(error);
  if (error.status === 502 && error.info.kind) return error.message;
  return null;
}

/**
 * The message to show for an API error; sends the user to log in again when their session ended. A provider that
 * couldn't make something (502 with a kind) is told as the API words it; another 5xx goes to the error page.
 */
export function errorState(error: unknown): { error: string } {
  if (error instanceof ApiError) {
    if (error.status === 401) redirect("/login");
    if (error.status === 403) redirect("/change-password");
  }
  const message = messageFor(error);
  if (message === null) throw error;
  return { error: message };
}

/**
 * What a form's save that failed returns. Unlike errorState it never leads away, to the login page or the error page,
 * which would lose what's filled in: the form says it all. A failure that isn't for the person goes to the log.
 */
export function saveError(error: unknown): { error: string } | { refusal: Refusal } {
  const refusal = error instanceof ApiError ? refusalOf(error.status) : null;
  if (refusal) return { refusal };
  const message = messageFor(error);
  if (message !== null) return { error: message };
  console.error(error);
  return { error: "Something went wrong in Mythra, so this may not be saved. Try again in a moment." };
}

/** What a form's save returns when its workflow can't be worked out: one the API doesn't have is for the person to choose. */
export function workflowError(error: unknown): ReturnType<typeof saveError> {
  const unknown = error instanceof ApiError && [400, 404, 422].includes(error.status);
  return unknown ? { error: "Choose a workflow" } : saveError(error);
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
 * What the API says of something changed by hand that isn't saved yet, where the person has to go first when it refuses
 * their session, or null when it can't be found out for another reason. It's asked in the background and only says what
 * saving does, so it never leads away from the page, which would lose what isn't saved.
 */
export async function checked<T>(call: (token: string) => Promise<T>): Promise<T | { refusal: Refusal } | null> {
  const token = await getSessionToken();
  if (!token) return { refusal: "/login" };
  try {
    return await call(token);
  } catch (error) {
    const refusal = error instanceof ApiError ? refusalOf(error.status) : null;
    return refusal && { refusal };
  }
}

/** What keeps something changed by hand from being saved: it's away for now, as a set that's turned off, or it's gone. */
export type Gone = "away" | "missing";

/**
 * Whether what's changed by hand on a page is still there (read), before the page is loaded again under what isn't
 * saved: what it leads elsewhere for would lose that. gone: null when it's there; away when there's none in use, missing
 * when the API doesn't know it, or the project has none of its kind. Otherwise as checked says.
 */
export async function stillThere(
  read: (token: string) => Promise<unknown>,
): Promise<{ gone: Gone | null } | { refusal: Refusal } | null> {
  return checked(async (token) => {
    try {
      return { gone: (await read(token)) === null ? ("away" as const) : null };
    } catch (error) {
      if (error instanceof ApiError && (error.status === 404 || error.status === 400)) return { gone: "missing" as const };
      throw error;
    }
  });
}

/**
 * Saves something changed by hand, as an action's result: nothing, or why it failed. A session the API refuses is said
 * rather than followed to the login page, which would lose what isn't saved.
 */
export async function savedByHand(call: (token: string) => Promise<unknown>): Promise<FormSaveState> {
  const token = await getSessionToken();
  if (!token) return { refusal: "/login" };
  try {
    await call(token);
  } catch (error) {
    return saveError(error);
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
