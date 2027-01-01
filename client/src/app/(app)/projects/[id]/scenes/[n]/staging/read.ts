import { ApiError, getScript, getStaging, getStagingParts, type Script, type Staging, type StagingParts } from "@/lib/api";

// What the staging's page is made from, read the same by the page and by what asks whether it's still there.

/** Null for what a scene doesn't have yet (409), or that a project that isn't staged in 3D never has (400). */
function unlessNone(error: unknown): null {
  if (error instanceof ApiError && (error.status === 409 || error.status === 400)) return null;
  throw error;
}

/** The scene's script, and its staging with what there is to draw of it: at a shot's place, where it's staged there. */
export async function readStaged(token: string, id: string, scene: number, shot?: string | string[]) {
  const script = getScript(token, id, scene).catch(unlessNone);
  // What there is to draw before the staging itself, since it says which take both are of: one saved between the two is
  // then shown under the number of the take before, which isn't in use any more, and never saved over as if it were known.
  const readAt = async (location?: string) => {
    const parts = await getStagingParts(token, id, scene, location).catch(unlessNone);
    return { parts, staging: await getStaging(token, id, scene, location).catch(unlessNone) };
  };
  // For a shot, the script comes before both, since it says the shot's place.
  const readThere = async () => {
    const location = shot ? (await script)?.shots.find((each) => each.id === shot)?.location : null;
    const there = location ? await readAt(location) : null;
    return there?.parts ? there : readAt();
  };
  const [written, there] = await Promise.all([script, readThere()]);
  return { script: written, ...there };
}

/**
 * The staged shots with a camera, in the script's order: what there is to draw leaves out one that has left the place.
 * Without any, or a staging with something to draw, there's no page (null).
 */
export function shownShots({ script, staging, parts }: { script: Script | null; staging: Staging | null; parts: StagingParts | null }) {
  const shots = (script?.shots ?? []).flatMap(({ id, visual, characters }) =>
    id && staging?.shots[id] && parts?.shots[id] ? [{ id, visual, characters }] : [],
  );
  return staging && parts && shots.length ? { staging, parts, shots } : null;
}
