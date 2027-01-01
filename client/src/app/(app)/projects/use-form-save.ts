"use client";

import { unstable_isUnrecognizedActionError, unstable_rethrow } from "next/navigation";
import { useActionState } from "react";

import type { FormSaveState } from "@/lib/action-errors";
import { afterFailure, OUTDATED, UNHEARD, unheardOf } from "@/lib/failed-saves";
import type { Refusal } from "@/lib/live-jobs";

import { sessionRefusal } from "./[id]/use-live-jobs";

/**
 * useActionState for a long form's saving action, where whatever goes wrong is said in the form: an action that fails
 * would otherwise take the page away, with what's filled in. It can have been saved all the same when there's no answer.
 * projectId: the form's project; null for a new one. unheard: what's said when there's no answer. turnAway: told of a
 * refused session in place of the state, by a form that follows the project's jobs, which find out when it's taken again
 * (useLiveJobs).
 */
export function useFormSave<State extends NonNullable<FormSaveState>, Sent>(
  projectId: string | null,
  action: (state: State | undefined, sent: Sent) => Promise<State | undefined>,
  { unheard = UNHEARD, turnAway }: { unheard?: string; turnAway?: (refusal: Refusal) => void } = {},
) {
  return useActionState(async (last: State | undefined, sent: Sent): Promise<State | undefined> => {
    let state: State | undefined;
    try {
      state = await action(last, sent);
    } catch (error) {
      // Saved, it goes on to another page.
      unstable_rethrow(error);
      const outdated = unstable_isUnrecognizedActionError(error);
      // Without the session's cookie, an action never gets to answer.
      const refusal = outdated ? null : await sessionRefusal(projectId ?? "new");
      state = afterFailure(last, refusal, outdated ? OUTDATED : unheardOf(sent, unheard));
    }
    if (!state?.refusal || !turnAway) return state;
    turnAway(state.refusal);
    return undefined;
  }, undefined);
}
