"use client";

import type { ReactNode } from "react";

import { ConfirmDialog } from "@/components/confirm-dialog";
import { useNumbering } from "@/components/numbering";
import type { Numbering } from "@/lib/api";
import { scenePlace } from "@/lib/numbering";
import type { UsedBy } from "@/lib/saved-project";

import styles from "./project-form.module.css";

/** "Scene 2's script", or "The scripts of scenes 1, 2 and 3", of scenes by number, told by their places. */
function scriptsOf(scenes: number[], numbering: Numbering): string {
  const places = scenes.map((scene) => scenePlace(numbering, scene)).sort((a, b) => a - b);
  if (places.length === 1) return `Scene ${places[0]}'s script`;
  return `The scripts of scenes ${places.slice(0, -1).join(", ")} and ${places.at(-1)}`;
}

/** Whether the script of any scene uses it, one in the trash too. */
export const isUsed = (usedBy: UsedBy | undefined): usedBy is UsedBy =>
  !!usedBy && usedBy.scenes.length + usedBy.trashed.length > 0;

/**
 * Whose scripts use something, and that saving what the form is about to do to it puts them out of date: the scenes',
 * and once they're restored, those of deleted scenes that are still in the trash, a paragraph each (of className).
 * children: what they use, as the sentence says it. removed: it's removed, so the scripts stay out of date until they're
 * written again.
 */
export function OutOfDate({
  usedBy,
  removed = false,
  className,
  children,
}: {
  usedBy: UsedBy;
  removed?: boolean;
  className?: string;
  children: ReactNode;
}) {
  const numbering = useNumbering();
  const { scenes, trashed } = usedBy;
  const one = scenes.length === 1;
  const oneDeleted = trashed.length === 1;
  return (
    <>
      {scenes.length > 0 && (
        <p className={className}>
          {scriptsOf(scenes, numbering)} {one ? "uses" : "use"} {children}. Once you save,{" "}
          {one ? "that script" : "those scripts"} will be out of date
          {removed && ` until ${one ? "it's" : "they're"} written again`}.
        </p>
      )}
      {trashed.length > 0 && (
        <p className={className}>
          {oneDeleted ? "A deleted scene that's" : `${trashed.length} deleted scenes that are`} still in the trash{" "}
          {oneDeleted ? "uses" : "use"} {children}. Once you save, {oneDeleted ? "its script" : "their scripts"} will be
          out of date if you restore {oneDeleted ? "it" : "them"}
          {removed && `, until ${oneDeleted ? "it's" : "they're"} written again`}.
        </p>
      )}
    </>
  );
}

/**
 * A "Remove …" button (label) for something of the project. When scenes' scripts use it (usedBy), it asks first:
 * removing it puts those scripts out of date. name: what it is, as the question names it.
 */
export function RemoveButton({
  label,
  name,
  usedBy,
  onRemove,
}: {
  label: string;
  name: string;
  usedBy?: UsedBy;
  onRemove: () => void;
}) {
  const button = (onClick: () => void) => (
    <button type="button" className={styles.remove} onClick={onClick}>
      {label}
    </button>
  );
  if (!isUsed(usedBy)) return button(onRemove);
  return (
    <ConfirmDialog trigger={button} title={`Remove ${name}?`} confirm="Remove" onConfirm={onRemove}>
      <OutOfDate usedBy={usedBy} removed>
        <bdi>{name}</bdi>
      </OutOfDate>
    </ConfirmDialog>
  );
}
