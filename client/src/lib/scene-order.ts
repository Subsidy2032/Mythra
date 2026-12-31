import type { SceneSummary } from "@/lib/api";

/**
 * A place in the story: the scene it's directly before, by number, as the API takes it (null for the end), and the one
 * it's after, as people know it: its place now, and what happens in it (null for the start).
 */
export type ScenePlace = { before: number | null; after: { place: number; what: string | null } | null };

// So a list of places isn't as wide as the longest summary.
const MAX_WHAT_CHARS = 60;

/** What happens in a scene, cut short, between whole characters. */
function cut(what: string | null): string | null {
  const characters = [...new Intl.Segmenter().segment(what ?? "")].map(({ segment }) => segment);
  if (characters.length <= MAX_WHAT_CHARS) return what;
  return `${characters.slice(0, MAX_WHAT_CHARS - 1).join("").trimEnd()}…`;
}

/** Every place a scene can be moved to among the project's (scenes: all of them, in order), but the one it has. */
export function placesFor(scenes: Pick<SceneSummary, "number" | "summary" | "direction">[], moved: number): ScenePlace[] {
  const now = scenes.findIndex(({ number }) => number === moved);
  const others = scenes.map((scene, index) => ({ ...scene, place: index + 1 })).filter(({ number }) => number !== moved);
  return [null, ...others]
    .map((after, index) => ({
      before: others[index]?.number ?? null,
      after: after && { place: after.place, what: cut(after.summary ?? after.direction) },
    }))
    .filter((_, index) => index !== now);
}
