"use server";

import { redirect } from "next/navigation";

import { checked, savedByHand, stillThere, type FormSaveState } from "@/lib/action-errors";
import { checkStaging, getStaging, saveStaging, type Staging, type StagingCheck } from "@/lib/api";
import type { Refusal } from "@/lib/live-jobs";

import type { Sent } from "../../../use-hand-edits";

/** What saving the staging would do (see StagingCheck), or where the person has to go first (see checked). */
export async function checkSceneStaging(
  projectId: string,
  scene: number,
  staging: Staging,
): Promise<StagingCheck | { refusal: Refusal } | null> {
  return checked((token) => checkStaging(token, projectId, scene, staging));
}

/** Whether the scene is still staged (see stillThere): at another place by now, the page offers that one. */
export async function sceneStagingThere(projectId: string, scene: number) {
  return stillThere((token) => getStaging(token, projectId, scene));
}

/**
 * Saves the staging changed by hand as the scene's new take, then goes back to the scene. take: the one the person knows
 * to be in use; with another in its place by now, the API saves nothing.
 */
export async function saveSceneStaging(
  projectId: string,
  scene: number,
  _state: FormSaveState,
  { record, take }: Sent<Staging>,
): Promise<FormSaveState> {
  const failed = await savedByHand((token) => saveStaging(token, projectId, scene, record, take));
  if (failed) return failed;
  redirect(`/projects/${encodeURIComponent(projectId)}/scenes/${scene}`);
}
