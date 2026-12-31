"use client";

import { useId, useRef, useState } from "react";

import { ConfirmDialog } from "@/components/confirm-dialog";
import controls from "@/components/controls.module.css";
import { useGuest } from "@/components/demo";
import { useNames } from "@/components/names";
import type { TrashedScene } from "@/lib/api";
import { EDITS_WAIT } from "@/lib/scene-board";
import { keptFor } from "@/lib/trash";

import { deleteSceneForGood, restoreScene } from "./actions";
import styles from "./project.module.css";
import { useRun } from "./use-run";

/**
 * The scenes in the project's trash, folded away under those of the project: each with what happened in it and how long
 * it's still kept as the trash is opened, on a page that can have been left open for days, to be restored, or deleted for good now, which asks first. busy: a script
 * is being written, so both wait. It's on the page with nothing in the trash too, showing nothing, so why a scene
 * couldn't be restored stays there to be read once the page has found the trash empty.
 */
export function SceneTrash({ projectId, scenes, busy }: { projectId: string; scenes: TrashedScene[]; busy: boolean }) {
  const names = useNames();
  // A guest's projects are deleted before the trash is emptied, so they're told no days.
  const guest = useGuest();
  const { pending, error, run } = useRun();
  const id = useId();
  const [openedAt, setOpenedAt] = useState<number | null>(null);
  const opener = useRef<HTMLElement>(null);
  // A scene's row goes with its buttons, and the keyboard's place with them, so it goes on from the rest of the trash,
  // or from the scenes' heading when that was the last.
  const goOn = () => {
    const next = scenes.length > 1 ? opener.current : document.getElementById("scenes");
    next?.focus({ preventScroll: true });
  };
  const waits = { disabled: pending || busy, title: busy ? EDITS_WAIT : undefined };
  return (
    <>
      {scenes.length > 0 && (
        <details className={styles.trash} onToggle={() => setOpenedAt(Date.now())}>
          <summary ref={opener}>
            Trash · {scenes.length} deleted {scenes.length === 1 ? names.scene : names.scenes}
          </summary>
          <ul>
            {scenes.map(({ number, direction, summary, shots, trashed_until }) => {
              const what = summary ?? direction;
              return (
                <li key={number} className={styles.trashed}>
                  <div>
                    <p
                      id={`${id}-${number}`}
                      className={what ? styles.sceneText : `${styles.sceneText} ${styles.muted}`}
                      dir="auto"
                    >
                      {what ?? `The story goes on from the ${names.scenes} before.`}
                    </p>
                    <p className={styles.trashedMeta}>
                      <span>{shots ? `${shots} shot${shots === 1 ? "" : "s"}` : "No script yet"}</span>
                      {!guest && openedAt !== null && <span>{keptFor(trashed_until, openedAt)}</span>}
                    </p>
                  </div>
                  <div className={styles.trashedActions}>
                    <button
                      type="button"
                      className={controls.secondary}
                      onClick={() => run(() => restoreScene(projectId, number), goOn)}
                      aria-describedby={`${id}-${number}`}
                      {...waits}
                    >
                      Restore
                    </button>
                    <ConfirmDialog
                      title={`Delete this ${names.scene} for good?`}
                      confirm="Delete for good"
                      onConfirm={() => run(() => deleteSceneForGood(projectId, number), goOn)}
                      trigger={(open) => (
                        <button
                          type="button"
                          className={controls.secondary}
                          onClick={open}
                          aria-describedby={`${id}-${number}`}
                          {...waits}
                        >
                          Delete now…
                        </button>
                      )}
                    >
                      {what && <p className={styles.sceneText} dir="auto">{what}</p>}
                      <p>
                        Its script, shots and every take made for it are deleted, including paid ones. This can&apos;t
                        be taken back.
                      </p>
                    </ConfirmDialog>
                  </div>
                </li>
              );
            })}
          </ul>
        </details>
      )}
      {error && (
        <p className={`${controls.error} ${styles.trashError}`} role="alert">
          {error}
        </p>
      )}
    </>
  );
}
