import type { Refusal } from "@/lib/live-jobs";

// What a form says of a save whose action failed, in the browser (useFormSave). The server's own failures are told by
// saveError (src/lib/action-errors.ts).

/** What's said when the page is older than Mythra, which doesn't know its actions any more: nothing but a reload helps. */
export const OUTDATED =
  "Mythra has been updated since this page was opened, so it can't save from it. Copy what you don't want to type again, " +
  "then reload the page.";

/** What's said when there was no answer, so nobody knows whether it was saved. */
export const UNHEARD = "Mythra didn't answer, so this may or may not be saved. Try again in a moment.";

/**
 * A form's state after an action that failed without an answer to keep: what the last one knew (last) is the next one's
 * too, such as what an edit has added so far. refusal: where the person has to go first; why: what to say otherwise.
 */
export function afterFailure<State extends object>(last: State | undefined, refusal: Refusal | null, why: string): State {
  const said = refusal ? { refusal, error: undefined } : { refusal: undefined, error: why };
  return { ...last, ...said } as State;
}

/** Why a save wasn't heard of: in the form's words (unheard), and for one with files chosen, that one can have changed. */
export function unheardOf(sent: unknown, unheard: string): string {
  const files = sent instanceof FormData && [...sent.values()].some((value) => value instanceof File && value.size > 0);
  return files ? `${unheard} A file you chose that was changed or moved since has to be chosen again.` : unheard;
}
