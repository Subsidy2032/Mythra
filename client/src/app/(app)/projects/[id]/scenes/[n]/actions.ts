"use server";

import { redirect } from "next/navigation";

import { errorState, type SaveState } from "@/lib/action-errors";
import { deleteScene, queueSceneJob, setSceneDirection, type RunRequest } from "@/lib/api";
import { getSessionToken } from "@/lib/session";

// The scene page's actions. Each returns why it failed, if it did; the page refreshes itself after one succeeds.

async function token(): Promise<string> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  return token;
}

/** Queues a run of the scene: everything that can run, or one step (for one shot or effect), again with redo. */
export async function runScene(projectId: string, scene: number, run: RunRequest): Promise<SaveState> {
  try {
    await queueSceneJob(await token(), projectId, scene, run);
  } catch (error) {
    return errorState(error);
  }
}

/**
 * Queues a run of one step for each target given (a shot, or a sound effect in one), one job each: a run of the whole
 * step would fail while some of its targets wait for what they're made from.
 */
export async function runTargets(
  projectId: string,
  scene: number,
  step: string,
  targets: { shot: string | null; effect: string | null }[],
): Promise<SaveState> {
  try {
    const session = await token();
    for (const { shot, effect } of targets) {
      await queueSceneJob(session, projectId, scene, { action: "run", step, shot: shot ?? undefined, effect: effect ?? undefined });
    }
  } catch (error) {
    return errorState(error);
  }
}

/** Sets what happens in the scene; empty lets the story go on. The script goes out of date. */
export async function setDirection(projectId: string, scene: number, direction: string): Promise<SaveState> {
  try {
    await setSceneDirection(await token(), projectId, scene, direction.trim() || null);
  } catch (error) {
    return errorState(error);
  }
}

/** Deletes the scene with everything made for it, then goes back to the project. */
export async function removeScene(projectId: string, scene: number): Promise<SaveState> {
  try {
    await deleteScene(await token(), projectId, scene);
  } catch (error) {
    return errorState(error);
  }
  redirect(`/projects/${encodeURIComponent(projectId)}`);
}
