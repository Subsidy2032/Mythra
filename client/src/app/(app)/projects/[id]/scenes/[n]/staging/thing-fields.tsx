"use client";

import { useRef, type ReactNode } from "react";

import controls from "@/components/controls.module.css";
import type { PlacedProp, Point } from "@/lib/api";
import { underside } from "@/lib/staged-things";

import hand from "../../../hand-edits.module.css";
import { NumberField } from "../_editor/number-field";
import { Pose } from "./pose";
import { Slider } from "./slider";
import styles from "./staging.module.css";

/** How an extra stands or sits. What it's given is as in Pose. */
export function ExtraFields({
  name,
  colour,
  onRemove,
  ...pose
}: Parameters<typeof Pose>[0] & { colour: string; onRemove: () => void }) {
  return (
    <Fields name={name} colour={colour} onRemove={onRemove}>
      <Pose name={name} {...pose} />
      <p className={controls.hint}>
        They&apos;re in every staged shot: adding, changing or removing them puts each one&apos;s keyframe out of date.
      </p>
    </Fields>
  );
}

/**
 * A placed prop's size, how high it stands and its colour. room: the set's width, depth and height. mustMatch: it's a
 * real object that must look as it is. gesture names a run of changes of one of these, such as what's typed in a field.
 */
export function PropFields({
  name,
  prop,
  room,
  mustMatch,
  onSize,
  onRaise,
  onColour,
  onRemove,
}: {
  name: string;
  prop: PlacedProp;
  room: Point;
  mustMatch: boolean;
  onSize: (size: Point, gesture: string) => void;
  onRaise: (height: number, gesture: string) => void;
  onColour: (colour: string, gesture: string) => void;
  onRemove: () => void;
}) {
  const taken = useRef(0);
  const take = (event: { timeStamp: number }) => (taken.current = event.timeStamp);
  return (
    <Fields name={name} colour={prop.colour} box onRemove={onRemove}>
      <div className={hand.measures} onFocus={take} onPointerDown={take}>
        {["Width", "Depth", "Height"].map((label, axis) => (
          <NumberField
            key={label}
            label={label}
            unit="m"
            step={0.05}
            value={Number(prop.size[axis].toFixed(3))}
            onChange={(length) => {
              // Nothing is as small as 0, which is also how 0.5 begins.
              if (length === null || length <= 0) return;
              const size = prop.size.map((each, side) => (side === axis ? length : each)) as Point;
              onSize(size, `${label}-${taken.current}`);
            }}
          />
        ))}
        <label>
          Color
          <input type="color" value={prop.colour} onChange={({ target }) => onColour(target.value, `colour-${taken.current}`)} />
        </label>
      </div>
      <Slider
        label="Height over the floor"
        value={underside(prop)}
        range={[0, Math.max(room[2] - prop.size[2], 0)]}
        step={0.01}
        shown={(value) => `${value.toFixed(2)} m`}
        onChange={onRaise}
      />
      {mustMatch && (
        <p className={styles.caution}>
          This prop must match its picture, which isn&apos;t sent with a staging: it would be drawn from this box and its
          name alone. It&apos;s better left out.
        </p>
      )}
      <p className={controls.hint}>
        It&apos;s in every staged shot: adding, changing or removing it puts each one&apos;s plate and keyframe out of date.
      </p>
    </Fields>
  );
}

/** What there is to set of something that's in every shot, and "Remove", which Undo takes back. */
function Fields({
  name,
  colour,
  box = false,
  onRemove,
  children,
}: {
  name: string;
  colour: string;
  box?: boolean;
  onRemove: () => void;
  children: ReactNode;
}) {
  return (
    <fieldset className={`${hand.thing} ${controls.fields}`}>
      <legend>
        <span className={`${hand.colour} ${box ? hand.square : ""}`} style={{ background: colour }} /> <bdi>{name}</bdi> in
        every shot
      </legend>
      {children}
      <button type="button" className={controls.secondary} onClick={onRemove}>
        Remove
      </button>
    </fieldset>
  );
}
