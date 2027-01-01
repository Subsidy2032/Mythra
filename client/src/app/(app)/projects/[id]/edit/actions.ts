"use server";

import { redirect } from "next/navigation";

import { messageFor, readablePng, saveError, workflowError, type ProjectSaveState } from "@/lib/action-errors";
import {
  addBibleEntry,
  addDocument,
  addExtraImage,
  cloneVoice,
  deleteBibleEntry,
  deleteDocument,
  deleteExtraImage,
  deleteTrack,
  getProject,
  getProjectRules,
  getResolvedWorkflow,
  listModels,
  listUnofferedModels,
  setCharacterVoice,
  setEntrySeed,
  setNarratorVoice,
  setProjectSeed,
  setProjectWorkflow,
  setRules,
  setStepModel,
  updateBibleEntry,
  updateDocument,
  updateExtraImage,
  updateProject,
  updateTrack,
  replaceTrackFile,
  uploadReferenceImage,
  uploadTrack,
  type BibleEntry,
  type Project,
  type ProjectRules,
  type ResolvedWorkflow,
} from "@/lib/api";
import {
  changedSeeds,
  changedStepModels,
  ENTRY_LABELS,
  fromFormData,
  removedItems,
  speakingType,
  validateProject,
  withAdded,
  type EntryInput,
  type EntryKind,
  type ProjectInput,
} from "@/lib/project-form";
import { asSentence } from "@/lib/sentences";
import { getSessionToken } from "@/lib/session";

/** The fields of next whose values differ from current's. */
function changed<T extends Record<string, unknown>>(next: T, current: Record<string, unknown>): Partial<T> {
  return Object.fromEntries(Object.entries(next).filter(([field, value]) => current[field] !== value)) as Partial<T>;
}

const isEmpty = (fields: object) => Object.keys(fields).length === 0;

/**
 * Saves the edit form, then goes back to the project. It loads the project as it is now and changes only what differs:
 * it deletes what was removed from the form (characters, locations, props, their extra images, tracks and documents),
 * then changes the project's fields, its steps' models (only those of the types chosen in the form) and its models'
 * seeds, its characters, locations and props (adding new ones, setting their seeds, uploading the images chosen, setting
 * voices), the narrator's voice, its tracks (with new audio, if chosen) and documents, and its rules. What was removed is
 * what the form was opened with (openedWith) and no longer has: what was added to the project since stays.
 *
 * Each change is its own request, so one that fails leaves those before it saved, and the error says so. The form
 * doesn't have what the failed save added as saved, so the state returned names it (added), and sending the form again,
 * which gives that state back, goes on with it (withAdded) rather than add it twice. It also sets the models of a type's
 * steps that the failed save didn't get to.
 */
export async function saveProject(
  projectId: string,
  state: ProjectSaveState,
  formData: FormData,
): Promise<ProjectSaveState> {
  const token = await getSessionToken();
  const input = fromFormData(formData);
  // What failed saves of this form added, and this one as it goes on. Every error is returned with it, one that comes
  // before anything is changed too, or the next save wouldn't know of it.
  const added = new Set(state?.added);
  const because = (why: NonNullable<ProjectSaveState>): ProjectSaveState => (added.size ? { ...why, added: [...added] } : why);
  const failed = (error: string) => because({ error });
  if (!token) return because({ refusal: "/login" });
  let rules: ProjectRules;
  try {
    rules = await getProjectRules(token);
  } catch (error) {
    return because(saveError(error));
  }
  let workflow: ResolvedWorkflow;
  try {
    workflow = await getResolvedWorkflow(token, input.workflow, input.workflowChoices);
  } catch (error) {
    return because(workflowError(error));
  }
  const invalid = validateProject(input, rules);
  if (invalid) return failed(invalid);

  // Converted before anything is saved, so a bad file doesn't leave the project half-saved.
  const pngs = new Map<File, Uint8Array>();
  for (const [kind, entries] of entryLists(input)) {
    for (const entry of entries) {
      const of = `${ENTRY_LABELS[kind].one.toLowerCase()} "${entry.name.trim()}"`;
      const images = [
        { file: entry.image, what: `The image of ${of}` },
        ...(entry.extraImages ?? []).map(({ label, image }) => ({ file: image, what: `The image "${label.trim()}" of ${of}` })),
      ];
      for (const { file, what } of images) {
        const png = await readablePng(file);
        if (png === undefined) return failed(`${what} can't be read`);
        if (file && png) pngs.set(file, png);
      }
    }
  }

  let project: Project;
  try {
    project = await getProject(token, projectId);
  } catch (error) {
    return because(saveError(error));
  }
  try {
    await saveChanges(token, project, input, rules.model_steps, speakingType(workflow, rules), pngs, added);
  } catch (error) {
    const why = saveError(error);
    // Every change saves the project, which counts its versions. Unknown when it can't be read either.
    const now = await getProject(token, projectId).catch(() => null);
    if (now?.version === project.version) return because(why);
    const part = now ? "Changes before it were saved" : "Changes before it may have been saved";
    if ("refusal" in why) return because({ ...why, error: `${part}; saving again goes on from there.` });
    // What's wrong with it stays wrong: the person has to see what's there. What only failed can be sent again.
    return messageFor(error) === null
      ? failed(`${asSentence(why.error)} ${part}; saving again goes on from there.`)
      : failed(`${asSentence(why.error)} ${part}: reload the page to see the project as it is now.`);
  }
  redirect(`/projects/${encodeURIComponent(projectId)}`);
}

