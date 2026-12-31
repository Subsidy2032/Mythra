import type { SceneSummary } from "@/lib/api";

/** A scene as a list of places names it: its number, and what happens in it, cut short (null when nothing says). */
export type OrderedScene = { number: number; what: string | null };

/**
 * A place in the story as the API takes it, directly after a scene, by number, or null for the first: with the scene as
 * people know it, its place now and what happens in it. A scene that isn't there any more has no place (gone).
 */
export type ScenePlace = { after: number | null; place: number; what: string | null; gone?: boolean };

// So a list of places isn't as wide as the longest summary.
const MAX_WHAT_CHARS = 60;

/** What happens in a scene, cut short, between whole characters. */
function cut(what: string | null): string | null {
  const characters = [...new Intl.Segmenter().segment(what ?? "")].map(({ segment }) => segment);
  if (characters.length <= MAX_WHAT_CHARS) return what;
  return `${characters.slice(0, MAX_WHAT_CHARS - 1).join("").trimEnd()}…`;
}

/** The project's scenes (all of them, in order), as lists of places name them. */
export function sceneOrder(scenes: Pick<SceneSummary, "number" | "summary" | "direction">[]): OrderedScene[] {
  return scenes.map(({ number, summary, direction }) => ({ number, what: cut(summary ?? direction) }));
}

/**
 * Every place a scene of the project can be moved to (moved: its number), but the one it has; or a new one can be added
 * at (moved: null), but the end, where it goes unless it's told otherwise. chosen: the place chosen among them earlier,
 * which stays in the list if the order has changed since: it can be the one it has by now, or after one that's gone.
 */
export function placesFor(order: OrderedScene[], moved: number | null, chosen?: number | null): ScenePlace[] {
  const now = moved === null ? order.length : order.findIndex(({ number }) => number === moved);
  const own = order[now - 1]?.number ?? null;
  const places: ScenePlace[] = [
    { after: null, place: 0, what: null },
    ...order.map(({ number, what }, index) => ({ after: number, place: index + 1, what })),
  ].filter(({ after }) => (after === null || after !== moved) && (after !== own || after === chosen));
  if (chosen === undefined || places.some(({ after }) => after === chosen)) return places;
  return [{ after: chosen, place: 0, what: null, gone: true }, ...places];
}

/** A place in a list of them, with what the workflow calls a scene: "First", or "After scene 2: The ship answers". */
export function placeLabel({ after, place, what, gone }: ScenePlace, scene: string): string {
  if (gone) return `After a ${scene} that isn't there any more`;
  if (after === null) return "First";
  return `After ${scene} ${place}${what ? `: ${what}` : ""}`;
}
