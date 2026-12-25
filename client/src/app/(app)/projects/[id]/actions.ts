"use server";

import { redirect } from "next/navigation";

import { errorState, readablePng, type SaveState } from "@/lib/action-errors";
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

/**
 * Cancels the jobs: queued ones at once, and running ones once the targets they're working on finish. One that
 * finished in the meantime is left as it is.
 */
export async function stopJobs(jobIds: number[]): Promise<SaveState> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  try {
    for (const jobId of jobIds) {
      await cancelJob(token, jobId).catch((error) => {
        // 409: it already finished.
        if (!(error instanceof ApiError && error.status === 409)) throw error;
      });
    }
  } catch (error) {
    return errorState(error);
  }
}

/**
 * Queues a new take of each of the bible's outputs given: reference images (an entry, and an extra image), and
 * locations' sets.
 */
export async function makeReferences(projectId: string, outputs: Output[]): Promise<SaveState> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  try {
    for (const { step, target } of outputs) {
      await queueReference(token, projectId, target.asset_kind!, target.asset_id!, target.image, step);
    }
  } catch (error) {
    return errorState(error);
  }
}

/** Queues the job that makes the whole film from its scenes put together, as far as it needs work. */
export async function makeFilm(projectId: string): Promise<SaveState> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  try {
    await queueFilm(token, projectId);
  } catch (error) {
    return errorState(error);
  }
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
