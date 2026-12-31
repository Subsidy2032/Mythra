"use client";

import controls from "@/components/controls.module.css";
import { useNames } from "@/components/names";
import { placeLabel, type ScenePlace } from "@/lib/scene-order";

import styles from "./project.module.css";

/** Where a scene goes in the story: directly after a scene, by number, before the first (null), or at the end. */
export type Where = number | null | "end";

/**
 * A list of the places a scene can go to in the story, for one that's moved and for a new one, and what to do when the
 * scene chosen isn't there any more. places: as placesFor lists them; end: whether it can also go at the end, whichever
 * scene is last by then; name: the field's, in a form that's sent.
 */
export function PlaceField({
  places,
  end = false,
  name,
  value,
  onChange,
}: {
  places: ScenePlace[];
  end?: boolean;
  name?: string;
  value: Where;
  onChange: (where: Where) => void;
}) {
  const names = useNames();
  return (
    <>
      <label>
        Where it goes
        <select
          name={name}
          className={styles.places}
          // A refresh or Back mustn't put back what the state doesn't have (Fields start afresh in docs/client.md).
          autoComplete="off"
          value={value ?? ""}
          onChange={({ target }) =>
            onChange(target.value === "end" ? "end" : target.value === "" ? null : Number(target.value))
          }
        >
          {end && <option value="end">At the end</option>}
          {places.map((each) => (
            <option key={each.after ?? ""} value={each.after ?? ""}>
              {placeLabel(each, names.scene)}
            </option>
          ))}
        </select>
      </label>
      {places.some((each) => each.gone) && (
        <p className={controls.error} role="alert">
          The {names.scene} it was to go after isn&apos;t there any more. Choose another place.
        </p>
      )}
    </>
  );
}
