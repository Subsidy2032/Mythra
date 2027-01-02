"use server";

import { redirect, RedirectType } from "next/navigation";

import { act, errorState, queueJobs, readablePng, type ActionState, type SaveState } from "@/lib/action-errors";
import { afterJobs } from "@/lib/after-jobs";
import {
  changeScript,
  createScene,
  deleteGraphic,
  deleteProject,
  deleteTrashedScene,
  getProject,
  getSceneCosts,
  getSceneStatus,
  listScenes,
  queueFilm,
  queueReference,
  renameGraphic,
  replaceGraphicFile,
  restoreTrashedScene,
  setScenePlace,
  uploadGraphic,
  type Graphic,
  type Output,
} from "@/lib/api";
import { graphicUrl } from "@/lib/files";
import { parseTargetSeconds, TARGET_SECONDS_ERROR } from "@/lib/scene-length";
import { outputKey, stillToMake } from "@/lib/scene-board";
import { scriptsBeforeRules, type SceneScript } from "@/lib/script-change";
import { getSessionToken } from "@/lib/session";

/**
 * Adds a scene to the story, then opens it. direction: what happens in it; empty lets the story go on. target_seconds:
 * about how long it should run; empty leaves it to the story. after: the scene it goes directly after, by number;
 * empty for the first, and "end", or not there, for the end.
 */
export async function newScene(projectId: string, _state: SaveState, formData: FormData): Promise<SaveState> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  const direction = String(formData.get("direction") ?? "").trim();
  const target = parseTargetSeconds(String(formData.get("target_seconds") ?? ""));
  if (target === undefined) return { error: TARGET_SECONDS_ERROR };
  const where = String(formData.get("after") ?? "end");
  const after = where === "end" ? undefined : where === "" ? null : Number(where);
  let scene: number;
  try {
    scene = await createScene(token, projectId, direction || null, target, after);
  } catch (error) {
    return errorState(error);
  }
  redirect(`/projects/${encodeURIComponent(projectId)}/scenes/${scene}`);
}

/**
 * Makes the bible's outputs given, a job each: reference images (an entry, and an extra image), and locations' sets,
 * that a scene (by number) waits for. A job makes a new take whatever there is, and the page may have been open for a
 * while, so they're looked up again first: one that has been made since, or that a job has, is left out, and none is
 * made with another model than the page showed (model). The page says how they stand once it's refreshed.
 */
export async function makeReferences(
  projectId: string,
  scene: number,
  model: string | null,
  outputs: Output[],
): Promise<ActionState> {
  let now: Output[];
  try {
    const session = await token();
    const [jobs, [statuses, costs]] = await afterJobs(session, projectId, () =>
      Promise.all([getSceneStatus(session, projectId, scene), getSceneCosts(session, projectId, scene)]),
    );
    now = stillToMake(outputs, statuses, jobs);
    const keys = now.map(outputKey);
    const other = costs.outputs.find((each) => keys.includes(outputKey(each)) && each.model !== model);
    if (other) {
      return { error: `The model was changed to ${other.model} since, so nothing was made. Look again at what it costs.` };
    }
  } catch (error) {
    return errorState(error);
  }
  return queueJobs(
    now.map(({ step, target }) => (token) =>
      queueReference(token, projectId, target.asset_kind!, target.asset_id!, target.image, step),
    ),
  );
}

/** Queues the job that makes the whole film from its scenes put together, as far as it needs work. */
export async function makeFilm(projectId: string): Promise<ActionState> {
  return queueJobs([(token) => queueFilm(token, projectId)]);
}

/**
 * Queues a change of each of these scripts' takes that keeps its shots to the project's rules, a job each: they're made
 * one after another, since nothing else in a project is made beside a script, and one that fails leaves its script as
 * it was while the others go on. The page may have been open for a while, so the scripts are looked up again first: one
 * that's out of date by now, has another take in use, or that a job has is left out, and the page says how it stands
 * once it's refreshed. They're looked at once more as each one's turn comes, since the scripts can be edited while the
 * changes wait behind something else being made: one that moved on by then stays as it is, and its job says why.
 */
