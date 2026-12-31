"use client";

import { useEffect, useRef, useState } from "react";

import { ConfirmDialog } from "@/components/confirm-dialog";
import controls from "@/components/controls.module.css";
import { useNames } from "@/components/names";
import { EDITS_WAIT } from "@/lib/scene-board";
import type { ScenePlace } from "@/lib/scene-order";

import { moveScene } from "./actions";
import styles from "./project.module.css";
import { useRun } from "./use-run";

/**
 * A button that moves a scene in the story, under its card: it asks where to first, and says what that changes. place:
 * its place now, which people number it by; places: those it can be moved to (placesFor); film: whether the whole film
 * was made, which then goes out of date; busy: a script is being written, so it waits.
 */
export function MoveScene({
  projectId,
  scene,
  place,
  places,
  film,
  busy,
}: {
  projectId: string;
  scene: number;
  place: number;
  places: ScenePlace[];
  film: boolean;
  busy: boolean;
}) {
  const names = useNames();
  const { pending, error, run } = useRun();
  // The scene it's to go before, and not which of the places: the page can show others while it asks.
  const [before, setBefore] = useState(places[0].before);
  const chosen = places.find((each) => each.before === before) ?? places[0];
  const button = useRef<HTMLButtonElement>(null);
  // The place it left. Once the page shows it in its new one, the keyboard's place goes there with it, and so the
  // browser scrolls to it.
  const left = useRef<number | null>(null);
  useEffect(() => {
    if (pending || left.current === null || left.current === place) return;
    left.current = null;
    button.current?.focus();
  }, [pending, place]);
  const move = () =>
    run(
      () => moveScene(projectId, scene, chosen.before),
      () => {
        left.current = place;
      },
    );
  return (
    <div className={styles.move}>
      <ConfirmDialog
        title={`Move ${names.scene} ${place}`}
        confirm="Move"
        cancel="Keep it here"
        danger={false}
        onConfirm={move}
        trigger={(open) => (
          <button
            ref={button}
            type="button"
            className={controls.secondary}
            onClick={() => {
              setBefore(places[0].before);
              open();
            }}
            disabled={pending || busy}
            title={busy ? EDITS_WAIT : undefined}
            aria-label={`Move ${names.scene} ${place}…`}
          >
            {pending ? "Moving…" : "Move…"}
          </button>
        )}
      >
        <div className={controls.fields}>
          <label>
            Where it goes
            <select
              // A refresh or Back mustn't put back what the state doesn't have (Fields start afresh in docs/client.md).
              autoComplete="off"
              value={chosen.before ?? ""}
              onChange={(event) => setBefore(event.target.value === "" ? null : Number(event.target.value))}
            >
              {places.map((each) => (
                <option key={each.before ?? ""} value={each.before ?? ""}>
                  {each.after
                    ? `After ${names.scene} ${each.after.place}${each.after.what ? `: ${each.after.what}` : ""}`
                    : "First"}
                </option>
              ))}
            </select>
          </label>
        </div>
        <p>
          The {names.scenes} are numbered by their places, so those it passes get other numbers. Everything made for them
          stays as it is.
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
      {error && (
        <p className={controls.error} role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
