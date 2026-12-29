"use server";

import { redirect } from "next/navigation";

import { errorState, readablePng, type SaveState } from "@/lib/action-errors";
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
} from "@/lib/api";
import {
  changedSeeds,
  changedStepModels,
  ENTRY_LABELS,
  fromFormData,
  speakingType,
  validateProject,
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
 * voices), the narrator's voice, and its tracks (with new audio, if chosen) and documents.
 *
 * Each change is its own request, so one that fails leaves those before it saved, and the error says so. Sending the
 * form again can't add anything twice: what the failed save added isn't in the form, so it's deleted and added afresh.
 * It also sets the models of a type's steps that the failed save didn't get to.
 */
export async function saveProject(projectId: string, _state: SaveState, formData: FormData): Promise<SaveState> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  const input = fromFormData(formData);
  const [rules, workflow] = await Promise.all([
    getProjectRules(token),
    getResolvedWorkflow(token, input.workflow, input.workflowChoices).catch(() => null),
  ]);
  if (!workflow) return { error: "Choose a workflow" };
  const invalid = validateProject(input, rules);
  if (invalid) return { error: invalid };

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
        if (png === undefined) return { error: `${what} can't be read` };
        if (file && png) pngs.set(file, png);
      }
    }
  }

  let project: Project;
  try {
    project = await getProject(token, projectId);
  } catch (error) {
    return errorState(error);
  }
  try {
    await saveChanges(token, project, input, rules.model_steps, speakingType(workflow, rules), pngs);
  } catch (error) {
    const state = errorState(error);
    // Every change saves the project, which counts its versions.
    const now = await getProject(token, projectId).catch(() => project);
    if (now.version === project.version) return state;
    return { error: `${asSentence(state.error)} Changes before it were saved: reload the page to see the project as it is now.` };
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

/** IDs of the saved items the form still has, which aren't to be deleted. */
const keptIds = (items: { id?: string }[]) => new Set(items.flatMap((item) => (item.id ? [item.id] : [])));

async function saveChanges(
  token: string,
  project: Project,
  input: ProjectInput,
  modelSteps: Record<string, string>,
  speaking: string | null,
  pngs: Map<File, Uint8Array>,
) {
  const projectId = project.id;
  const savedLists: Record<EntryKind, BibleEntry[]> = {
    character: project.characters,
    location: project.locations,
    prop: project.props,
  };

  // Removed ones first, so a new one can take a removed one's name. A deleted entry's tracks become the project's,
  // as the form shows them.
  for (const [kind, entries] of entryLists(input)) {
    const kept = keptIds(entries);
    for (const saved of savedLists[kind]) {
      if (!kept.has(saved.id)) {
        await deleteBibleEntry(token, projectId, kind, saved.id);
        continue;
      }
      const keptImages = keptIds(entries.find((entry) => entry.id === saved.id)!.extraImages ?? []);
      for (const image of saved.extra_images) {
        if (!keptImages.has(image.id)) await deleteExtraImage(token, projectId, kind, saved.id, image.id);
      }
    }
  }
  const keptTracks = keptIds(input.tracks);
  for (const track of project.tracks) if (!keptTracks.has(track.id)) await deleteTrack(token, projectId, track.id);
  const keptDocuments = keptIds(input.documents);
  for (const document of project.documents) {
    if (!keptDocuments.has(document.id)) await deleteDocument(token, projectId, document.id);
  }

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
      await uploadTrack(token, projectId, { ...info, kind: track.kind, owner }, track.file!, track.file!.name);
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
    if (!saved) await addDocument(token, projectId, info);
    else if (!isEmpty(changed(info, saved))) await updateDocument(token, projectId, saved.id, changed(info, saved));
  }

  // The API keeps each rule without the space around it.
  const rules = input.rules.map((rule) => rule.trim());
  if (rules.length !== project.rules.length || rules.some((rule, index) => rule !== project.rules[index])) {
    await setRules(token, projectId, rules);
  }
}
