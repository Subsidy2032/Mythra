"use client";

import { useEffect, useId, useRef, useState } from "react";

import controls from "@/components/controls.module.css";
import { Icon } from "@/components/icon";
import type { Point, SetShape } from "@/lib/api";
import type { Change } from "@/lib/set";
import { toTenths } from "@/lib/staging";

import hand from "../../../hand-edits.module.css";
import { NumberField } from "../../../scenes/[n]/_editor/number-field";
import { focusIfLost } from "../../../use-hand-edits";
import styles from "./set.module.css";

/** To the millimetre, as the fields show what a model wrote. */
const shown = (length: number) => Number(length.toFixed(3));

/**
 * What there is to set of a piece of a set. name: what it's called among the others ("bar stool, 3 of 6"). fresh: it's
 * new, so its name is what's gone to. mostChars: how long that can be. turns: whether turning it makes a difference.
 * support: what it could be put on where it is, with how high that is. along: what can go along with it, and whether it
 * does. copies: how many pieces a set can hold, when a copy would be too many; null otherwise. onChange's gesture names a
 * run of changes of one of these, such as what's typed in a field.
 */
export function ThingFields({
  name,
  shape,
  fresh,
  mostChars,
  turns,
  support,
  along,
  copies,
  onChange,
  onTick,
  onCopy,
  onRemove,
}: {
  name: string;
  shape: SetShape;
  fresh: boolean;
  mostChars: number;
  turns: boolean;
  support: { name: string; height: number } | null;
  along: { index: number; name: string; colour: string; on: boolean }[];
  copies: number | null;
  onChange: (change: Change, gesture: string) => void;
  onTick: (index: number, on: boolean) => void;
  onCopy: () => void;
  onRemove: () => void;
}) {
  const heightRow = useRef<HTMLDivElement>(null);
  const taken = useRef(0);
  const take = (event: { timeStamp: number }) => (taken.current = event.timeStamp);
  const { center, size, kind, turn, colour, glow } = shape;
  const field = (label: string, value: number, to: (value: number) => Change | null, unit = "m", step = 0.05) => (
    <NumberField
      key={label}
      label={label}
      unit={unit}
      step={step}
      value={shown(value)}
      onChange={(typed) => {
        const change = typed === null ? null : to(typed);
        if (change) onChange(change, `${label}-${taken.current}`);
      }}
    />
  );
  // Nothing is as small as 0, which is also how 0.5 begins.
  const measure = (label: string, axis: number) =>
    field(label, size[axis], (length) =>
      length > 0 ? { size: size.map((each, side) => (side === axis ? length : each)) as Point } : null,
    );
  return (
    <fieldset className={`${hand.thing} ${controls.fields}`} onFocus={take} onPointerDown={take}>
      <legend>
        <span className={`${hand.colour} ${kind === "box" ? hand.square : ""}`} style={{ background: colour }} />{" "}
        <bdi>{name}</bdi>
      </legend>
      <Name
        value={shape.name}
        fresh={fresh}
        most={mostChars}
        onChange={(name) => onChange({ looks: { name } }, `name-${taken.current}`)}
      />
      <div className={hand.measures}>
        {field("From the left wall", center[0], (x) => ({ at: [x, center[1]] }))}
        {field("From the entrance", center[1], (y) => ({ at: [center[0], y] }))}
        {turns && field("Turned", turn, (degrees) => ({ turn: ((degrees % 360) + 360) % 360 }), "°", 5)}
      </div>
      {along.length > 0 && (
        <div className={styles.along} role="group" aria-label="Moved with it">
          <p>Moved with it, and copied and removed</p>
          <div className={hand.scope}>
            {along.map(({ index, name, colour, on }) => (
              <label key={index}>
                <input type="checkbox" checked={on} onChange={(event) => onTick(index, event.target.checked)} />
                <span>
                  <span className={hand.colour} style={{ background: colour }} /> <bdi>{name}</bdi>
                </span>
              </label>
            ))}
          </div>
        </div>
      )}
      <div className={hand.measures}>
        {kind === "box" ? [measure("Width", 0), measure("Depth", 1)] : measure("Across", 0)}
        {measure("Height", 2)}
      </div>
      <div ref={heightRow} className={hand.measures}>
        {field("Height over the floor", toTenths(center[2] - size[2] / 2), (height) => ({ height }))}
        {support && (
          <button
            type="button"
            className={`${controls.secondary} ${styles.onto}`}
            onClick={(event) => {
              onChange({ height: support.height }, `onto-${event.timeStamp}`);
              // On it, there's nothing to put it on any more.
              focusIfLost(() => heightRow.current?.querySelector("input") ?? null);
            }}
          >
            Put it on the&nbsp;<bdi>{support.name}</bdi>
          </button>
        )}
      </div>
      <div className={hand.measures}>
        <label>
          Color
          <input
            type="color"
            value={colour}
            onChange={({ target }) => onChange({ looks: { colour: target.value } }, `colour-${taken.current}`)}
          />
        </label>
        <div className={`${hand.scope} ${styles.lit}`}>
          <label>
            <input
              type="checkbox"
              checked={glow}
              onChange={(event) => onChange({ looks: { glow: event.target.checked } }, `glow-${event.timeStamp}`)}
            />
            Lit from inside
          </label>
        </div>
      </div>
      <p className={controls.hint}>
        What the place looks like in words wins over its colors. To change those words, describe the change in the
        set&apos;s takes.
      </p>
      <div className={styles.buttons}>
        <button type="button" className={controls.secondary} disabled={copies !== null} onClick={onCopy}>
          <Icon name="plus" size={16} />
          Copy
        </button>
        <button type="button" className={controls.secondary} onClick={onRemove}>
          Remove
        </button>
        {copies !== null && <small>{copies} at most</small>}
      </div>
    </fieldset>
  );
}

/**
 * What a piece is called. While it's typed it shows what was typed, and all but an empty name is passed on at once;
 * leaving it shows the name it has. fresh: gone to as it's shown, its words chosen so that typing takes their place.
 */
function Name({
  value,
  fresh,
  most,
  onChange,
}: {
  value: string;
  fresh: boolean;
  most: number;
  onChange: (name: string) => void;
}) {
  const field = useId();
  const input = useRef<HTMLInputElement>(null);
  const [typed, setTyped] = useState<string | null>(null);
  const [opensHere] = useState(fresh);
  useEffect(() => {
    if (!opensHere) return;
    input.current?.focus();
    input.current?.select();
  }, [opensHere]);
  return (
    <div className={styles.name}>
      <label htmlFor={field}>Name</label>
      <input
        ref={input}
        id={field}
        dir="auto"
        maxLength={most}
        value={typed ?? value}
        aria-describedby={`${field}-hint`}
        onFocus={() => setTyped(value)}
        onBlur={() => setTyped(null)}
        onChange={({ target }) => {
          setTyped(target.value);
          if (target.value.trim()) onChange(target.value);
        }}
      />
      <p id={`${field}-hint`} className={controls.hint}>
        The image model is told it: a bench named red stays red in words.
      </p>
    </div>
  );
}
