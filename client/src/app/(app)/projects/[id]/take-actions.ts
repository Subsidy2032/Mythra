"use server";

import { act, queueJobs, readablePng, type ActionState, type SaveState } from "@/lib/action-errors";
import {
  acceptReference,
  acceptTake,
  changeReferenceTake,
  changeScript,
  changeTake,
  cropTake,
  queueFilm,
  queueReference,
  queueSceneJob,
  selectReferenceTake,
  selectTake,
  setAssetSettings,
  setReferenceSeed,
  setSlotSeed,
  setSlotSettings,
  setStepModel,
  uploadReferenceImage,
  uploadTake,
  type ApiModelChoice,
  type CropBox,
  type Output,
  type SlotSettings,
  type TakeInput,
} from "@/lib/api";
import { locationOf, ofBible, slotOf } from "@/lib/scene-board";

// What the take panel does to one output: a scene's, one of its places', a shot's or a sound effect's (by its scene
// slot), an entry's reference image or a location's set (by its asset, with the step), or the whole film's (by the
// project's slot). Each returns why it failed, if it did, and one that queues a job, which; the panel refreshes the page
// after.

export type { Output };

const asset = ({ target }: Output) => [target.asset_kind!, target.asset_id!, target.image] as const;

/** Makes take the one in use. */
export async function chooseTake(projectId: string, output: Output, take: number): Promise<SaveState> {
  return act((token) =>
    ofBible(output.target)
      ? selectReferenceTake(token, projectId, ...asset(output), take, output.step)
      : selectTake(token, projectId, slotOf(output.step, output.target), take),
  );
}

/** Keeps the take in use although what it was made from changed. */
export async function keepTake(projectId: string, output: Output): Promise<SaveState> {
  return act((token) =>
    ofBible(output.target)
      ? acceptReference(token, projectId, ...asset(output), output.step)
      : acceptTake(token, projectId, slotOf(output.step, output.target)),
  );
}

/** Pins the seed every run of the output uses, or with null, lets each run pick a new one. */
export async function pinSeed(projectId: string, output: Output, seed: number | null): Promise<SaveState> {
  return act((token) =>
    ofBible(output.target)
      ? setReferenceSeed(token, projectId, ...asset(output), seed, output.step)
      : setSlotSeed(token, projectId, slotOf(output.step, output.target), seed),
  );
}

/** Sets what the user sets on the output for its model, all of it at once, such as lip sync's speaker. */
export async function saveSettings(projectId: string, output: Output, settings: SlotSettings): Promise<SaveState> {
  const [kind, id] = asset(output);
  return act((token) =>
    ofBible(output.target)
      ? setAssetSettings(token, projectId, kind, id, output.step, settings)
      : setSlotSettings(token, projectId, slotOf(output.step, output.target), settings),
  );
}

/** Makes model the one the step uses for every output of it in the project, from the next take on. */
export async function chooseModel(projectId: string, step: string, model: ApiModelChoice): Promise<SaveState> {
  return act((token) => setStepModel(token, projectId, step, model));
}

/**
 * Queues a run that makes the output (again, with redo: a new take even if it's done). The whole film's outputs are
 * made together, by the film's job, as far as they need work.
 */
export async function makeTake(projectId: string, output: Output, redo: boolean): Promise<ActionState> {
  const { step, target } = output;
  return queueJobs([
    (token) =>
      ofBible(target)
        ? queueReference(token, projectId, ...asset(output), output.step)
        : target.scene === null
          ? queueFilm(token, projectId)
          : queueSceneJob(token, projectId, target.scene, {
              action: redo ? "redo" : "run",
              step,
              shot: target.shot ?? undefined,
              effect: target.effect ?? undefined,
              location: locationOf(target) ?? undefined,
            }),
  ]);
}

/**
 * Queues a new take of an output made from take changed as described ("Remove the water"): an image or video, with
 * takes of other images as references; a set or a staging, by the text model, with words alone.
 */
export async function changeOutputTake(
  projectId: string,
  output: Output,
  take: number,
  change: string,
  references: TakeInput[] = [],
): Promise<ActionState> {
  const words = change.trim();
  if (!words) return { error: "Describe the change to make" };
  return queueJobs([
    (token) =>
      ofBible(output.target)
        ? changeReferenceTake(token, projectId, ...asset(output), take, words, references, output.step)
        : changeTake(token, projectId, slotOf(output.step, output.target), take, words, references),
  ]);
}

/** Cuts a new take of a shot's keyframe or end frame out of take where the crop is drawn; it's in use at once. */
export async function cropOutputTake(projectId: string, output: Output, take: number, crop: CropBox): Promise<SaveState> {
  return act((token) => cropTake(token, projectId, slotOf(output.step, output.target), take, crop));
}

/**
 * Queues a new take of the scene's script, made from take with the shots chosen (every shot with null) rewritten by
 * the text model as described, or without words, to keep to the project's rules; keepAsRule keeps the words as one of
 * the project's rules too.
 */
export async function changeScriptTake(
  projectId: string,
  scene: number,
  take: number,
  change: string,
  shots: string[] | null,
  keepAsRule: boolean,
): Promise<ActionState> {
  const words = change.trim();
  if (keepAsRule && !words) return { error: "Describe the rule to keep" };
  if (shots && !shots.length) return { error: "Choose the shots to change" };
  return queueJobs([(token) => changeScript(token, projectId, scene, take, words, shots, keepAsRule)]);
}

/**
 * Adds the file in formData ("file") as a new take, in use from then on. Images (media "image") are made PNG first,
 * since the API keeps every image as one.
 */
export async function uploadOutputTake(
  projectId: string,
  output: Output,
  media: string,
  formData: FormData,
): Promise<SaveState> {
  const file = formData.get("file");
  if (!(file instanceof File) || !file.size) return { error: "Choose a file to upload" };
  const png = media === "image" ? await readablePng(file) : null;
  if (png === undefined) return { error: `${file.name} can't be read as an image` };
  if (ofBible(output.target)) {
    const [kind, id, image] = asset(output);
    return act((token) => uploadReferenceImage(token, projectId, kind, id, png!, image ?? undefined));
  }
  const upload = png ? new Blob([png as Uint8Array<ArrayBuffer>], { type: "image/png" }) : file;
  const name = png ? file.name.replace(/\.\w+$/, "") + ".png" : file.name;
  return act((token) => uploadTake(token, projectId, slotOf(output.step, output.target), upload, name));
}
