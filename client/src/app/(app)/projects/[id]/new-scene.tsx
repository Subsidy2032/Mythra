"use client";

import { startTransition, useActionState, type FormEvent } from "react";

import { capitalized } from "@/lib/workflow";
import controls from "@/components/controls.module.css";
import { Icon } from "@/components/icon";
import { useNames } from "@/components/names";

import { newScene } from "./actions";
import styles from "./project.module.css";

/**
 * A card that adds the next scene, from what should happen in it; without a direction, the script goes on from the
 * scenes before it. Sent by hand rather than through <form action>, which would clear the direction on an error.
 * place: where it will be among the scenes, which is how people number it.
 */
export function NewScene({ projectId, place }: { projectId: string; place: number }) {
  const names = useNames();
  const [state, dispatch, pending] = useActionState(newScene.bind(null, projectId), undefined);
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    startTransition(() => dispatch(data));
  }
  return (
    <form className={`${styles.newScene} ${controls.fields}`} onSubmit={submit}>
      <p className={styles.sceneNumber}>{capitalized(names.scene)} {String(place).padStart(2, "0")}</p>
      <label>
        What happens in this scene? <span className={controls.optional}>optional</span>
        <textarea
          name="direction"
          dir="auto"
          rows={3}
          placeholder="Mara climbs the lighthouse in the storm and finds the lamp already lit"
        />
      </label>
      <p className={controls.hint}>Leave it empty and the script carries the story on from the scenes before.</p>
      <label>
        About how long, in seconds? <span className={controls.optional}>optional</span>
        <input name="target_seconds" inputMode="numeric" placeholder="20" />
      </label>
      <p className={controls.hint}>The script plans its shots to add up to it. Leave it empty and the story decides.</p>
      {state?.error && (
        <p className={controls.error} role="alert">
          {state.error}
        </p>
      )}
      <button type="submit" className={controls.primary} disabled={pending}>
        <Icon name="plus" size={16} />
        {pending ? "Creating…" : "New scene"}
      </button>
    </form>
  );
}
