"use server";

import { redirect } from "next/navigation";

import { errorState, type SaveState } from "@/lib/action-errors";
import { saveScript, type Script } from "@/lib/api";
import { getSessionToken } from "@/lib/session";

/** Saves the edited script as the scene's new take, then goes back to the scene. */
export async function saveSceneScript(
  projectId: string,
  scene: number,
  _state: SaveState,
  script: Script,
): Promise<SaveState> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  try {
    await saveScript(token, projectId, scene, script);
  } catch (error) {
    return errorState(error);
  }
  redirect(`/projects/${encodeURIComponent(projectId)}/scenes/${scene}`);
}
