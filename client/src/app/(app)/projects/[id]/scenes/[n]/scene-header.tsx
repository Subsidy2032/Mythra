"use client";

import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";

import { ConfirmDialog } from "@/components/confirm-dialog";
import controls from "@/components/controls.module.css";
import { Icon } from "@/components/icon";
import { useNames } from "@/components/names";
import { useNumbering } from "@/components/numbering";
import type { SaveState } from "@/lib/action-errors";
import { scenePlace } from "@/lib/numbering";
import { EDITS_WAIT } from "@/lib/scene-board";
import { lengthNote } from "@/lib/scene-length";
import { capitalized } from "@/lib/workflow";

import { removeScene, runScene, saveDirection } from "./actions";
import styles from "./scene.module.css";

const MAKING = "Wait until what's being made in it is done";


/**
 * The scene's number and direction (what happens in it, which the script is written from) with about how long it
 * should run (targetSeconds) against how long its shots run as planned (plannedSeconds, null without a script), the
 * button that runs everything that can run, and deleting the scene. summary: what a run would make, by step, with
 * what one take of each costs; runCost: the same for the whole run. costs: what the scene has cost and is expected to,
 * and how that was worked out.
 * scripted: the scene has a script, so the summary counts its shots' outputs. waiting: the outputs a run stops before,
 * since they need the user first. running: one of the scene's jobs hasn't finished. busy: a script is being written, so
 * edits wait. making: one of the scene's outputs is being made, so deleting the scene waits.
 */
export function SceneHeader({
  projectId,
  scene,
  busy,
  direction,
  targetSeconds,
  plannedSeconds,
  summary,
  runCost,
  costs,
  waiting,
  scripted,
  running,
  making,
}: {
  projectId: string;
  scene: number;
  busy: boolean;
  direction: string | null;
  targetSeconds: number | null;
  plannedSeconds: number | null;
  summary: { label: string; count: number; cost: string }[];
  runCost: string | null;
  costs: { text: string; note: string };
  waiting: { output: string; needs: string }[];
  scripted: boolean;
  running: boolean;
  making: boolean;
}) {
  const names = useNames();
  // Its place among the project's scenes, which is how people number it.
  const place = scenePlace(useNumbering(), scene);
  const router = useRouter();
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(direction ?? "");
  const [targetDraft, setTargetDraft] = useState(targetSeconds === null ? "" : String(targetSeconds));
  const length = lengthNote(plannedSeconds, targetSeconds);
  const [pending, startPending] = useTransition();
  const [error, setError] = useState<string | null>(null);

  /** Runs an action, then shows its error or what changed. */
  function act(action: () => Promise<SaveState>, then?: () => void) {
    startPending(async () => {
      const result = await action();
      setError(result?.error ?? null);
      if (!result?.error) then?.();
      router.refresh();
    });
  }

  return (
    <header className={styles.header}>
      <div className={styles.heading}>
        <p className={controls.eyebrow}>{capitalized(names.scene)} {String(place).padStart(2, "0")}</p>
        {editing ? (
          <form
            className={`${styles.directionForm} ${controls.fields}`}
            onSubmit={(event) => {
              event.preventDefault();
              act(() => saveDirection(projectId, scene, draft, targetDraft), () => setEditing(false));
            }}
          >
            <label>
              What happens in this {names.scene}? <span className={controls.optional}>optional</span>
              <textarea value={draft} onChange={(event) => setDraft(event.target.value)} rows={3} autoFocus />
            </label>
            <label>
              About how long, in seconds? <span className={controls.optional}>optional</span>
              <input value={targetDraft} onChange={(event) => setTargetDraft(event.target.value)} inputMode="numeric" />
            </label>
            <p className={controls.hint}>The script is written from these, so changing them puts the script out of date.</p>
            <div className={styles.directionActions}>
              <button type="button" className={controls.secondary} onClick={() => setEditing(false)}>
                Cancel
              </button>
              <button type="submit" className={controls.primary} disabled={pending || busy} title={busy ? EDITS_WAIT : undefined}>
                {pending ? "Saving…" : "Save direction"}
              </button>
            </div>
          </form>
        ) : (
          <>
            <h1 className={direction ? undefined : styles.muted}>{direction ?? `The story goes on from the ${names.scenes} before.`}</h1>
            {length && (
              <p className={length.offTarget ? `${styles.length} ${styles.offTarget}` : styles.length}>
                {length.text}
                {length.offTarget && " — edit the script's shot lengths, or write it again"}
              </p>
            )}
            <button
              type="button"
              className={styles.link}
              onClick={() => {
                setDraft(direction ?? "");
                setTargetDraft(targetSeconds === null ? "" : String(targetSeconds));
                setEditing(true);
              }}
            >
              {direction ? "Change direction" : "Give it a direction"}
            </button>
          </>
        )}
        <p className={styles.costs} title={costs.note}>
          {costs.text}
        </p>
        {error && (
          <p className={controls.error} role="alert">
            {error}
          </p>
        )}
      </div>

      <div className={styles.headerActions}>
        <ConfirmDialog
          title={`Delete ${names.scene} ${place}?`}
          confirm="Delete"
          onConfirm={() => act(() => removeScene(projectId, scene))}
          trigger={(open) => (
            <button type="button" className={controls.secondary} onClick={open} disabled={busy || making} title={busy ? EDITS_WAIT : making ? MAKING : undefined}>
              Delete
            </button>
          )}
        >
          <p>Its script, shots and every take made for it are deleted for good, including paid ones. Other {names.scenes} keep their numbers.</p>
        </ConfirmDialog>
        <ConfirmDialog
          title={`Run scene ${scene}?`}
          confirm="Run"
          cancel="Not now"
          danger={false}
          onConfirm={() => act(() => runScene(projectId, scene, { action: "run_all" }))}
          trigger={(open) => (
            <button
              type="button"
              className={controls.primary}
              onClick={open}
              disabled={running || !summary.length || pending}
            >
              <Icon name="play" size={16} />
              {running ? "Running…" : summary.length ? `Run ${names.scene}` : "All done"}
            </button>
          )}
        >
          <p>This makes, step by step, everything that isn&apos;t made yet or is out of date:</p>
          <ul className={styles.summary}>
            {summary.map(({ label, count, cost }) => (
              <li key={label}>
                <span>{label}</span>
                <span>{count}</span>
                <span className={styles.summaryCost}>{cost}</span>
              </li>
            ))}
          </ul>
          {runCost && <p>That&apos;s {runCost}, at one take of each.</p>}
          {waiting.length > 0 && (
            <>
              <p>It stops before these, and what&apos;s made from them, until you do what they need:</p>
              <ul className={styles.waitingOnYou}>
                {waiting.map(({ output, needs }) => (
                  <li key={output}>
                    <span>{output}</span> {needs}
                  </li>
                ))}
              </ul>
            </>
          )}
          <p>
            {scripted
              ? "Videos cost the most. The run stops at the first step that fails."
              : "The script comes first; then each of its shots gets a voice, a keyframe and a video, which cost the most. The run stops at the first step that fails."}
          </p>
        </ConfirmDialog>
      </div>
    </header>
  );
}
