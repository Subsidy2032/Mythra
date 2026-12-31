"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type Dispatch,
  type ReactNode,
  type SetStateAction,
} from "react";

import { ConfirmDialog } from "@/components/confirm-dialog";
import controls from "@/components/controls.module.css";
import { useNames } from "@/components/names";
import { EDITS_WAIT } from "@/lib/scene-board";
import { placesFor, type OrderedScene } from "@/lib/scene-order";

import { moveScene } from "./actions";
import { PlaceField } from "./place-field";
import styles from "./project.module.css";
import { useRun } from "./use-run";

// What moves the scene once it's said where: directly after another, by number, or with null, first. place: its place as
// that's said.
type Move = (after: number | null, place: number) => void;
type Moves = {
  order: OrderedScene[];
  ask: (scene: number, move: Move) => void;
  /** Which scene is being moved, by number, or null once it was. */
  setMoving: Dispatch<SetStateAction<number | null>>;
};
// Scrolled further than this, in pixels, the person has gone on from the scene they moved.
const SCROLLED_ON = 40;
const MovesContext = createContext<Moves>({ order: [], ask: () => {}, setMoving: () => {} });

/** Brings what's said over the scenes in sight, since the person was at one further down. */
const showIt = (said: HTMLElement | null) => said?.scrollIntoView({ block: "nearest" });

/** The project's scenes, in order, as lists of places name them: one list for all that's under SceneMoves. */
export const useSceneOrder = () => useContext(MovesContext).order;

/**
 * For the project's scenes: has the buttons under them that move them (MoveScene) ask where to in one dialog, which
 * says what that changes. order: all the scenes, in order; film: whether the whole film was made, or is being made,
 * which then goes out of date. The dialog is outside the cards, since one that moves on the page would close it, and so
 * is what's said of a scene that isn't there any more, whose card goes.
 */
export function SceneMoves({ order, film, children }: { order: OrderedScene[]; film: boolean; children: ReactNode }) {
  const names = useNames();
  // The scene being asked about, and the one it's to go after. Both are the scenes and not their places, which the page
  // can change while it asks.
  const [asked, setAsked] = useState<{ scene: number; after: number | null; move: Move } | null>(null);
  const [moving, setMoving] = useState<number | null>(null);
  // The scene that couldn't be moved, since it was gone, or was the only one left. Said for as long as that's so.
  const [lost, setLost] = useState<{ scene: number; alone: boolean } | null>(null);
  const ask = (scene: number, move: Move) => {
    setLost(null);
    setMoving(null);
    setAsked({ scene, after: placesFor(order, scene)[0].after, move });
  };
  const place = order.findIndex(({ number }) => number === asked?.scene) + 1;
  // Deleted elsewhere while it was asked about, or before it was moved.
  const gone = (scene: number | null | undefined) => scene != null && !order.some(({ number }) => number === scene);
  const [was] = [asked?.scene, moving].filter(gone);
  if (was != null) {
    setAsked(null);
    setMoving(null);
    setLost({ scene: was, alone: false });
  } else if (asked && order.length < 2) {
    setAsked(null);
    setLost({ scene: asked.scene, alone: true });
  } else if (lost && (lost.alone ? order.length > 1 : !gone(lost.scene))) {
    setLost(null);
  }
  return (
    <MovesContext.Provider value={{ order, ask, setMoving }}>
      {lost && (
        <p ref={showIt} className={`${controls.error} ${styles.lost}`} role="alert">
          {lost.alone
            ? `There's no other ${names.scene} any more, so it has nowhere to go.`
            : `The ${names.scene} you were moving isn't there any more.`}
        </p>
      )}
      {children}
      {asked && place > 0 && order.length > 1 && (
        <ConfirmDialog
          title={`Move ${names.scene} ${place}`}
          confirm="Move"
          cancel="Keep it here"
          danger={false}
          onConfirm={() => asked.move(asked.after, place)}
          onClose={() => setAsked(null)}
        >
          <div className={`${controls.fields} ${styles.placeQuestion}`}>
            <PlaceField
              places={placesFor(order, asked.scene, asked.after)}
              value={asked.after}
              onChange={(where) => where !== "end" && setAsked({ ...asked, after: where })}
            />
          </div>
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
  const { order, ask, setMoving } = useContext(MovesContext);
  // Not another's, moved since.
  const ended = useCallback((moved: number) => setMoving((now) => (now === moved ? null : now)), [setMoving]);
  const { pending, error, run } = useRun();
  const place = order.findIndex(({ number }) => number === scene) + 1;
  const button = useRef<HTMLButtonElement>(null);
  // The place it's moved from, and how far down the page was. Once the page shows it in its new one, or says why it
  // wasn't moved, the keyboard's place goes to it, and the browser scrolls there; but not if the person has gone on to
  // something else meanwhile, or scrolled on to another scene.
  const from = useRef<{ place: number; scrolled: number } | null>(null);
  useEffect(() => {
    if (pending || from.current === null || (from.current.place === place && !error)) return;
    if (error) ended(scene);
    const preventScroll = Math.abs(window.scrollY - from.current.scrolled) > SCROLLED_ON;
    from.current = null;
    if (!document.activeElement || document.activeElement === document.body) button.current?.focus({ preventScroll });
  }, [pending, error, place, scene, ended]);
  const move: Move = (after, leaves) => {
    from.current = { place: leaves, scrolled: window.scrollY };
    setMoving(scene);
    run(() => moveScene(projectId, scene, after), () => ended(scene));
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
