"use client";

import { useRef } from "react";

import styles from "./staging.module.css";

/** A value set by a slider, said beside its name (shown). onChange's gesture is one movement of it, or a run of keys. */
export function Slider({
  label,
  value,
  range: [min, max],
  step,
  shown,
  onChange,
}: {
  label: string;
  value: number;
  range: [number, number];
  step: number;
  shown: (value: number) => string;
  onChange: (value: number, gesture: string) => void;
}) {
  const taken = useRef(0);
  return (
    <label className={styles.slider}>
      <span>
        {/* Read out as the slider's value, so it isn't part of its name. */}
        {label} <span aria-hidden="true">{shown(value)}</span>
      </span>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        aria-valuetext={shown(value)}
        onPointerDown={(event) => (taken.current = event.timeStamp)}
        onFocus={(event) => (taken.current = event.timeStamp)}
        onChange={(event) => onChange(Number(event.target.value), `${label}-${taken.current}`)}
      />
    </label>
  );
}
