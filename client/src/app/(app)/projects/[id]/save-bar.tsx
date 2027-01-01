import type { ReactNode } from "react";

import { ActionBar } from "@/components/action-bar";
import { ConfirmDialog } from "@/components/confirm-dialog";
import controls from "@/components/controls.module.css";
import { Icon, type IconName } from "@/components/icon";
import { LeaveLink } from "@/components/leave-link";
import type { Gone } from "@/lib/action-errors";

import hand from "./hand-edits.module.css";
import { RefusedSession } from "./refused-session";
import styles from "./save-bar.module.css";
import type { HandEdits } from "./use-hand-edits";

/** Undo and redo, over what's changed by hand. */
export function UndoSteps({
  steps,
  onStep,
}: {
  steps: { undo: boolean; redo: boolean };
  onStep: (type: "undo" | "redo") => void;
}) {
  return (
    <div className={hand.steps}>
      <button type="button" disabled={!steps.undo} onClick={() => onStep("undo")}>
        <Icon name="undo" size={16} />
        Undo
      </button>
      <button type="button" disabled={!steps.redo} onClick={() => onStep("redo")}>
        <Icon name="redo" size={16} />
        Redo
      </button>
    </div>
  );
}

/**
 * The bar under what's changed by hand (see useHandEdits): that the session has ended, or that another take is in use
 * since, with a way on; what saving does; why it can't be saved; and "Cancel" (to back) and "Save". of: whose it is, and
 * what ("The scene's staging"), and the last word of that alone (kind), for the button that opens the newer one. told:
 * what saving does in words, from what the API says of it, or null for nothing to say. problem: why it can't be saved as
 * it is. gone: what's said when it's changed in something that's away or missing, which saving needs. waits: why saving
 * waits for a job, or null.
 */
export function SaveBar<T, S, C>({
  edits,
  back,
  of,
  kind,
  told,
  problem,
  gone,
  summary,
  waits,
  icon,
}: {
  edits: HandEdits<T, S, C>;
  back: string;
  of: ReactNode;
  kind: string;
  told: (check: C) => ReactNode;
  problem?: string | null;
  gone: Record<Gone, ReactNode>;
  summary: string;
  waits: string | null;
  icon: IconName;
}) {
  const { refusal, newer, opening, unsaved, pending, check } = edits;
  const saving =
    !unsaved || refusal !== null || edits.gone !== null
      ? null
      : check === null
        ? "Finding out what saving puts out of date…"
        : check === "unknown"
          ? "What saving puts out of date couldn't be found out."
          : told(check);
  // Not while saving: the newer one may be the one just saved.
  const offered = newer !== null && !pending;
  return (
    <ActionBar
      notice={
        (refusal !== null || edits.gone !== null || offered || saving !== null) && (
          <>
            {refusal !== null && <RefusedSession refusal={refusal} className={styles.refused} />}
            {edits.gone !== null && (
              <p role="alert" className={styles.gone} data-testid="gone">
                {gone[edits.gone]}
              </p>
            )}
            {offered && (
              <div className={styles.newer}>
                <p role="status">
                  {of} has changed since this was opened: take {newer} is in use. Saving puts yours in use instead; the
                  other stays among its takes.
                </p>
                <ConfirmDialog
                  trigger={(ask) => (
                    <button
                      type="button"
                      className={controls.secondary}
                      disabled={opening}
                      onClick={() => (unsaved ? ask() : edits.openNewer())}
                    >
                      Open the new {kind}
                    </button>
                  )}
                  title={`Open the new ${kind}?`}
                  confirm="Open it"
                  cancel="Keep editing"
                  onConfirm={edits.openNewer}
                >
                  Your changes aren&apos;t saved: opening it loses what&apos;s changed here.
                </ConfirmDialog>
              </div>
            )}
            {saving !== null && (
              <p role="status" className={styles.saving} data-testid="saving-does">
                {saving}
              </p>
            )}
          </>
        )
      }
      error={problem || edits.refused}
      summary={summary + (waits ? ` · ${waits}` : "")}
    >
      <LeaveLink href={back} className={controls.secondary}>
        Cancel
      </LeaveLink>
      <button
        type="submit"
        className={controls.primary}
        disabled={pending || opening || waits !== null || !unsaved || refusal !== null || edits.gone !== null}
      >
        <Icon name={icon} size={16} />
        {pending ? "Saving…" : "Save"}
      </button>
    </ActionBar>
  );
}
