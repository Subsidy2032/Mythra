import { useRef } from "react";

import controls from "@/components/controls.module.css";
import type { Point, SetSign } from "@/lib/api";
import { wallOf } from "@/lib/set";
import { toTenths } from "@/lib/staging";

import hand from "../../../hand-edits.module.css";
import { NumberField } from "../../../scenes/[n]/_editor/number-field";
import styles from "./set.module.css";
import { shown } from "./thing-fields";

const WALLS = { left: "the left wall", right: "the right wall", back: "the back wall", front: "the entrance's wall" };

/**
 * What there is to set of a sign on a set's wall: how far along it, how high, and whether it's lit. What's on it stays the
 * piece of the image it's cut out of. drawn: whether there's that image to draw it with. Each change says
 * how it is then, and its gesture names a run of changes of one of these.
 */
export function SignFields({
  sign,
  drawn,
  onMove,
  onLit,
  onRemove,
}: {
  sign: SetSign;
  drawn: boolean;
  onMove: (to: Point, gesture: string) => void;
  onLit: (glow: boolean, gesture: string) => void;
  onRemove: () => void;
}) {
  const taken = useRef(0);
  const take = (event: { timeStamp: number }) => (taken.current = event.timeStamp);
  const { name, wall, at, size: [, height], glow } = sign;
  const { along } = wallOf(sign);
  const field = (label: string, value: number, onChange: (value: number, gesture: string) => void) => (
    <NumberField
      label={label}
      unit="m"
      step={0.05}
      value={shown(value)}
      onChange={(typed) => typed !== null && onChange(typed, `${label}-${taken.current}`)}
    />
  );
  return (
    <fieldset className={`${hand.thing} ${controls.fields}`} onFocus={take} onPointerDown={take}>
      <legend>
        <bdi>{name}</bdi>
      </legend>
      <p className={controls.hint}>
        A sign on {WALLS[wall]}, cut out of one of the place&apos;s images.
        {!drawn && " That image has no take in use, so it isn't drawn."}
      </p>
      <div className={hand.measures}>
        {field(along === 0 ? "From the left wall" : "From the entrance", at[along], (to, gesture) =>
          onMove(along === 0 ? [to, at[1], at[2]] : [at[0], to, at[2]], gesture),
        )}
        {field("Height over the floor", toTenths(at[2] - height / 2), (to, gesture) =>
          onMove([at[0], at[1], toTenths(to + height / 2)], gesture),
        )}
        <div className={`${hand.scope} ${styles.lit}`}>
          <label>
            <input type="checkbox" checked={glow} onChange={(event) => onLit(event.target.checked, `lit-${event.timeStamp}`)} />
            Lit from inside
          </label>
        </div>
      </div>
      <div className={styles.buttons}>
        <button type="button" className={controls.secondary} onClick={onRemove}>
          Remove
        </button>
      </div>
    </fieldset>
  );
}
