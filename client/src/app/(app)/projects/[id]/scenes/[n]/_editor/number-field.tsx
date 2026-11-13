"use client";

import { useId, useState } from "react";

/**
 * A number typed into the editor, in seconds or dB. While it's being typed it shows what was typed, and every number
 * that can be read is passed on at once, so the timeline follows; leaving it shows the value as it was kept (the editor
 * holds values to what fits). empty: what an empty field means, shown as its placeholder; without it, an empty field
 * changes nothing. onChange gets null for an empty field that has a meaning.
 */
export function NumberField({
  label,
  value,
  onChange,
  unit = "s",
  step = 0.1,
  min,
  max,
  empty,
  disabled,
}: {
  label: string;
  value: number | null;
  onChange: (value: number | null) => void;
  unit?: string;
  step?: number;
  min?: number;
  max?: number;
  empty?: string;
  disabled?: boolean;
}) {
  const id = useId();
  // What's typed, while the field has the focus.
  const [typed, setTyped] = useState<string | null>(null);
  const shown = typed ?? (value === null ? "" : String(value));
  return (
    <label htmlFor={id}>
      {label}
      <span>
        <input
          id={id}
          type="number"
          inputMode="decimal"
          step={step}
          min={min}
          max={max}
          value={shown}
          placeholder={empty}
          disabled={disabled}
          onFocus={() => setTyped(shown)}
          onBlur={() => setTyped(null)}
          onChange={(event) => {
            const text = event.target.value;
            setTyped(text);
            if (!text.trim()) {
              if (empty !== undefined) onChange(null);
              return;
            }
            const number = Number(text);
            if (Number.isFinite(number)) onChange(number);
          }}
        />
        <small>{unit}</small>
      </span>
    </label>
  );
}
