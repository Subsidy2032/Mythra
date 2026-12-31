"use client";

import { useEffect, useId, useRef, useState, type ReactNode } from "react";

import { ConfirmDialog } from "@/components/confirm-dialog";
import controls from "@/components/controls.module.css";
import { useGuest } from "@/components/demo";
import type { ActionState } from "@/lib/action-errors";
import { keptFor } from "@/lib/trash";

import { useRefusal, useRun } from "../[id]/use-run";
import styles from "./trash.module.css";

/** Something in the trash. */
export type Trashed = {
  id: string;
  // What tells it from the others, such as a project's title; muted when it's said for want of any.
  what: ReactNode;
  muted?: boolean;
  // The little that says whether it's worth restoring, such as how many shots it has.
  facts: string[];
  // When it's deleted for good, as the API gives it.
  until: string;
  // What it's called ("scene"), and what's lost with it, as deleting it for good asks.
  one: string;
  loses: ReactNode;
  // Named in why it was refused, where that's not enough to tell which it was.
  name?: string;
  restore: () => Promise<ActionState>;
  deleteForGood: () => Promise<ActionState>;
};

/** Brings why something was refused in sight: it's over the list, and what was pressed can be far down it. */
const showIt = (said: HTMLElement | null) => said?.scrollIntoView({ block: "nearest" });

/**
 * A trash, folded away under what's there: each thing in it with how long it's still kept as the trash is opened, on a
 * page that can have been left open for days, to be restored, or deleted for good now, which asks first. called: what
 * they're called together ("deleted scenes"). heading: the ID of the heading over what's there, which the keyboard goes
 * on from once nothing is left here. waits: why both have to wait, if they do. It's on the page with nothing in the
 * trash too, showing nothing, so why something couldn't be restored stays there to be read once the page has found the
 * trash empty.
 */
export function Trash({
  items,
  called,
  heading,
  waits = null,
}: {
  items: Trashed[];
  called: string;
  heading: string;
  waits?: string | null;
}) {
  // A guest's projects are deleted before the trash is emptied, so they're told no days.
  const guest = useGuest();
  const { pending, error, run } = useRun();
  const id = useId();
  const [openedAt, setOpenedAt] = useState<number | null>(null);
  // What was last restored or deleted, or was to be: its row is gone once it was.
  const [last, setLast] = useState<Pick<Trashed, "id" | "name"> | null>(null);
  const refusal = useRefusal(error, pending, !waits && items.some((item) => item.id === last?.id));
  const opener = useRef<HTMLElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const acted = useRef<string | null>(null);
  const act = (item: Trashed, action: Trashed["restore"]) => {
    setLast(item);
    acted.current = item.id;
    run(action);
  };
  // A row goes with its buttons, and the keyboard's place with them, so it goes on from the rest of the trash, or from
  // the heading when that was the last; or from the button again when it was refused. But not if the person has gone on
  // to something else meanwhile.
  useEffect(() => {
    if (pending || acted.current === null) return;
    const there = items.some((item) => item.id === acted.current);
    if (there && !error) return;
    acted.current = null;
    if (document.activeElement && document.activeElement !== document.body) return;
    const next = there ? button.current : items.length ? opener.current : document.getElementById(heading);
    next?.focus({ preventScroll: true });
  }, [pending, error, items, heading]);
  const disabled = pending || waits !== null;
  return (
    <>
      {refusal && (
        <p ref={showIt} className={`${controls.error} ${styles.refusal}`} role="alert">
          {last?.name && (
            <>
              <strong dir="auto">{last.name}</strong>:{" "}
            </>
          )}
          {refusal}
        </p>
      )}
      {items.length > 0 && (
        <details className={styles.trash} onToggle={() => setOpenedAt(Date.now())}>
          <summary ref={opener}>
            Trash · {items.length} {called}
          </summary>
          <ul>
            {items.map((item) => (
              <li key={item.id}>
                <div>
                  <p id={`${id}-${item.id}`} className={item.muted ? `${styles.what} ${styles.muted}` : styles.what} dir="auto">
                    {item.what}
                  </p>
                  <p className={styles.facts}>
                    {item.facts.map((fact) => (
                      <span key={fact}>{fact}</span>
                    ))}
                    {!guest && openedAt !== null && <span>{keptFor(item.until, openedAt)}</span>}
                  </p>
                </div>
                <div className={styles.actions}>
                  <button
                    type="button"
                    className={controls.secondary}
                    onClick={(event) => {
                      button.current = event.currentTarget;
                      act(item, item.restore);
                    }}
                    aria-describedby={`${id}-${item.id}`}
                    disabled={disabled}
                    title={waits ?? undefined}
                  >
                    Restore
                  </button>
                  <ConfirmDialog
                    title={`Delete this ${item.one} for good?`}
                    confirm="Delete for good"
                    onConfirm={() => act(item, item.deleteForGood)}
                    trigger={(open) => (
                      <button
                        type="button"
                        className={controls.secondary}
                        onClick={(event) => {
                          button.current = event.currentTarget;
                          open();
                        }}
                        aria-describedby={`${id}-${item.id}`}
                        disabled={disabled}
                        title={waits ?? undefined}
                      >
                        Delete now…
                      </button>
                    )}
                  >
                    {item.loses}
                  </ConfirmDialog>
                </div>
              </li>
            ))}
          </ul>
        </details>
      )}
    </>
  );
}
