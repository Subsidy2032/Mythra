"use client";

import { ConfirmDialog } from "@/components/confirm-dialog";
import { useNumbering } from "@/components/numbering";
import type { Numbering } from "@/lib/api";
import { scenePlace } from "@/lib/numbering";

import styles from "./project-form.module.css";

/** "Scene 2's script", or "The scripts of scenes 1, 2 and 3", of scenes by number, told by their places. */
export function scriptsOf(scenes: number[], numbering: Numbering): string {
  const places = scenes.map((scene) => scenePlace(numbering, scene)).sort((a, b) => a - b);
  if (places.length === 1) return `Scene ${places[0]}'s script`;
  return `The scripts of scenes ${places.slice(0, -1).join(", ")} and ${places.at(-1)}`;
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
  const numbering = useNumbering();
  const button = (onClick: () => void) => (
    <button type="button" className={styles.remove} onClick={onClick}>
      {label}
    </button>
  );
  if (!scenes.length) return button(onRemove);
  const one = scenes.length === 1;
  return (
    <ConfirmDialog trigger={button} title={`Remove ${name}?`} confirm="Remove" onConfirm={onRemove}>
      {scriptsOf(scenes, numbering)} {one ? "uses" : "use"} <bdi>{name}</bdi>. Once you save,{" "}
      {one ? "that script" : "those scripts"} will be out of date until {one ? "it's" : "they're"} written again.
    </ConfirmDialog>
  );
}
