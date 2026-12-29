"use client";

import { useRouter } from "next/navigation";
import { useRef, useState, useTransition } from "react";

import controls from "@/components/controls.module.css";
import { useNames } from "@/components/names";
import type { Graphic, ProjectRules } from "@/lib/api";
import { capitalized } from "@/lib/workflow";
import { graphicUrl } from "@/lib/files";
import { graphicName } from "@/lib/graphics";
import { imageError } from "@/lib/project-form";
import { EDITS_WAIT } from "@/lib/scene-board";

import { addGraphic, removeProjectGraphic, renameProjectGraphic, replaceProjectGraphic } from "./actions";
import styles from "./project.module.css";


/**
 * The project's graphics: logos and cards that scenes' end cards show, drawn over the scene as they are rather than
 * made by a model. Each can be renamed, given another image or deleted, and more uploaded. busy: a script is being
 * written, so changes wait.
 */
export function Graphics({
  projectId,
  graphics,
  rules,
  busy,
}: {
  projectId: string;
  graphics: Graphic[];
  rules: ProjectRules;
  busy: boolean;
}) {
  const names = useNames();
  const router = useRouter();
  const [pending, startPending] = useTransition();
  const [error, setError] = useState<string | null>(null);
  const file = useRef<HTMLInputElement>(null);

  /** Runs a change, then shows the project as it now is, or why the change failed. */
  function run(change: () => Promise<{ error: string } | undefined | object>) {
    startPending(async () => {
      const result = await change();
      const failed = result && "error" in result ? (result.error as string) : null;
      setError(failed);
      if (!failed) router.refresh();
    });
  }

  /** The form an image goes up in, or null (with why) when it isn't one the API takes. */
  function imageForm(chosen: File): FormData | null {
    const problem = imageError(chosen) ?? (chosen.size > rules.max_graphic_bytes ? `${chosen.name} is too large` : null);
    if (problem) {
      setError(problem);
      return null;
    }
    const form = new FormData();
    form.set("image", chosen);
    return form;
  }

  const disabled = pending || busy;
  const title = busy ? EDITS_WAIT : undefined;
  return (
    <>
      {graphics.length ? (
        <ul className={styles.graphics}>
          {graphics.map((graphic) => (
            <GraphicCard
              key={graphic.id}
              projectId={projectId}
              graphic={graphic}
              disabled={disabled}
              title={title}
              onRename={(name) => run(() => renameProjectGraphic(projectId, graphic.id, name))}
              onReplace={(chosen) => {
                const form = imageForm(chosen);
                if (form) run(() => replaceProjectGraphic(projectId, graphic.id, form));
              }}
              onDelete={() => run(() => removeProjectGraphic(projectId, graphic.id))}
            />
          ))}
        </ul>
      ) : (
        <p className={styles.emptyPart}>
          No graphics yet. Upload a logo (a PNG with a transparent background shows the picture through it) or a whole
          card, then end a {names.scene} on it from its editor.
        </p>
      )}
      <div className={styles.graphicActions}>
        <input
          ref={file}
          type="file"
          accept="image/png,image/jpeg,image/webp"
          hidden
          onChange={(event) => {
            const chosen = event.target.files?.[0];
            event.target.value = "";
            const form = chosen && imageForm(chosen);
            if (chosen && form) run(() => addGraphic(projectId, graphicName(chosen.name, graphics.map((each) => each.name)), form));
          }}
        />
        <button type="button" className={controls.secondary} disabled={disabled} title={title} onClick={() => file.current?.click()}>
          {pending ? "Saving…" : "Upload a graphic…"}
        </button>
        {error && (
          <p className={controls.error} role="alert">
            {error}
          </p>
        )}
      </div>
    </>
  );
}

/** One graphic: its image over a checkerboard (so transparency shows), its name and size, and what can be done to it. */
function GraphicCard({
  projectId,
  graphic,
  disabled,
  title,
  onRename,
  onReplace,
  onDelete,
}: {
  projectId: string;
  graphic: Graphic;
  disabled: boolean;
  title: string | undefined;
  onRename: (name: string) => void;
  onReplace: (file: File) => void;
  onDelete: () => void;
}) {
  const names = useNames();
  const file = useRef<HTMLInputElement>(null);
  const [naming, setNaming] = useState<string | null>(null);
  const [deleting, setDeleting] = useState(false);
  return (
    <li className={styles.entry}>
      {/* eslint-disable-next-line @next/next/no-img-element -- served by /files; next/image can't optimize it */}
      <img className={styles.graphic} src={graphicUrl(projectId, graphic)} alt="" />
      {naming === null ? (
        <p className={styles.entryName}>
          <bdi>{graphic.name}</bdi>
          <span className={controls.optional}>
            {graphic.width} × {graphic.height}
          </span>
        </p>
      ) : (
        <form
          className={styles.graphicName}
          onSubmit={(event) => {
            event.preventDefault();
            onRename(naming);
            setNaming(null);
          }}
        >
          <input aria-label="Name" dir="auto" value={naming} autoFocus onChange={(event) => setNaming(event.target.value)} />
          <button type="submit" className={controls.secondary} disabled={disabled || !naming.trim()} title={title}>
            Save
          </button>
          <button type="button" className={controls.secondary} onClick={() => setNaming(null)}>
            Cancel
          </button>
        </form>
      )}
      <input
        ref={file}
        type="file"
        accept="image/png,image/jpeg,image/webp"
        hidden
        onChange={(event) => {
          const chosen = event.target.files?.[0];
          event.target.value = "";
          if (chosen) onReplace(chosen);
        }}
      />
      {deleting ? (
        <div className={styles.graphicButtons} role="alertdialog" aria-label={`Delete ${graphic.name}?`}>
          <span>
            {capitalized(names.scenes)} ending on it can&apos;t be put together until they&apos;re changed.
          </span>
          <button type="button" className={controls.secondary} onClick={() => setDeleting(false)}>
            Keep it
          </button>
          <button type="button" className={controls.secondary} disabled={disabled} title={title} onClick={onDelete}>
            Delete
          </button>
        </div>
      ) : (
        <div className={styles.graphicButtons}>
          <button type="button" className={controls.secondary} disabled={disabled} title={title} onClick={() => setNaming(graphic.name)}>
            Rename
          </button>
          <button type="button" className={controls.secondary} disabled={disabled} title={title} onClick={() => file.current?.click()}>
            Replace…
          </button>
          <button type="button" className={controls.secondary} disabled={disabled} title={title} onClick={() => setDeleting(true)}>
            Delete…
          </button>
        </div>
      )}
    </li>
  );
}
