"use client";

import { useId } from "react";

import { ConfirmDialog } from "@/components/confirm-dialog";
import controls from "@/components/controls.module.css";
import { useDemo } from "@/components/demo";
import { useNames } from "@/components/names";
import type { TrashedScene } from "@/lib/api";
import { EDITS_WAIT } from "@/lib/scene-board";

import { deleteSceneForGood, restoreScene } from "./actions";
import styles from "./project.module.css";
import { useRun } from "./use-run";

type Trashed = Omit<TrashedScene, "trashed_until"> & { until: string };

/**
 * The scenes in the project's trash, folded away under those of the project: each with what happened in it and the day
 * it's deleted for good (until), to be restored, or deleted for good now, which asks first. busy: a script is being
 * written, so both wait.
 */
export function SceneTrash({ projectId, scenes, busy }: { projectId: string; scenes: Trashed[]; busy: boolean }) {
  const names = useNames();
  // A guest's projects are deleted before the trash is emptied, so a demo names no day.
  const demo = useDemo() !== null;
  const { pending, error, run } = useRun();
  const id = useId();
  const waits = { disabled: pending || busy, title: busy ? EDITS_WAIT : undefined };
  return (
    <details className={styles.trash}>
      <summary>
        Trash · {scenes.length} deleted {scenes.length === 1 ? names.scene : names.scenes}
      </summary>
      <ul>
        {scenes.map(({ number, direction, summary, shots, until }) => {
          const what = summary ?? direction;
          return (
            <li key={number} className={styles.trashed}>
              <div>
                <p id={`${id}-${number}`} className={what ? styles.sceneText : `${styles.sceneText} ${styles.muted}`} dir="auto">
                  {what ?? `The story goes on from the ${names.scenes} before.`}
                </p>
                <p className={styles.trashedMeta}>
                  <span>{shots ? `${shots} shot${shots === 1 ? "" : "s"}` : "No script yet"}</span>
                  {!demo && <span>Kept until {until}</span>}
                </p>
              </div>
              <div className={styles.trashedActions}>
                <button
                  type="button"
                  className={controls.secondary}
                  onClick={() => run(() => restoreScene(projectId, number))}
                  aria-describedby={`${id}-${number}`}
                  {...waits}
                >
                  Restore
                </button>
                <ConfirmDialog
                  title={`Delete this ${names.scene} for good?`}
                  confirm="Delete for good"
                  onConfirm={() => run(() => deleteSceneForGood(projectId, number))}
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
                    Its script, shots and every take made for it are deleted, including paid ones. This can&apos;t be taken
                    back.
                  </p>
                </ConfirmDialog>
              </div>
            </li>
          );
        })}
      </ul>
      {error && (
        <p className={controls.error} role="alert">
          {error}
        </p>
      )}
    </details>
  );
}
