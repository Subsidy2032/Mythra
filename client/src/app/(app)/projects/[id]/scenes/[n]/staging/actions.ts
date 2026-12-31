"use server";

import { redirect } from "next/navigation";

import { errorState, type SaveState } from "@/lib/action-errors";
import { checkStaging, saveStaging, type Staging, type StagingCheck } from "@/lib/api";
import { getSessionToken } from "@/lib/session";

/**
 * What saving the staging would do (see StagingCheck), or null when that can't be found out. It's asked in the
 * background and only says what saving does, so it never leads away from the page, which would lose what isn't saved.
 */
export async function checkSceneStaging(projectId: string, scene: number, staging: Staging): Promise<StagingCheck | null> {
  const token = await getSessionToken();
  if (!token) return null;
  try {
    return await checkStaging(token, projectId, scene, staging);
  } catch {
    return null;
  }
}

/** Saves the staging changed by hand as the scene's new take, then goes back to the scene. */
export async function saveSceneStaging(
  projectId: string,
  scene: number,
  _state: SaveState,
  staging: Staging,
): Promise<SaveState> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  try {
    await saveStaging(token, projectId, scene, staging);
  } catch (error) {
    return errorState(error);
  }
  redirect(`/projects/${encodeURIComponent(projectId)}/scenes/${scene}`);
}
