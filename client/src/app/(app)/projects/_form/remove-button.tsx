"use client";

import { ConfirmDialog } from "@/components/confirm-dialog";

import styles from "./project-form.module.css";

/** "Scene 2's script", or "The scripts of scenes 1, 2 and 3". */
export function scriptsOf(scenes: number[]): string {
  if (scenes.length === 1) return `Scene ${scenes[0]}'s script`;
  return `The scripts of scenes ${scenes.slice(0, -1).join(", ")} and ${scenes.at(-1)}`;
}

/**
 * A "Remove …" button (label) for something of the project. When scenes' scripts use it (scenes), it asks first:
 * removing it puts those scripts out of date. name: what it is, as the question names it.
 */
export function RemoveButton({
  label,
  name,
  scenes = [],
  onRemove,
}: {
  label: string;
  name: string;
  scenes?: number[];
  onRemove: () => void;
}) {
  const button = (onClick: () => void) => (
    <button type="button" className={styles.remove} onClick={onClick}>
      {label}
    </button>
  );
  if (!scenes.length) return button(onRemove);
  const one = scenes.length === 1;
  return (
    <ConfirmDialog trigger={button} title={`Remove ${name}?`} confirm="Remove" onConfirm={onRemove}>
      {scriptsOf(scenes)} {one ? "uses" : "use"} {name}. Once you save, {one ? "that script" : "those scripts"} will
      be out of date until {one ? "it's" : "they're"} written again.
    </ConfirmDialog>
  );
}
