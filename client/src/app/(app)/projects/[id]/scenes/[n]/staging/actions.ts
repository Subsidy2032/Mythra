"use server";

import { redirect } from "next/navigation";

import { checked, savedByHand, stillThere, type FormSaveState } from "@/lib/action-errors";
import { checkStaging, saveStaging, type Staging, type StagingCheck } from "@/lib/api";
import type { Refusal } from "@/lib/live-jobs";

import type { Sent } from "../../../use-hand-edits";
import { readStaged, shownShots } from "./read";

/** What saving the staging would do (see StagingCheck), or where the person has to go first (see checked). */
export async function checkSceneStaging(
  projectId: string,
  scene: number,
  staging: Staging,
): Promise<StagingCheck | { refusal: Refusal } | null> {
  return checked((token) => checkStaging(token, projectId, scene, staging));
}

/**
 * Whether the page would still have something to show (see stillThere), going by what the page itself goes by, opened at
 * this shot. Staged at another place by now, it offers that one.
 */
export async function sceneStagingThere(projectId: string, scene: number, shot: string) {
  return stillThere(async (token) => shownShots(await readStaged(token, projectId, scene, shot)));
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
