"use server";

import { redirect } from "next/navigation";

import { checked, savedByHand, stillThere, type FormSaveState } from "@/lib/action-errors";
import { checkSet, getSet, saveSet, type LocationSet, type SetCheck } from "@/lib/api";
import type { Refusal } from "@/lib/live-jobs";

import type { Sent } from "../../../use-hand-edits";

/** What saving the set would do (see SetCheck), or where the person has to go first (see checked). */
export async function checkLocationSet(
  projectId: string,
  location: string,
  set: LocationSet,
): Promise<SetCheck | { refusal: Refusal } | null> {
  return checked((token) => checkSet(token, projectId, location, set));
}

/** Whether the location still has a set in use (see stillThere). */
export async function locationSetThere(projectId: string, location: string) {
  return stillThere((token) => getSet(token, projectId, location));
}

/**
 * Saves the set changed by hand as the location's new take, then goes to where its takes are (to), which show it. take:
 * the one the person knows to be in use; with another in its place by now, the API saves nothing.
 */
export async function saveLocationSet(
  projectId: string,
  location: string,
  to: string,
  _state: FormSaveState,
  { record, take }: Sent<LocationSet>,
): Promise<FormSaveState> {
  const failed = await savedByHand((token) => saveSet(token, projectId, location, record, take));
  if (failed) return failed;
  redirect(to);
}
