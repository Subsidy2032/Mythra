"use client";

import type { Placement } from "@/lib/api";

import hand from "../../../hand-edits.module.css";
import styles from "./staging.module.css";

/**
 * Whether someone stands or sits, and how high. heights: those they can sit at, with what's that high. at: when it was
 * pressed, which tells one press from another.
 */
export function Pose({
  name,
  placed,
  heights,
  onPose,
  onHeight,
}: {
  name: string;
  placed: Placement;
  heights: { height: number; seats: string[] }[];
  onPose: (pose: Placement["pose"], at: number) => void;
  onHeight: (height: number, at: number) => void;
}) {
  const seat = placed.seat_height;
  // One the set had, before it was changed in another tab.
  const known = heights.some(({ height }) => height === seat) ? heights : [{ height: seat, seats: [] }, ...heights];
  return (
    <div className={styles.pose}>
      <div className={hand.ways} role="group" aria-label={`How ${name} is`}>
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
  );
}
