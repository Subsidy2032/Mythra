"use client";

import { useId } from "react";

import controls from "@/components/controls.module.css";
import type { Placement } from "@/lib/api";

import styles from "./staging.module.css";

/**
 * How someone in a shot stands or sits, and what moving them goes for. heights: those they can sit at, with what's that
 * high. together: what the shots that have them at the same spot are called, all at once, or null when it's this one
 * alone and there's nothing to choose; only: whether it's this one alone all the same. cameras: what the shots are
 * called whose cameras are on them, or null for none; along: whether those go along. onBack: puts them back where the
 * cast has them, for a shot that has them elsewhere. at: when it was pressed, which tells one press from another.
 */
export function PersonFields({
  name,
  colour,
  placed,
  heights,
  shot,
  together,
  only,
  onOnly,
  cameras,
  along,
  onAlong,
  onPose,
  onHeight,
  onBack,
}: {
  name: string;
  colour: string;
  placed: Placement;
  heights: { height: number; seats: string[] }[];
  shot: string;
  together: string | null;
  only: boolean;
  onOnly: (only: boolean) => void;
  cameras: string | null;
  along: boolean;
  onAlong: (along: boolean) => void;
  onPose: (pose: Placement["pose"], at: number) => void;
  onHeight: (height: number, at: number) => void;
  onBack: ((at: number) => void) | null;
}) {
  const scope = useId();
  const seat = placed.seat_height;
  // One the set had, before it was changed in another tab.
  const known = heights.some(({ height }) => height === seat) ? heights : [{ height: seat, seats: [] }, ...heights];
  return (
    <fieldset className={`${styles.who} ${controls.fields}`}>
      <legend>
        <span className={styles.colour} style={{ background: colour }} /> <bdi>{name}</bdi> in {shot}
      </legend>
      <div className={styles.pose}>
        <div className={styles.ways} role="group" aria-label={`How ${name} is`}>
          {(["standing", "sitting"] as const).map((pose) => (
            <button
              key={pose}
              type="button"
              aria-pressed={placed.pose === pose}
              onClick={(event) => placed.pose !== pose && onPose(pose, event.timeStamp)}
            >
              {pose === "standing" ? "Standing" : "Sitting"}
            </button>
          ))}
        </div>
        {placed.pose === "sitting" && (
          <label>
            <span>Seat height</span>
            <select value={seat} onChange={(event) => onHeight(Number(event.target.value), event.timeStamp)}>
              {known.map(({ height, seats }) => (
                <option key={height} value={height}>
                  {[`${height.toFixed(2)} m`, ...seats].join(", ")}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      {together !== null && (
        <div className={styles.scope} role="radiogroup" aria-label={`Where ${name} is moved`}>
          <label>
            <input type="radio" name={scope} checked={!only} onChange={() => onOnly(false)} />
            In {together}
          </label>
          <label>
            <input type="radio" name={scope} checked={only} onChange={() => onOnly(true)} />
            Only in {shot}
          </label>
        </div>
      )}
      {cameras !== null && (
        <div className={styles.scope}>
          <label>
            <input type="checkbox" checked={along} onChange={(event) => onAlong(event.target.checked)} />
            And the {cameras.startsWith("Shots") ? "cameras" : "camera"} on them ({cameras})
          </label>
        </div>
      )}
      {onBack && (
        <button type="button" className={controls.secondary} onClick={(event) => onBack(event.timeStamp)}>
          Back to their place at the start
        </button>
      )}
    </fieldset>
  );
}
