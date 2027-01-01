"use server";

import { redirect } from "next/navigation";

import { saveError, type FormSaveState } from "@/lib/action-errors";
import { ApiError, checkStaging, saveStaging, type Staging, type StagingCheck } from "@/lib/api";
import { refusalOf, type Refusal } from "@/lib/live-jobs";
import { getSessionToken } from "@/lib/session";

/**
 * What saving the staging would do (see StagingCheck), where the person has to go first when the API refuses their
 * session, or null when it can't be found out for another reason. It's asked in the background and only says what saving
 * does, so it never leads away from the page, which would lose what isn't saved.
 */
export async function checkSceneStaging(
  projectId: string,
  scene: number,
  staging: Staging,
): Promise<StagingCheck | { refusal: Refusal } | null> {
  const token = await getSessionToken();
  if (!token) return { refusal: "/login" };
  try {
    return await checkStaging(token, projectId, scene, staging);
  } catch (error) {
    const refusal = error instanceof ApiError ? refusalOf(error.status) : null;
    return refusal && { refusal };
  }
}

/**
 * Saves the staging changed by hand as the scene's new take, then goes back to the scene. take: the one the person knows
 * to be in use; with another in its place by now, the API saves nothing. A session the API refuses is said rather than
 * followed to the login page, which would lose what isn't saved.
 */
export async function saveSceneStaging(
  projectId: string,
  scene: number,
  _state: FormSaveState,
  { staging, take }: { staging: Staging; take: number },
): Promise<FormSaveState> {
  const token = await getSessionToken();
  if (!token) return { refusal: "/login" };
  try {
    await saveStaging(token, projectId, scene, staging, take);
  } catch (error) {
    return saveError(error);
  }
  redirect(`/projects/${encodeURIComponent(projectId)}/scenes/${scene}`);
}
