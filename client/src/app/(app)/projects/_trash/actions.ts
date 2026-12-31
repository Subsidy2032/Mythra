"use server";

import { act, type ActionState } from "@/lib/action-errors";
import { deleteTrashedProject, restoreTrashedProject } from "@/lib/api";

/** Takes a project out of the trash, with all that was made for it. */
export async function restoreProject(projectId: string): Promise<ActionState> {
  return act((token) => restoreTrashedProject(token, projectId));
}

/** Deletes a project in the trash for good, with every take made for it. */
export async function deleteProjectForGood(projectId: string): Promise<ActionState> {
  return act((token) => deleteTrashedProject(token, projectId));
}
