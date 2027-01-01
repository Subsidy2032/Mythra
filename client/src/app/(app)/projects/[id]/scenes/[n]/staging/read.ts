import { ApiError, getScript, getStaging, getStagingParts, type Script, type Staging, type StagingParts } from "@/lib/api";

// What the staging's page is made from, read the same by the page and by what asks whether it's still there.

/** Null for what a scene doesn't have yet (409), or that a project that isn't staged in 3D never has (400). */
function unlessNone(error: unknown): null {
  if (error instanceof ApiError && (error.status === 409 || error.status === 400)) return null;
  throw error;
}

/** What the page shows: the scene's script, and its staging at one of its places with what there is to draw of it. */
type Read = { script: Script | null; staging: Staging | null; parts: StagingParts | null };

/** The staging at a place, or without one at the only place the scene is staged at: null for several, as for none. */
async function readAt(token: string, id: string, scene: number, location?: string) {
  // What there is to draw before the staging itself, since it says which take both are of: one saved between the two is
  // then shown under the number of the take before, which isn't in use any more, and never saved over as if it were known.
  const parts = await getStagingParts(token, id, scene, location).catch(unlessNone);
  return { parts, staging: await getStaging(token, id, scene, location).catch(unlessNone) };
}

/**
 * What the page opened at a shot shows (?shot=, or none): the staging of the shot's place, or else of the first place the
 * scene is staged at, in the script's order.
 */
export async function readStaged(token: string, id: string, scene: number, shot?: string | string[]): Promise<Read> {
  const script = getScript(token, id, scene).catch(unlessNone);
  const readThere = async () => {
    // For a shot, the script comes before both, since it says the shot's place.
    const location = shot ? (await script)?.shots.find((each) => each.id === shot)?.location : null;
    const there = location ? await readAt(token, id, scene, location) : null;
    if (there?.parts) return there;
    const only = await readAt(token, id, scene);
    if (only.parts) return only;
    // The API has no one staging to give of several.
    for (const other of new Set((await script)?.shots.map((each) => each.location))) {
      const first = other && other !== location ? await readAt(token, id, scene, other) : null;
      if (first?.parts) return first;
    }
    return only;
  };
  const [written, there] = await Promise.all([script, readThere()]);
  return { script: written, ...there };
}

/** What a page that shows this place would go on showing: the scene's staging there, and no other place's. */
export async function readStagedAt(token: string, id: string, scene: number, location: string): Promise<Read> {
  const [script, there] = await Promise.all([
    getScript(token, id, scene).catch(unlessNone),
    readAt(token, id, scene, location),
  ]);
  return { script, ...there };
}

/**
 * The staged shots with a camera, in the script's order: what there is to draw leaves out one that has left the place.
 * Without any, or a staging with something to draw, there's no page (null).
 */
export function shownShots({ script, staging, parts }: Read) {
  const shots = (script?.shots ?? []).flatMap(({ id, visual, characters }) =>
    id && staging?.shots[id] && parts?.shots[id] ? [{ id, visual, characters }] : [],
  );
  return staging && parts && shots.length ? { staging, parts, shots } : null;
}
