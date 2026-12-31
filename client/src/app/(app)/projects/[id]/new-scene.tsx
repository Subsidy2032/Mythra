"use client";

import { useRouter } from "next/navigation";
import { startTransition, useActionState, useState, type FormEvent } from "react";

import { capitalized } from "@/lib/workflow";
import controls from "@/components/controls.module.css";
import { Icon } from "@/components/icon";
import { useNames } from "@/components/names";
import type { SaveState } from "@/lib/action-errors";
import { placeLabel, type ScenePlace } from "@/lib/scene-order";

import { newScene } from "./actions";
import styles from "./project.module.css";

/**
 * A card that adds a scene, from what should happen in it; without a direction, the script goes on from the scenes
 * before it. It goes after the last, unless another place is chosen. Sent by hand rather than through <form action>,
 * which would clear the direction on an error. places: where it can go among the scenes (placesFor), the end the last
 * of them; people number it by its place.
 */
export function NewScene({ projectId, places }: { projectId: string; places: ScenePlace[] }) {
  const names = useNames();
  const router = useRouter();
  const [state, dispatch, pending] = useActionState(async (last: SaveState, data: FormData) => {
    const result = await newScene(projectId, last, data);
    // The scene it was to go before may be gone, so the page shows the places there are now.
    if (result?.error) router.refresh();
    return result;
  }, undefined);
  // The scene it's to go before, or null for the end.
  const [before, setBefore] = useState<number | null>(null);
  const end = places.length - 1;
  const chosen = places.findIndex((each) => each.before === before);
  const index = chosen < 0 ? end : chosen;
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    startTransition(() => dispatch(data));
  }
  return (
    <form className={`${styles.newScene} ${controls.fields}`} onSubmit={submit}>
      <p className={styles.sceneNumber}>{capitalized(names.scene)} {String(index + 1).padStart(2, "0")}</p>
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
      {places.length > 1 && (
        <label>
          Where it goes
          <select
            name="before"
            // A refresh or Back mustn't put back what the state doesn't have (Fields start afresh in docs/client.md).
            autoComplete="off"
            value={places[index].before ?? ""}
            onChange={(event) => setBefore(event.target.value === "" ? null : Number(event.target.value))}
          >
            <option value="">At the end</option>
            {places.slice(0, end).map((each) => (
              <option key={each.before} value={each.before ?? ""}>
                {placeLabel(each, names.scene)}
              </option>
            ))}
          </select>
        </label>
      )}
      {index < end && (
        <p className={controls.hint}>
          The {names.scenes} after it move down one. What&apos;s made for them stays as it is.
        </p>
      )}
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
