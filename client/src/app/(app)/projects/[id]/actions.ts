"use server";

import { redirect } from "next/navigation";

import { errorState, type SaveState } from "@/lib/action-errors";
import { ApiError, cancelJob, createScene, queueReference, type Target } from "@/lib/api";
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

/** Queues a new take of each reference image (targets of the reference image step: an entry, and an extra image). */
export async function makeReferences(projectId: string, targets: Target[]): Promise<SaveState> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  try {
    for (const { asset_kind, asset_id, image } of targets) {
      await queueReference(token, projectId, asset_kind!, asset_id!, image);
    }
  } catch (error) {
    return errorState(error);
  }
}
