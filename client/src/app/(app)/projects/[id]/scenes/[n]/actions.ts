"use server";

import { redirect } from "next/navigation";

import { act, errorState, queueJobs, type ActionState, type SaveState } from "@/lib/action-errors";
import {
  deleteScene,
  queueSceneJob,
  setSceneCut,
  setSceneDirection,
  setSceneEdges,
  setSceneEditing,
  setSceneTargetLength,
  type CutKind,
  type RunRequest,
  type SceneEdit,
} from "@/lib/api";
import { parseTargetSeconds, TARGET_SECONDS_ERROR } from "@/lib/scene-length";
import { getSessionToken } from "@/lib/session";
import { parseSeconds, secondsError } from "@/lib/transitions";

// The scene page's actions. Each returns why it failed, if it did, and one that queues jobs, which; the page refreshes
// itself after one succeeds.

async function token(): Promise<string> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  return token;
}

/** Queues a run of the scene: everything that can run, or one step (for one shot or effect), again with redo. */
export async function runScene(projectId: string, scene: number, run: RunRequest): Promise<ActionState> {
  return queueJobs([(token) => queueSceneJob(token, projectId, scene, run)]);
}

/**
 * Queues a run of one step for each target given (a shot, or a sound effect in one), one job each: a run of the whole
 * step would end failed for those that wait for what they're made from, and would make again one that another job has
 * if that job's try fails (stepRun in src/lib/scene-board.ts).
 */
export async function runTargets(
  projectId: string,
  scene: number,
  step: string,
  targets: { shot: string | null; effect: string | null }[],
): Promise<ActionState> {
  return queueJobs(
    targets.map(({ shot, effect }) => (token) =>
      queueSceneJob(token, projectId, scene, { action: "run", step, shot: shot ?? undefined, effect: effect ?? undefined }),
    ),
  );
}

/**
 * Sets what happens in the scene and about how long it runs (target, in seconds as typed); empty leaves either to the
 * story. Changing either puts the script out of date.
 */
export async function saveDirection(projectId: string, scene: number, direction: string, target: string): Promise<SaveState> {
  const seconds = parseTargetSeconds(target);
  if (seconds === undefined) return { error: TARGET_SECONDS_ERROR };
  try {
    const session = await token();
    await setSceneDirection(session, projectId, scene, direction.trim() || null);
    await setSceneTargetLength(session, projectId, scene, seconds);
  } catch (error) {
    return errorState(error);
  }
}

/**
 * Writes the scene's script again (action "run" for one out of date, "redo" for another take of one that isn't), first
 * setting about how long the scene runs to target (in seconds as typed; empty leaves it to the story) when it isn't
 * already (was): the new take is written to that length.
 */
export async function writeScriptAgain(
  projectId: string,
  scene: number,
  action: "run" | "redo",
  target: string,
  was: number | null,
): Promise<ActionState> {
  const seconds = parseTargetSeconds(target);
  if (seconds === undefined) return { error: TARGET_SECONDS_ERROR };
  return queueJobs([
    async (token) => {
      if (seconds !== was) await setSceneTargetLength(token, projectId, scene, seconds);
      return queueSceneJob(token, projectId, scene, { action, step: "script" });
    },
  ]);
}

/**
 * Sets how a shot begins after the one before it: kind, over seconds as typed (unused for a cut), up to max seconds.
 * Only the subtitles and the assembled scene go out of date.
 */
export async function saveCut(
  projectId: string,
  scene: number,
  shot: string,
  kind: CutKind,
  seconds: string,
  max: number,
): Promise<SaveState> {
  const value = kind === "cut" ? 0.5 : parseSeconds(seconds, max);
  if (!value) return { error: `Give the transition's length in seconds, more than 0 and up to ${max}` };
  try {
    await setSceneCut(await token(), projectId, scene, shot, { kind, seconds: value });
  } catch (error) {
    return errorState(error);
  }
}

/**
 * Sets how the scene opens and ends, from the lengths as typed (empty for none): fades up to maxFade seconds and black
 * up to maxBlack. Only the subtitles and the assembled scene go out of date.
 */
export async function saveEdges(
  projectId: string,
  scene: number,
  typed: { fadeIn: string; blackBefore: string; fadeOut: string; blackAfter: string },
  { maxFade, maxBlack }: { maxFade: number; maxBlack: number },
): Promise<SaveState> {
  const lengths = [
    ["fade in", parseSeconds(typed.fadeIn, maxFade), maxFade],
    ["black before", parseSeconds(typed.blackBefore, maxBlack), maxBlack],
    ["fade out", parseSeconds(typed.fadeOut, maxFade), maxFade],
    ["black after", parseSeconds(typed.blackAfter, maxBlack), maxBlack],
  ] as const;
  const wrong = lengths.find(([, value]) => value === undefined);
  if (wrong) return { error: secondsError(wrong[0], wrong[2]) };
  const [fadeIn, blackBefore, fadeOut, blackAfter] = lengths.map(([, value]) => value!);
  try {
    await setSceneEdges(await token(), projectId, scene, {
      opening: { fade_seconds: fadeIn, black_seconds: blackBefore },
      ending: { fade_seconds: fadeOut, black_seconds: blackAfter },
    });
  } catch (error) {
    return errorState(error);
  }
}

/**
 * Saves what the scene's editor changed: how the scene is put together, and when its lines and effects start. Then
 * queues a run of each of steps, in order (the captions, then the scene), to put it together again; none just saves.
 * The API refuses an edit the scene can't be put together with, and says why.
 */
export async function saveSceneEdit(projectId: string, scene: number, edit: SceneEdit, steps: string[]): Promise<ActionState> {
  return (
    (await act((token) => setSceneEditing(token, projectId, scene, edit))) ??
    // Each waits for the one queued before it where it's made from it.
    queueJobs(steps.map((step) => (token) => queueSceneJob(token, projectId, scene, { action: "run", step })))
  );
}

/** Moves the scene to the project's trash with everything made for it, then goes back to the project, which has it. */
export async function removeScene(projectId: string, scene: number): Promise<SaveState> {
  try {
    await deleteScene(await token(), projectId, scene);
  } catch (error) {
    return errorState(error);
  }
  redirect(`/projects/${encodeURIComponent(projectId)}`);
}
