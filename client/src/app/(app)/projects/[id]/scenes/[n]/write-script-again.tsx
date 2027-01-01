"use client";

import { useState } from "react";

import { ConfirmDialog } from "@/components/confirm-dialog";
import controls from "@/components/controls.module.css";
import { Icon } from "@/components/icon";
import { useNames } from "@/components/names";

import { useRun } from "../../use-run";
import { writeScriptAgain } from "./actions";

/**
 * Writes the scene's script again, asking first about how long the scene should run (targetSeconds, null to leave it
 * to the story), so the new take can be written to another length without changing the direction first. outdated: the
 * script in use is out of date, so writing it again is what the scene needs ("run"); otherwise it's another take
 * ("redo"). queued: a script is being written already. price: what it costs, in a sentence.
 */
export function WriteScriptAgain({
  projectId,
  scene,
  targetSeconds,
  outdated,
  queued,
  price,
}: {
  projectId: string;
  scene: number;
  targetSeconds: number | null;
  outdated: boolean;
  queued: boolean;
  price: string;
}) {
  const names = useNames();
  const [draft, setDraft] = useState("");
  const { pending, error, run } = useRun();
  const label = outdated ? "Write it again" : "Write another take";
  return (
    <>
      <ConfirmDialog
        title={outdated ? "Write the script again?" : "Write another take of the script?"}
        confirm="Write it"
        cancel="Not now"
        danger={false}
        onConfirm={() =>
          run(() => writeScriptAgain(projectId, scene, outdated ? "run" : "redo", draft, targetSeconds))
        }
        trigger={(open) => (
          <button
            type="button"
            className={outdated ? controls.primary : controls.secondary}
            disabled={queued || pending}
            onClick={() => {
              setDraft(targetSeconds === null ? "" : String(targetSeconds));
              open();
            }}
          >
            <Icon name="redo" size={16} />
            {pending ? "Queuing…" : label}
          </button>
        )}
      >
        <div className={controls.fields}>
          <label>
            About how long should the {names.scene} run, in seconds? <span className={controls.optional}>optional</span>
            <input value={draft} onChange={(event) => setDraft(event.target.value)} inputMode="numeric" />
          </label>
        </div>
        <p className={controls.hint}>
          The text model writes a new take from the direction, the project&apos;s bible and the {names.scenes} before, its
          shots planned to add up to this length; empty leaves it to the story. The takes so far are kept. Changing the
          length changes it for the {names.scene}, as its direction does.
        </p>
        {price && <p>{price}</p>}
      </ConfirmDialog>
      {error && (
        <span className={controls.error} role="alert">
          {error}
        </span>
      )}
    </>
  );
}
