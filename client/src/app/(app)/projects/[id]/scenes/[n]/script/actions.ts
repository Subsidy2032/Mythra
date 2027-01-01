"use server";

import { redirect } from "next/navigation";

import { saveError, type FormSaveState } from "@/lib/action-errors";
import { getShotReferences, saveScript, type Script, type ShotEntries, type ShotReferences } from "@/lib/api";
import { getSessionToken } from "@/lib/session";

/**
 * Which reference images the shots would send (see getShotReferences), or null when that can't be found out: it only
 * says what's left out, so the editor works without it.
 */
export async function shotReferences(projectId: string, shots: ShotEntries[]): Promise<ShotReferences | null> {
  const token = await getSessionToken();
  if (!token) return null;
  try {
    return await getShotReferences(token, projectId, shots);
  } catch {
    return null;
  }
}

/** Saves the edited script as the scene's new take, then goes back to the scene. */
export async function saveSceneScript(
  projectId: string,
  scene: number,
  _state: FormSaveState,
  script: Script,
): Promise<FormSaveState> {
  const token = await getSessionToken();
  if (!token) return { refusal: "/login" };
  try {
    await saveScript(token, projectId, scene, script);
  } catch (error) {
    return saveError(error);
  }
  redirect(`/projects/${encodeURIComponent(projectId)}/scenes/${scene}`);
}
