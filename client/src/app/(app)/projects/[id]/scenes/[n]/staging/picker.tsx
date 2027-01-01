"use client";

import { useEffect, useEffectEvent, useId, useRef, useState, type KeyboardEvent, type RefObject } from "react";

import { Icon } from "@/components/icon";
import type { BoxPart } from "@/lib/api";
import type { Thing } from "@/lib/staging";

import hand from "../../../hand-edits.module.css";
import { CAMERA } from "../../../plan";
import styles from "./staging.module.css";

/** What's new in a scene: someone in the background, or one of these props, by ID. */
export type New = { prop: string | null };

/**
 * What can be moved, one of it chosen, in one row, which scrolls once it's too long; and "Add", which stays beside it.
 * The row is one stop for the keyboard, at what's chosen, so that its handles on the plan are close after it however many
 * people there are; the arrow keys go along it.
 * camera: the camera's button, which the page gives the focus when what had it is gone. left: the props that aren't
 * placed yet. full: whether there are as many extras, or as many props, as there can be (most).
 */
export function Picker({
  things,
  chosen,
  onChoose,
  camera,
  left,
  full,
  most,
  onAdd,
}: {
  things: Thing[];
  chosen: string;
  onChoose: (key: string) => void;
  camera: RefObject<HTMLButtonElement | null>;
  left: BoxPart[];
  full: { extras: boolean; props: boolean };
  most: number;
  onAdd: (added: New) => void;
}) {
  const row = useRef<HTMLDivElement>(null);
  // What's added is chosen, and its button gets the focus: its handles on the plan are close after it.
  const added = useRef(false);
  useEffect(() => {
    const button = row.current?.querySelector<HTMLElement>("[aria-pressed=true]");
    if (!row.current || !button) return;
    // Scrolled to in the row, also when it's chosen on the plan, and never on the page.
    // Widths are told in whole pixels, so its end can be one farther.
    const [start, end] = [button.offsetLeft, button.offsetLeft + button.offsetWidth + 1];
    const { scrollLeft, clientWidth } = row.current;
    if (start < scrollLeft) row.current.scrollLeft = start;
    else if (end > scrollLeft + clientWidth) row.current.scrollLeft = end - clientWidth;
    if (added.current) button.focus({ preventScroll: true });
    added.current = false;
  }, [chosen]);
  /** Goes to the button before or after the one that has the focus, or to the first or the last. */
  function along(event: KeyboardEvent<HTMLDivElement>) {
    const buttons = [...event.currentTarget.querySelectorAll("button")];
    const at = buttons.indexOf(event.target as HTMLButtonElement);
    const to = { ArrowLeft: at - 1, ArrowRight: at + 1, Home: 0, End: buttons.length - 1 }[event.key];
    if (to === undefined || event.ctrlKey || event.altKey || event.metaKey) return;
    event.preventDefault();
    buttons[(to + buttons.length) % buttons.length].focus();
  }
  const button = (key: string) => ({
    ...{ type: "button" as const, tabIndex: chosen === key ? 0 : -1, "aria-pressed": chosen === key },
    onClick: () => onChoose(key),
  });
  return (
    <div className={styles.picker}>
      <div ref={row} className={styles.things} role="toolbar" aria-label="What to move" onKeyDown={along}>
        <button ref={camera} {...button(CAMERA)}>
          <Icon name="video" size={16} />
          Camera
        </button>
        {things.map(({ key, name, colour, size }) => (
          <button key={key} {...button(key)}>
            <span className={`${hand.colour} ${size ? hand.square : ""}`} style={{ background: colour }} />
            <bdi>{name}</bdi>
          </button>
        ))}
      </div>
      <Add
        left={left}
        full={full}
        most={most}
        onAdd={(what) => {
          added.current = true;
          onAdd(what);
        }}
      />
    </div>
  );
}

/** A button that opens the list of what can be added, over the plan. */
function Add({
  left,
  full,
  most,
  onAdd,
}: {
  left: BoxPart[];
  full: { extras: boolean; props: boolean };
  most: number;
  onAdd: (added: New) => void;
}) {
  const list = useId();
  const around = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  // Put away by Escape, and by a press or the focus going anywhere else.
  const elsewhere = useEffectEvent((event: Event) => {
    if (!around.current?.contains(event.target as Node)) setOpen(false);
  });
  useEffect(() => {
    if (!open) return;
    const away = (event: Event) => elsewhere(event);
    document.addEventListener("pointerdown", away);
    document.addEventListener("focusin", away);
    return () => {
      document.removeEventListener("pointerdown", away);
      document.removeEventListener("focusin", away);
    };
  }, [open]);
  const add = (prop: string | null) => {
    setOpen(false);
    onAdd({ prop });
  };
  // Clear of the bar at the bottom, on a phone.
  const opened = useRef<HTMLDivElement>(null);
  useEffect(() => {
    opened.current?.scrollIntoView({ block: "nearest" });
  }, [open]);
  const atMost = <small>{most} at most</small>;
  return (
    <div
      ref={around}
      className={styles.add}
      onKeyDown={(event) => {
        if (!open || event.key !== "Escape") return;
        setOpen(false);
        button.current?.focus();
      }}
    >
      <button ref={button} type="button" aria-expanded={open} aria-controls={open ? list : undefined} onClick={() => setOpen(!open)}>
        <Icon name="plus" size={16} />
        Add
      </button>
      {open && (
        <div ref={opened} id={list} role="group" aria-label="What to add">
          <button type="button" disabled={full.extras} onClick={() => add(null)}>
            <Icon name="character" size={16} />
            Someone in the background
            {full.extras && atMost}
          </button>
          {left.map(({ prop, name }) => (
            <button key={prop} type="button" disabled={full.props} onClick={() => add(prop)}>
              <Icon name="prop" size={16} />
              <bdi>{name}</bdi>
              {full.props && atMost}
            </button>
          ))}
          {left.length === 0 && <p>The project has no other props.</p>}
        </div>
      )}
    </div>
  );
}
