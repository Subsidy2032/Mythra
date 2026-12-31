"use client";

import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";

import { ConfirmDialog } from "@/components/confirm-dialog";
import controls from "@/components/controls.module.css";
import { useNames } from "@/components/names";
import { EDITS_WAIT } from "@/lib/scene-board";
import { placeLabel, placesFor, type OrderedScene } from "@/lib/scene-order";

import { moveScene } from "./actions";
import styles from "./project.module.css";
import { useRun } from "./use-run";

// What moves the scene once it's said where: directly after another, by number, or with null, first.
type Move = (after: number | null) => void;
const MovesContext = createContext<{ order: OrderedScene[]; ask: (scene: number, move: Move) => void }>({
  order: [],
  ask: () => {},
});

/**
 * For the project's scenes: has the buttons under them that move them (MoveScene) ask where to in one dialog, which
 * says what that changes. order: all the scenes, in order; film: whether the whole film was made, or is being made,
 * which then goes out of date. The dialog is outside the cards, since one that moves on the page would close it.
 */
export function SceneMoves({ order, film, children }: { order: OrderedScene[]; film: boolean; children: ReactNode }) {
  const names = useNames();
  // The scene being asked about, and the one it's to go after. Both are the scenes and not their places, which the page
  // can change while it asks.
  const [asked, setAsked] = useState<{ scene: number; after: number | null; move: Move } | null>(null);
  const ask = (scene: number, move: Move) => setAsked({ scene, after: placesFor(order, scene)[0].after, move });
  const place = order.findIndex(({ number }) => number === asked?.scene) + 1;
  const places = asked ? placesFor(order, asked.scene, asked.after) : [];
  const gone = places.some((each) => each.gone);
  return (
    <MovesContext.Provider value={{ order, ask }}>
      {children}
      {asked && place > 0 && order.length > 1 && (
        <ConfirmDialog
          title={`Move ${names.scene} ${place}`}
          confirm="Move"
          cancel="Keep it here"
          danger={false}
          onConfirm={() => asked.move(asked.after)}
          onClose={() => setAsked(null)}
        >
          <div className={`${controls.fields} ${styles.places}`}>
            <label>
              Where it goes
              <select
                // A refresh or Back mustn't put back what the state doesn't have (Fields start afresh in docs/client.md).
                autoComplete="off"
                value={asked.after ?? ""}
                onChange={({ target }) => setAsked({ ...asked, after: target.value === "" ? null : Number(target.value) })}
              >
                {places.map((each) => (
                  <option key={each.after ?? ""} value={each.after ?? ""}>
                    {placeLabel(each, names.scene)}
                  </option>
                ))}
              </select>
            </label>
          </div>
          {gone && (
            <p className={controls.error} role="alert">
              The {names.scene} it was to go after isn&apos;t there any more. Choose another place.
            </p>
          )}
          <p>
            The {names.scenes} are numbered by their places, so those it passes get other numbers. Everything made for
            them stays as it is.
          </p>
          <p>
            That goes for the scripts too, each written to follow the {names.scenes} that came before it then. Where the
            story no longer follows, write the script again on its {names.scene}&apos;s page.
          </p>
          {film && (
            <p>
              The whole {names.project} goes out of date. Making it again joins the {names.scenes} in their new order,
              without calling a model.
            </p>
          )}
        </ConfirmDialog>
      )}
    </MovesContext.Provider>
  );
}

/**
 * A button under a scene's card that moves the scene in the story (SceneMoves asks where to), and why it couldn't be
 * moved. Not there for the only scene, which has nowhere to go. busy: a script is being written, so it waits.
 */
export function MoveScene({ projectId, scene, busy }: { projectId: string; scene: number; busy: boolean }) {
  const names = useNames();
  const { order, ask } = useContext(MovesContext);
  const { pending, error, run } = useRun();
  const place = order.findIndex(({ number }) => number === scene) + 1;
  const button = useRef<HTMLButtonElement>(null);
  // The place it's moved from. Once the page shows it in its new one, or says why it wasn't moved, the keyboard's place
  // goes to it, and the browser scrolls there; but not if the person has gone on to something else meanwhile.
  const from = useRef<number | null>(null);
  useEffect(() => {
    if (pending || from.current === null || (from.current === place && !error)) return;
    from.current = null;
    if (!document.activeElement || document.activeElement === document.body) button.current?.focus();
  }, [pending, error, place]);
  const move = (after: number | null) => {
    from.current = place;
    run(() => moveScene(projectId, scene, after));
  };
  const alone = order.length < 2;
  if (alone && !error) return null;
  return (
    <div className={styles.move}>
      {!alone && (
        <button
          ref={button}
          type="button"
          className={controls.secondary}
          onClick={() => ask(scene, move)}
          disabled={pending || busy}
          title={busy ? EDITS_WAIT : undefined}
          aria-label={`Move ${names.scene} ${place}…`}
        >
          {pending ? "Moving…" : "Move…"}
        </button>
      )}
      {error && (
        <p className={controls.error} role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
