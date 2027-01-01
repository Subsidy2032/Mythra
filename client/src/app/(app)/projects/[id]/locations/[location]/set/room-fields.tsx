import { useId, useRef } from "react";

import controls from "@/components/controls.module.css";
import type { LocationParts, LocationSet, Point } from "@/lib/api";

import hand from "../../../hand-edits.module.css";
import { NumberField } from "../../../scenes/[n]/_editor/number-field";
import styles from "./set.module.css";
import { shown } from "./thing-fields";

const SIDES = ["Width", "Depth", "Height"];
const SURFACES = [["walls", "Walls"], ["ceiling", "Ceiling"], ["floor", "Floor"]] as const;

/**
 * What there is to set of a set's room itself: its size, its colors, and what the place looks like, in the words the image
 * model is told (look), of at most mostChars characters. Each change says how it is then, and its gesture names a run of
 * changes of one of these, such as what's typed in a field.
 */
export function RoomFields({
  room,
  look,
  mostChars,
  onSize,
  onColour,
  onLook,
}: {
  room: LocationParts["room"];
  look: string;
  mostChars: number;
  onSize: (size: Point, gesture: string) => void;
  onColour: (surface: keyof LocationSet["surfaces"], colour: string, gesture: string) => void;
  onLook: (look: string, gesture: string) => void;
}) {
  const field = useId();
  const taken = useRef(0);
  const take = (event: { timeStamp: number }) => (taken.current = event.timeStamp);
  return (
    <fieldset className={`${hand.thing} ${controls.fields}`} onFocus={take} onPointerDown={take}>
      <legend>The room</legend>
      <div className={hand.measures}>
        {SIDES.map((label, side) => (
          <NumberField
            key={label}
            label={label}
            unit="m"
            step={0.1}
            value={shown(room.size[side])}
            onChange={(typed) => {
              // Nothing is as small as 0, which is also how 0.5 begins.
              if (!typed || typed < 0) return;
              onSize(room.size.map((each, axis) => (axis === side ? typed : each)) as Point, `${label}-${taken.current}`);
            }}
          />
        ))}
      </div>
      <p className={controls.hint}>
        It&apos;s measured from the left wall and the entrance, which stay where they are. What&apos;s at a wall that moves, or
        hangs from the ceiling, goes along.
      </p>
      <div className={hand.measures}>
        {SURFACES.map(([surface, label]) => (
          <label key={surface}>
            {label}
            <input
              type="color"
              value={room[surface]}
              onChange={({ target }) => onColour(surface, target.value, `${surface}-${taken.current}`)}
            />
          </label>
        ))}
      </div>
      <div className={styles.look}>
        <label htmlFor={field}>What the place looks like</label>
        <p id={`${field}-hint`} className={controls.hint}>
          The image model is told these words, and they win over the colors.
        </p>
        <textarea
          id={field}
          dir="auto"
          rows={4}
          maxLength={mostChars}
          value={look}
          aria-describedby={`${field}-hint`}
          onChange={({ target }) => onLook(target.value, `look-${taken.current}`)}
        />
      </div>
    </fieldset>
  );
}
