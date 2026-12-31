"use client";

import { useEffect, useRef } from "react";

import { ConfirmDialog } from "@/components/confirm-dialog";
import { useDemo, useGuest } from "@/components/demo";
import { useNames } from "@/components/names";
import { EDITS_WAIT, MAKING } from "@/lib/scene-board";

import { removeProject } from "./actions";
import styles from "./project.module.css";
import { useRefusal, useRun } from "./use-run";

/** Brings why the project couldn't be deleted in sight, over the fold as it is on a small screen. */
const showIt = (said: HTMLElement | null) => said?.scrollIntoView({ block: "nearest" });

/**
 * Deletes the project, which goes to the trash on the home page for trashDays, once that's confirmed; a guest's goes at
 * once, for good, whoever deletes it. spent: what was spent on it, null for nothing. busy: a script is being written;
 * making: something of it is being made; either way it waits. queued: it has jobs that haven't finished.
 */
export function DeleteProject({
  projectId,
  title,
  spent,
  trashDays,
  busy,
  making,
  queued,
}: {
  projectId: string;
  title: string;
  spent: string | null;
  trashDays: number;
  busy: boolean;
  making: boolean;
  queued: boolean;
}) {
  const names = useNames();
  const guest = useGuest();
  const demo = useDemo() !== null;
  const { pending, error, run } = useRun();
  const waits = busy ? EDITS_WAIT : making ? MAKING : null;
  const refusal = useRefusal(error, pending, !waits);
  // The button can't have the keyboard's place while it waits, so once it can be pressed again after a refusal, it has it
  // back, unless the person has gone on to something else.
  const button = useRef<HTMLButtonElement>(null);
  const asked = useRef(false);
  useEffect(() => {
    if (pending || waits || !error || !asked.current) return;
    asked.current = false;
    if (!document.activeElement || document.activeElement === document.body) {
      button.current?.focus({ preventScroll: true });
    }
  }, [pending, waits, error]);
  const cost = spent && ` (${spent} spent)`;
  return (
    <>
      <ConfirmDialog
        title={`Delete this ${names.project}${guest ? " for good" : ""}?`}
        confirm={guest ? "Delete for good" : "Delete"}
        onConfirm={() => {
          asked.current = true;
          run(() => removeProject(projectId));
        }}
        trigger={(open) => (
          <button
            ref={button}
            type="button"
            className={styles.heroAction}
            onClick={open}
            disabled={pending || waits !== null}
            title={waits ?? undefined}
          >
            {pending ? "Deleting…" : `Delete ${names.project}`}
          </button>
        )}
      >
        {guest ? (
          <p>
            <strong dir="auto">{title}</strong> is deleted at once, with everything made for it{cost}. This can&apos;t
            be taken back.
          </p>
        ) : (
          <p>
            <strong dir="auto">{title}</strong> goes to the trash with everything made for it{cost}. You can restore it
            from the home page for {trashDays} days; after that it&apos;s deleted for good.
          </p>
        )}
        {demo && !guest && (
          <p>But if a guest made it, it&apos;s deleted for good at once, and can&apos;t be restored.</p>
        )}
        {queued && <p>What&apos;s queued in it is cancelled.</p>}
      </ConfirmDialog>
      {refusal && (
        <p ref={showIt} className={styles.heroError} role="alert">
          {refusal}
        </p>
      )}
    </>
  );
}
