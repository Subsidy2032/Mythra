"use client";

import { unstable_rethrow } from "next/navigation";
import { useActionState } from "react";

import type { FormSaveState } from "@/lib/action-errors";
import type { Refusal } from "@/lib/live-jobs";

import { sessionRefusal } from "./[id]/use-live-jobs";

/**
 * useActionState for a form's saving action, where whatever goes wrong is said in the form: an action that fails would
 * otherwise take the page away, with what's filled in. It can have been saved all the same when there's no answer.
 * projectId: the form's project; null for a new one. turnAway: told of a refused session in place of the state, by a form
 * that follows the project's jobs, which find out when it's taken again (useLiveJobs).
 */
export function useSave<State extends NonNullable<FormSaveState>, Sent>(
  projectId: string | null,
  action: (state: State | undefined, sent: Sent) => Promise<State | undefined>,
  turnAway?: (refusal: Refusal) => void,
) {
  return useActionState(async (last: State | undefined, sent: Sent): Promise<State | undefined> => {
    let state: State | undefined;
    try {
      state = await action(last, sent);
    } catch (error) {
      // Saved, it goes on to another page.
      unstable_rethrow(error);
      // Without the session's cookie, an action never gets to answer. What the last one knew is kept for the next.
      const refusal = await sessionRefusal(projectId ?? "new");
      const said = refusal
        ? { refusal, error: undefined }
        : { refusal: undefined, error: "Mythra didn't answer, so this may not be saved. Try again in a moment." };
      state = { ...last, ...said } as State;
    }
    if (!state?.refusal || !turnAway) return state;
    turnAway(state.refusal);
    return undefined;
  }, undefined);
}