export async function applyRules(
  projectId: string,
  scripts: Pick<SceneScript, "scene" | "take">[],
): Promise<ActionState> {
  let now: SceneScript[];
  try {
    const session = await token();
    const [jobs, [project, scenes]] = await afterJobs(session, projectId, () =>
      Promise.all([getProject(session, projectId), listScenes(session, projectId)]),
    );
    now = scriptsBeforeRules(scenes, project.rules, jobs).apply;
  } catch (error) {
    return errorState(error);
  }
  const toChange = now.filter(({ scene, take }) => scripts.some((each) => each.scene === scene && each.take === take));
  return queueJobs(
    toChange.map(({ scene, take }) => (token) => changeScript(token, projectId, scene, take, "", null, false, true)),
  );
}

/**
 * Moves the project to the trash with everything made for it (a guest's is deleted for good), then goes home, where the
 * trash is, in place of its page: Back would show that as if it were still there.
 */
export async function removeProject(projectId: string): Promise<ActionState> {
  const refused = await act((token) => deleteProject(token, projectId));
  if (refused) return refused;
  redirect("/", RedirectType.replace);
}

/** Moves a scene in the story: directly after another, by number, or with null, before the first. */
export async function moveScene(projectId: string, scene: number, after: number | null): Promise<ActionState> {
  return act((token) => setScenePlace(token, projectId, scene, after));
}

/** Puts a scene in the project's trash back where it was among its scenes, with all that was made for it. */
export async function restoreScene(projectId: string, scene: number): Promise<ActionState> {
  return act((token) => restoreTrashedScene(token, projectId, scene));
}

/** Deletes a scene in the project's trash for good, with every take made for it. */
export async function deleteSceneForGood(projectId: string, scene: number): Promise<ActionState> {
  return act((token) => deleteTrashedScene(token, projectId, scene));
}

// The project's graphics (logos, end cards)

async function token(): Promise<string> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  return token;
}

/** The image in the form's "image" field as a PNG (which keeps a transparent background), or why it can't be one. */
async function pngOf(form: FormData): Promise<Blob | { error: string }> {
  const image = form.get("image");
  const png = await readablePng(image instanceof File && image.size ? image : null);
  if (!png) return { error: png === null ? "Choose an image" : "The image can't be read as a PNG, JPEG or WebP" };
  return new Blob([png as Uint8Array<ArrayBuffer>], { type: "image/png" });
}

/**
 * Adds an image (form field "image") to the project's graphics, named name, for end cards to show; with the URL it's
 * shown from.
 */
export async function addGraphic(
  projectId: string,
  name: string,
  form: FormData,
): Promise<{ graphic: Graphic & { url: string } } | { error: string }> {
  const png = await pngOf(form);
  if (!(png instanceof Blob)) return png;
  try {
    const graphic = await uploadGraphic(await token(), projectId, name, png, "graphic.png");
    return { graphic: { ...graphic, url: graphicUrl(projectId, graphic) } };
  } catch (error) {
    return errorState(error);
  }
}

export async function renameProjectGraphic(projectId: string, graphicId: string, name: string): Promise<SaveState> {
  if (!name.trim()) return { error: "Give the graphic a name" };
  try {
    await renameGraphic(await token(), projectId, graphicId, name.trim());
  } catch (error) {
    return errorState(error);
  }
}

/** Gives a graphic another image (form field "image"); scenes whose end card shows it go out of date. */
export async function replaceProjectGraphic(projectId: string, graphicId: string, form: FormData): Promise<SaveState> {
  const png = await pngOf(form);
  if (!(png instanceof Blob)) return png;
  try {
    await replaceGraphicFile(await token(), projectId, graphicId, png, "graphic.png");
  } catch (error) {
    return errorState(error);
  }
}

/** Deletes a graphic; scenes whose end card shows it can't be put together until it's changed. */
export async function removeProjectGraphic(projectId: string, graphicId: string): Promise<SaveState> {
  try {
    await deleteGraphic(await token(), projectId, graphicId);
  } catch (error) {
    return errorState(error);
  }
}
