"use client";

import { useRouter } from "next/navigation";
import { startTransition, useActionState, useState, type FormEvent } from "react";

import { capitalized } from "@/lib/workflow";
import controls from "@/components/controls.module.css";
import { Icon } from "@/components/icon";
import { useNames } from "@/components/names";
import type { SaveState } from "@/lib/action-errors";
import { placesFor } from "@/lib/scene-order";

import { newScene } from "./actions";
import { useSceneOrder } from "./move-scene";
import { PlaceField, type Where } from "./place-field";
import styles from "./project.module.css";

/**
 * A card that adds a scene, from what should happen in it; without a direction, the script goes on from the scenes
 * before it. It goes at the end, unless another place is chosen, and shows the number it has there. Sent by hand rather
 * than through <form action>, which would clear the direction on an error.
 */
export function NewScene({ projectId }: { projectId: string }) {
  const names = useNames();
  const router = useRouter();
  const [state, dispatch, pending] = useActionState(async (last: SaveState, data: FormData) => {
    const result = await newScene(projectId, last, data);
    // The scene it was to go after may be gone, so the page shows the places there are now.
    if (result?.error) router.refresh();
    return result;
  }, undefined);
  const order = useSceneOrder();
  const [where, setWhere] = useState<Where>("end");
  const places = placesFor(order, null, where === "end" ? undefined : where);
  const chosen = places.find(({ after }) => after === where);
  // Its number there; none after a scene that's gone.
  const place = chosen ? (chosen.gone ? null : chosen.place + 1) : order.length + 1;
  // What was refused before another place was chosen no longer holds.
  const [answered, setAnswered] = useState<SaveState>(undefined);
  const refused = state !== answered && !chosen?.gone ? state?.error : null;
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    startTransition(() => dispatch(data));
  }
  return (
    <form className={`${styles.newScene} ${controls.fields}`} onSubmit={submit}>
      <p className={styles.sceneNumber}>{capitalized(names.scene)} {place !== null && String(place).padStart(2, "0")}</p>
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
      {places.length > 0 && (
        <PlaceField
          name="after"
          places={places}
          end
          value={where}
          onChange={(chosen) => {
            setWhere(chosen);
            setAnswered(state);
          }}
        />
      )}
      {place !== null && place <= order.length && (
        <p className={controls.hint}>
          The {names.scenes} after it move down one. What&apos;s made for them stays as it is.
        </p>
      )}
      {refused && (
        <p className={controls.error} role="alert">
          {refused}
        </p>
      )}
      <button type="submit" className={controls.primary} disabled={pending}>
        <Icon name="plus" size={16} />
        {pending ? "Creating…" : "New scene"}
      </button>
    </form>
  );
}
