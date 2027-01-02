"use client";

import { useNames } from "@/components/names";
import type { TrashedScene } from "@/lib/api";
import { EDITS_WAIT } from "@/lib/scene-board";

import { Trash } from "../_trash/trash";
import { deleteSceneForGood, restoreScene } from "./actions";
import styles from "./project.module.css";

/**
 * The scenes in the project's trash, under those of the project: each with what happened in it and how many shots it
 * has. busy: a script is being written, so restoring and deleting them wait.
 */
export function SceneTrash({ projectId, scenes, busy }: { projectId: string; scenes: TrashedScene[]; busy: boolean }) {
  const names = useNames();
  return (
    <Trash
      called={`deleted ${scenes.length === 1 ? names.scene : names.scenes}`}
      heading="scenes"
      waits={busy ? EDITS_WAIT : null}
      items={scenes.map(({ number, direction, summary, shots, trashed_until }) => {
        const what = summary ?? direction;
        return {
          id: String(number),
          what: what ?? `The story goes on from the ${names.scenes} before.`,
          muted: !what,
          facts: [shots ? `${shots} shot${shots === 1 ? "" : "s"}` : "No script yet"],
          until: trashed_until,
          one: names.scene,
          loses: (
            <>
              {what && <p className={styles.sceneText} dir="auto">{what}</p>}
              <p>
                Its script, shots and every take made for it are deleted, including paid ones. This can&apos;t be taken
                back.
              </p>
            </>
          ),
          restore: () => restoreScene(projectId, number),
          deleteForGood: () => deleteSceneForGood(projectId, number),
        };
      })}
    />
  );
}