function entryLists(input: ProjectInput): [EntryKind, EntryInput[]][] {
  return [
    ["character", input.characters],
    ["location", input.locations],
    ["prop", input.props],
  ];
}

/** added: what the form's failed saves added, as savedItems names it; what this one adds goes in as it's added. */
async function saveChanges(
  token: string,
  project: Project,
  sent: ProjectInput,
  modelSteps: Record<string, string>,
  speaking: string | null,
  pngs: Map<File, Uint8Array>,
  added: Set<string>,
) {
  const projectId = project.id;
  const savedLists: Record<EntryKind, BibleEntry[]> = {
    character: project.characters,
    location: project.locations,
    prop: project.props,
  };

  const listed = (entries: BibleEntry[]) => entries.map((entry) => ({ ...entry, extraImages: entry.extra_images }));
  const { characters, locations, props } = project;
  const now = { ...project, characters: listed(characters), locations: listed(locations), props: listed(props) };
  const input = withAdded(sent, now, [...added]);
  const removed = removedItems(input, input.openedWith, [...added]);

  // Removed ones first, so a new one can take a removed one's name. A deleted entry's tracks become the project's,
  // as the form shows them.
  for (const [kind] of entryLists(input)) {
    for (const saved of savedLists[kind]) {
      if (removed.has(`${kind}/${saved.id}`)) {
        await deleteBibleEntry(token, projectId, kind, saved.id);
        continue;
      }
      for (const image of saved.extra_images) {
        if (!removed.has(`${kind}/${saved.id}/${image.id}`)) continue;
        await deleteExtraImage(token, projectId, kind, saved.id, image.id);
      }
    }
  }
  for (const { id } of project.tracks) if (removed.has(`track/${id}`)) await deleteTrack(token, projectId, id);
  for (const { id } of project.documents) if (removed.has(`document/${id}`)) await deleteDocument(token, projectId, id);

  const fields = changed(
    {
      title: input.title.trim(),
      premise: input.premise.trim(),
      style: input.style.trim(),
      aspect_ratio: input.aspectRatio,
      loudness: input.loudness,
    },
    project,
  );
  if (!isEmpty(fields)) await updateProject(token, projectId, fields);
  const choices = input.workflowChoices;
  const sameChoices = Object.entries(choices).every(([choice, option]) => project.workflow_choices[choice] === option);
  if (input.workflow !== project.workflow || !sameChoices) {
    await setProjectWorkflow(token, projectId, input.workflow, choices);
  }
  for (const [step, model] of changedStepModels(project.model_choices, modelSteps, input)) {
    await setStepModel(token, projectId, step, model);
  }
  for (const [type, seed] of changedSeeds(project.seeds, input.seeds)) {
    await setProjectSeed(token, projectId, type, seed);
  }

  // Voices belong to the platform of the model that speaks the lines (speech, or video when the video says them).
  // Choosing its default voice for a speaker who has another sets the default's ID, since a voice can't be unset.
  const speech = speaking ? input.models[speaking] : undefined;
  let defaultVoice: string | null | undefined;
  const voiceToSet = async (voice: string, current: Record<string, string>) => {
    if (!speech || !speaking || voice === (current[speech.platform] ?? "")) return null;
    if (voice) return voice;
    // One the project keeps though no client lists it (its type's default) has one too.
    defaultVoice ??= [...(await listModels(token, speaking)), ...(await listUnofferedModels(token))].find(
      (model) => model.platform === speech.platform && model.id === speech.modelId,
    )?.default_voice;
    return defaultVoice ?? null;
  };

  // The IDs of each kind's entries in the form's order, for the tracks that belong to them.
  const ids: Record<EntryKind, string[]> = { character: [], location: [], prop: [] };
  for (const [kind, entries] of entryLists(input)) {
    for (const entry of entries) {
      const name = entry.name.trim();
      const description = entry.description.trim();
      const mustMatch = kind === "prop" ? { must_match: !!entry.mustMatch } : {};
      const saved = entry.id ? savedLists[kind].find((other) => other.id === entry.id) : undefined;
      let current: BibleEntry;
      if (saved) {
        const fields = changed({ name, description, ...mustMatch }, saved);
        current = isEmpty(fields) ? saved : await updateBibleEntry(token, projectId, kind, saved.id, fields);
      } else {
        current = await addBibleEntry(token, projectId, kind, { name, description, ...mustMatch });
        added.add(`${kind}/${current.id}`);
      }
      ids[kind].push(current.id);
      // A must-match prop's is left out by the form, so a seed it had goes.
      const seed = entry.seed ?? null;
      if (seed !== (current.seed ?? null)) await setEntrySeed(token, projectId, kind, current.id, seed);
      if (entry.image) await uploadReferenceImage(token, projectId, kind, current.id, pngs.get(entry.image)!);
      for (const extra of entry.extraImages ?? []) {
        const label = extra.label.trim();
        const description = extra.description?.trim() ?? "";
        const savedImage = extra.id ? saved?.extra_images.find((image) => image.id === extra.id) : undefined;
        let imageId: string;
        if (savedImage) {
          imageId = savedImage.id;
          const fields = changed({ label, description }, savedImage);
          if (!isEmpty(fields)) await updateExtraImage(token, projectId, kind, current.id, imageId, fields);
        } else {
          // Added without a file too, to be generated later.
          imageId = (await addExtraImage(token, projectId, kind, current.id, label, description)).id;
          added.add(`${kind}/${current.id}/${imageId}`);
        }
        if (extra.image) await uploadReferenceImage(token, projectId, kind, current.id, pngs.get(extra.image)!, imageId);
      }
      if (kind !== "character") continue;
      const { voiceSample, voiceConsent } = entry;
      if (voiceSample) {
        await cloneVoice(token, projectId, current.id, voiceSample, voiceSample.name, !!voiceConsent);
        continue;
      }
      const voice = await voiceToSet(entry.voice ?? "", saved?.voices ?? {});
      if (voice) await setCharacterVoice(token, projectId, current.id, speech!.platform, voice);
    }
  }
  const { narratorVoiceSample, narratorVoiceConsent } = input;
  if (narratorVoiceSample) {
    await cloneVoice(token, projectId, null, narratorVoiceSample, narratorVoiceSample.name, narratorVoiceConsent);
  } else {
    const voice = await voiceToSet(input.narratorVoice, project.narrator_voices);
    if (voice) await setNarratorVoice(token, projectId, speech!.platform, voice);
  }

  for (const track of input.tracks) {
    const owner = track.owner && { kind: track.owner.kind, id: ids[track.owner.kind][track.owner.index] };
    const info = { name: track.name.trim(), description: track.description.trim() };
    const saved = track.id ? project.tracks.find((other) => other.id === track.id) : undefined;
    if (!saved) {
      const about = { ...info, kind: track.kind, owner };
      added.add(`track/${(await uploadTrack(token, projectId, about, track.file!, track.file!.name)).id}`);
      continue;
    }
    const fields: Parameters<typeof updateTrack>[3] = changed({ ...info, kind: track.kind }, saved);
    if (saved.owner?.kind !== owner?.kind || saved.owner?.id !== owner?.id) fields.owner = owner;
    if (!isEmpty(fields)) await updateTrack(token, projectId, saved.id, fields);
    if (track.file) await replaceTrackFile(token, projectId, saved.id, track.file, track.file.name);
  }

  for (const document of input.documents) {
    const info = { name: document.name.trim(), text: document.text };
    const saved = document.id ? project.documents.find((other) => other.id === document.id) : undefined;
    if (!saved) added.add(`document/${(await addDocument(token, projectId, info)).id}`);
    else if (!isEmpty(changed(info, saved))) await updateDocument(token, projectId, saved.id, changed(info, saved));
  }

  // The API keeps each rule without the space around it. One added since the form was opened, such as a change of a
  // script kept as a rule, comes after the form's.
  const own = input.rules.map((rule) => rule.trim());
  const since = project.rules.filter((rule) => !own.includes(rule) && !removed.has(`rule/${rule}`));
  const rules = [...own, ...since];
  if (rules.length !== project.rules.length || rules.some((rule, index) => rule !== project.rules[index])) {
    await setRules(token, projectId, rules);
  }
}
