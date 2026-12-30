"use server";

import { redirect } from "next/navigation";

import { errorState, messageFor, queueJobs, readablePng, type ActionState, type SaveState } from "@/lib/action-errors";
import {
  ApiError,
  cancelJob,
  createScene,
  deleteGraphic,
  queueFilm,
  queueReference,
  renameGraphic,
  replaceGraphicFile,
  uploadGraphic,
  type Graphic,
  type Output,
} from "@/lib/api";
import { graphicUrl } from "@/lib/files";
import { parseTargetSeconds, TARGET_SECONDS_ERROR } from "@/lib/scene-length";
import { getSessionToken } from "@/lib/session";

/**
 * Adds a scene after the last one, then opens it. direction: what happens in it; empty lets the story go on.
 * target_seconds: about how long it should run; empty leaves it to the story.
 */
export async function newScene(projectId: string, _state: SaveState, formData: FormData): Promise<SaveState> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  const direction = String(formData.get("direction") ?? "").trim();
  const target = parseTargetSeconds(String(formData.get("target_seconds") ?? ""));
  if (target === undefined) return { error: TARGET_SECONDS_ERROR };
  let scene: number;
  try {
    scene = await createScene(token, projectId, direction || null, target);
  } catch (error) {
    return errorState(error);
  }
  redirect(`/projects/${encodeURIComponent(projectId)}/scenes/${scene}`);
}

// How many jobs are asked to stop at a time, so that one call never sends more than that at once, however many it's
// given. The bar seldom lists as many.
const STOP_AT_ONCE = 20;

/** What to say of the jobs the API failed to answer for when asked to stop: how many, of how many asked. */
function notAsked(unasked: number, asked: number): string {
  const which = unasked < asked ? `${unasked} of ${asked} jobs` : asked === 1 ? "The job" : "The jobs";
  return `${which} couldn't be asked to stop. Try again in a moment.`;
}

/**
 * Asks every one of the jobs to stop, whatever the others answer, since one that isn't asked goes on making what it
 * was queued for: queued ones are cancelled at once, and running ones stop once the targets they're working on finish.
 * They're asked STOP_AT_ONCE at a time. One that finished in the meantime is left as it is, and one that's gone, as a
 * queued job deleted with its scene is, has nothing left to stop. A session the API refuses ends the asking, since it
 * would refuse the rest too. Anything else that went wrong is told once all were asked, and never thrown for the error
 * page, which would take away the page that shows the jobs going on: what the API refused in words (the first, in the
 * jobs' order), or else how many jobs it failed to answer for (a 5xx, no connection), in the client's words. Those go
 * on, and can be asked again.
 */
export async function stopJobs(jobIds: number[]): Promise<SaveState> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  // 409: it already finished. 404: it isn't there any more.
  const nothingToStop = (error: unknown) => error instanceof ApiError && [404, 409].includes(error.status);
  // 401: the session ended. 403: the password has to be changed first.
  const refused = (error: unknown) => error instanceof ApiError && [401, 403].includes(error.status);
  const failed: unknown[] = [];
  for (let at = 0; at < jobIds.length; at += STOP_AT_ONCE) {
    const asked = jobIds.slice(at, at + STOP_AT_ONCE).map((jobId) => cancelJob(token, jobId));
    for (const answer of await Promise.allSettled(asked)) {
      if (answer.status === "rejected" && !nothingToStop(answer.reason)) failed.push(answer.reason);
    }
    // The refusal is what to act on, whatever else went wrong beside it: it sends the person to put it right.
    const refusal = failed.find(refused);
    if (refusal) return errorState(refusal);
  }
  // What the API refused in words it would refuse again, so that's told before any it failed to answer for.
  const [worded] = failed.flatMap((error) => messageFor(error) ?? []);
  if (worded !== undefined) return { error: worded };
  if (failed.length) return { error: notAsked(failed.length, jobIds.length) };
}

/**
 * Queues a new take of each of the bible's outputs given: reference images (an entry, and an extra image), and
 * locations' sets.
 */
export async function makeReferences(projectId: string, outputs: Output[]): Promise<ActionState> {
  return queueJobs(
    outputs.map(({ step, target }) => (token) =>
      queueReference(token, projectId, target.asset_kind!, target.asset_id!, target.image, step),
    ),
  );
}

/** Queues the job that makes the whole film from its scenes put together, as far as it needs work. */
export async function makeFilm(projectId: string): Promise<ActionState> {
  return queueJobs([(token) => queueFilm(token, projectId)]);
}

// The project's graphics (logos, end cards)

async function token(): Promise<string> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  return token;
}

/** The image in the form's "image" field as a PNG (which keeps a transparent background), or why it can't be one. */
async function pngOf(form: FormData): Promise<Blob | { error: string }> {
  const image = form.get("image");
  const png = await readablePng(image instanceof File && image.size ? image : null);
  if (!png) return { error: png === null ? "Choose an image" : "The image can't be read as a PNG, JPEG or WebP" };
  return new Blob([png as Uint8Array<ArrayBuffer>], { type: "image/png" });
}

/**
 * Adds an image (form field "image") to the project's graphics, named name, for end cards to show; with the URL it's
 * shown from.
 */
export async function addGraphic(
  projectId: string,
  name: string,
  form: FormData,
): Promise<{ graphic: Graphic & { url: string } } | { error: string }> {
  const png = await pngOf(form);
  if (!(png instanceof Blob)) return png;
  try {
    const graphic = await uploadGraphic(await token(), projectId, name, png, "graphic.png");
    return { graphic: { ...graphic, url: graphicUrl(projectId, graphic) } };
  } catch (error) {
    return errorState(error);
  }
}

export async function renameProjectGraphic(projectId: string, graphicId: string, name: string): Promise<SaveState> {
  if (!name.trim()) return { error: "Give the graphic a name" };
  try {
    await renameGraphic(await token(), projectId, graphicId, name.trim());
  } catch (error) {
    return errorState(error);
  }
}

/** Gives a graphic another image (form field "image"); scenes whose end card shows it go out of date. */
export async function replaceProjectGraphic(projectId: string, graphicId: string, form: FormData): Promise<SaveState> {
  const png = await pngOf(form);
  if (!(png instanceof Blob)) return png;
  try {
    await replaceGraphicFile(await token(), projectId, graphicId, png, "graphic.png");
  } catch (error) {
    return errorState(error);
  }
}

/** Deletes a graphic; scenes whose end card shows it can't be put together until it's changed. */
export async function removeProjectGraphic(projectId: string, graphicId: string): Promise<SaveState> {
  try {
    await deleteGraphic(await token(), projectId, graphicId);
  } catch (error) {
    return errorState(error);
  }
}
