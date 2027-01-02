import type { Numbering } from "./api";
import { andList } from "./project-form";

/*
 * How people number a project's scenes, shots and sound effects: a scene by its place among the project's scenes, a
 * shot by its place in its scene's script, and a sound effect by its place in its shot, each from 1. The API names them
 * by scene number and by shot and effect ID, which are never reused, so what was made stays with what it was made for:
 * those keep gaps where something was deleted or a script was written again, so they're never shown.
 */

/** What a scene's shots and sound effects are called, by ID: "Shot 3", "Effect 2". */
export type SceneLabels = {
  // "Removed shot" for a shot no longer in the script, such as one whose outputs are left over.
  shot: (id: string) => string;
  // Several at once: "Shots 1, 2 and 4".
  shots: (ids: string[]) => string;
  // "Removed effect" for one no longer in the script.
  effect: (id: string) => string;
};

/**
 * A scene's place among the project's scenes, from 1. A scene the numbering doesn't have yet (one added since it was
 * read) comes after the rest.
 */
export function scenePlace(numbering: Numbering, scene: number): number {
  const index = numbering.findIndex((each) => each.number === scene);
  return index < 0 ? numbering.length + 1 : index + 1;
}

/** What one scene's shots and sound effects are called (see SceneLabels). */
export function sceneLabels(numbering: Numbering, scene: number): SceneLabels {
  const shots = numbering.find((each) => each.number === scene)?.shots ?? [];
  const shotPlaces = new Map(shots.map((shot, index) => [shot.id, index + 1]));
  const effectPlaces = new Map(shots.flatMap((shot) => shot.effects.map((effect, index) => [effect, index + 1])));
  const shot = (id: string) => (shotPlaces.has(id) ? `Shot ${shotPlaces.get(id)}` : "Removed shot");
  return {
    shot,
    shots: (ids) => {
      const places = ids.flatMap((id) => (shotPlaces.has(id) ? [String(shotPlaces.get(id))] : []));
      return ids.length > 1 && places.length === ids.length ? `Shots ${andList(places)}` : andList(ids.map(shot));
    },
    effect: (id) => (effectPlaces.has(id) ? `Effect ${effectPlaces.get(id)}` : "Removed effect"),
  };
}

/** Where one of a scene's outputs is, in its shots' names: "Shot 2, Effect 1", or "" for the scene's own. */
export function outputPlace(labels: SceneLabels, { shot, effect }: { shot: string | null; effect: string | null }): string {
  return [shot && labels.shot(shot), effect && labels.effect(effect)].filter(Boolean).join(", ");
}
