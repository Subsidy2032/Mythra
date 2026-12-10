"use client";

import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";

import controls from "@/components/controls.module.css";
import { useNames } from "@/components/names";
import { useSceneLabels } from "@/components/numbering";
import type { SaveState } from "@/lib/action-errors";
import type { Cut, CutKind, Editing } from "@/lib/api";
import { EDITS_WAIT } from "@/lib/scene-board";
import { CUT_KINDS, cutLabel, edgeDraft, edgesLabel } from "@/lib/transitions";

import { saveCut, saveEdges } from "./actions";
import styles from "./scene.module.css";

/** What changing a transition or an edge makes again, with what the workflow calls a scene. */
const changes = (scene: string) => `Only the captions and the whole ${scene} change; nothing is made again.`;

/** Runs a save, then shows its error or closes the form; the page refreshes to show what changed. */
function useSave() {
  const router = useRouter();
  const [pending, startPending] = useTransition();
  const [error, setError] = useState<string | null>(null);
  function save(action: () => Promise<SaveState>, then: () => void) {
    startPending(async () => {
      const result = await action();
      setError(result?.error ?? null);
      if (!result?.error) {
        then();
        router.refresh();
      }
    });
  }
  return { pending, error, setError, save };
}

/**
 * The row between two shots of the storyboard, saying how the shot (by its ID) follows the one before it, and changing
 * that. columns: how many columns the board has. maxSeconds: the longest a transition can be. busy: a script is
 * being written, so it waits.
 */
export function CutRow({
  projectId,
  scene,
  busy,
  shot,
  cut,
  columns,
  maxSeconds,
}: {
  projectId: string;
  scene: number;
  busy: boolean;
  shot: string;
  cut: Cut | undefined;
  columns: number;
  maxSeconds: number;
}) {
  const names = useNames();
  const [open, setOpen] = useState(false);
  const [kind, setKind] = useState<CutKind>(cut?.kind ?? "cut");
  const [seconds, setSeconds] = useState(String(cut?.seconds ?? 0.5));
  const { pending, error, setError, save } = useSave();
  const labels = useSceneLabels();
  const name = `Transition into ${labels.shot(shot)}`;
  return (
    <tr className={styles.cutRow}>
      <td colSpan={columns}>
        {open ? (
          <form
            className={`${styles.cutForm} ${controls.fields}`}
            aria-label={name}
            noValidate
            onSubmit={(event) => {
              event.preventDefault();
              save(() => saveCut(projectId, scene, shot, kind, seconds, maxSeconds), () => setOpen(false));
            }}
          >
            <fieldset className={styles.cutKinds}>
              <legend>{name}</legend>
              {CUT_KINDS.map((each) => (
                <label key={each.kind} title={each.hint}>
                  <input type="radio" name={`cut-${shot}`} checked={kind === each.kind} onChange={() => setKind(each.kind)} />
                  {each.label}
                </label>
              ))}
            </fieldset>
            {kind !== "cut" && (
              <label className={styles.cutSeconds}>
                Seconds
                <input
                  type="number"
                  min={0.1}
                  max={maxSeconds}
                  step={0.1}
                  value={seconds}
                  onChange={(event) => setSeconds(event.target.value)}
                />
              </label>
            )}
            <p className={controls.hint}>
              {CUT_KINDS.find((each) => each.kind === kind)?.hint} {changes(names.scene)}
            </p>
            <div className={styles.directionActions}>
              <button type="button" className={controls.secondary} onClick={() => setOpen(false)}>
                Cancel
              </button>
              <button type="submit" className={controls.primary} disabled={pending || busy} title={busy ? EDITS_WAIT : undefined}>
                {pending ? "Saving…" : "Save"}
              </button>
            </div>
            {error && (
              <p className={controls.error} role="alert">
                {error}
              </p>
            )}
          </form>
        ) : (
          <button
            type="button"
            className={styles.cutButton}
            aria-label={`${name}: ${cutLabel(cut)}`}
            onClick={() => {
              setKind(cut?.kind ?? "cut");
              setSeconds(String(cut?.seconds ?? 0.5));
              setError(null);
              setOpen(true);
            }}
          >
            {cutLabel(cut)}
          </button>
        )}
      </td>
    </tr>
  );
}

/**
 * How the scene opens and ends (its fades and the black before and after it), and changing that. maxFade and
 * maxBlack: the longest each can be. busy: a script is being written, so it waits.
 */
export function EdgesForm({
  projectId,
  scene,
  busy,
  editing,
  maxFade,
  maxBlack,
}: {
  projectId: string;
  scene: number;
  busy: boolean;
  editing: Editing;
  maxFade: number;
  maxBlack: number;
}) {
  const names = useNames();
  const [open, setOpen] = useState(false);
  const starting = () => {
    const [opening, ending] = [edgeDraft(editing.opening), edgeDraft(editing.ending)];
    return { fadeIn: opening.fade, blackBefore: opening.black, fadeOut: ending.fade, blackAfter: ending.black };
  };
  const [draft, setDraft] = useState(starting);
  const { pending, error, setError, save } = useSave();
  const field = (key: keyof typeof draft, label: string, max: number) => (
    <label>
      {label}
      <input
        type="number"
        min={0}
        max={max}
        step={0.1}
        placeholder="0"
        value={draft[key]}
        onChange={(event) => setDraft({ ...draft, [key]: event.target.value })}
      />
    </label>
  );
  if (!open) {
    return (
      <p className={styles.edges}>
        <span>{edgesLabel(editing)}</span>
        <button
          type="button"
          className={styles.link}
          onClick={() => {
            setDraft(starting());
            setError(null);
            setOpen(true);
          }}
        >
          Change how it opens and ends
        </button>
      </p>
    );
  }
  return (
    <form
      className={`${styles.edgesForm} ${controls.fields}`}
      aria-label={`How the ${names.scene} opens and ends`}
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        save(() => saveEdges(projectId, scene, draft, { maxFade, maxBlack }), () => setOpen(false));
      }}
    >
      <div className={styles.edgesFields}>
        {field("blackBefore", "Black before, seconds", maxBlack)}
        {field("fadeIn", "Fade in, seconds", maxFade)}
        {field("fadeOut", "Fade out, seconds", maxFade)}
        {field("blackAfter", "Black after, seconds", maxBlack)}
      </div>
      <p className={controls.hint}>
        Fades go over the first and last shot; black adds to the {names.scene}&apos;s length. A commercial usually ends on a fade
        to black. {changes(names.scene)}
      </p>
      <div className={styles.directionActions}>
        <button type="button" className={controls.secondary} onClick={() => setOpen(false)}>
          Cancel
        </button>
        <button type="submit" className={controls.primary} disabled={pending || busy} title={busy ? EDITS_WAIT : undefined}>
          {pending ? "Saving…" : "Save"}
        </button>
      </div>
      {error && (
        <p className={controls.error} role="alert">
          {error}
        </p>
      )}
    </form>
  );
}
