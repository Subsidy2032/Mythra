"use server";

import { redirect } from "next/navigation";

import { readablePng, saveError, workflowError, type ExtraPng, type FormSaveState } from "@/lib/action-errors";
import {
  addBibleEntry,
  addDocument,
  addExtraImage,
  cloneVoice,
  createProject,
  deleteProject,
  deleteTrashedProject,
  getProjectRules,
  getResolvedWorkflow,
  setCharacterVoice,
  setEntrySeed,
  setNarratorVoice,
  setRules,
  uploadReferenceImage,
  uploadTrack,
  type ProjectRules,
  type ResolvedWorkflow,
} from "@/lib/api";
import {
  apiModels,
  ENTRY_LABELS,
  fromFormData,
  speakingType,
  validateProject,
  workflowModels,
  type EntryInput,
  type EntryKind,
} from "@/lib/project-form";
import { asSentence } from "@/lib/sentences";
import { getSessionToken } from "@/lib/session";

/**
 * Creates the project with its seeds and the models of the types its workflow uses, then its characters (with their
 * voices, chosen or cloned from a recording), locations and props with their seeds and reference images (the main one
 * and extra ones), the narrator's voice, its tracks (music, sound effects and ambience, with what they belong to) and
 * its documents, then opens the project.
 */
export async function createNewProject(_state: FormSaveState, formData: FormData): Promise<FormSaveState> {
  const token = await getSessionToken();
  if (!token) return { refusal: "/login" };
  const input = fromFormData(formData);
  // The voices offered aren't sent with the form; the browser checked them, and the API takes any voice ID.
  let rules: ProjectRules;
  try {
    rules = await getProjectRules(token);
  } catch (error) {
    return saveError(error);
  }
  let workflow: ResolvedWorkflow;
  try {
    workflow = await getResolvedWorkflow(token, input.workflow, input.workflowChoices);
  } catch (error) {
    return workflowError(error);
  }
  const invalid = validateProject(input, rules);
  // Voices belong to the platform of the model that speaks the lines; there are none without lines.
  const speaking = speakingType(workflow, rules);
  const voicePlatform = (speaking && input.models[speaking]?.platform) ?? "";
  if (invalid) return { error: invalid };

  // Converted before anything is created, so a bad file doesn't leave a project behind.
  const entries: { kind: EntryKind; entry: EntryInput; png: Uint8Array | null; extras: ExtraPng[] }[] = [];
  const lists = [
    ["character", input.characters],
    ["location", input.locations],
    ["prop", input.props],
  ] as const;
  for (const [kind, list] of lists) {
    for (const entry of list) {
      const of = `${ENTRY_LABELS[kind].one.toLowerCase()} "${entry.name}"`;
      const png = await readablePng(entry.image);
      if (png === undefined) return { error: `The image of ${of} can't be read` };
      const extras: ExtraPng[] = [];
      for (const { label, description, image } of entry.extraImages ?? []) {
        const extra = await readablePng(image);
        if (extra === undefined) return { error: `The image "${label.trim()}" of ${of} can't be read` };
        extras.push({ label: label.trim(), description: description?.trim() ?? "", png: extra });
      }
      entries.push({ kind, entry, png, extras });
    }
  }

  let projectId: string;
  try {
    const project = await createProject(token, {
      title: input.title.trim(),
      premise: input.premise.trim(),
      style: input.style.trim(),
      aspect_ratio: input.aspectRatio,
      loudness: input.loudness,
      // Only of the types the workflow uses, which the form showed (workflowModels).
      models: apiModels(workflowModels(input.models, workflow)),
      seeds: input.seeds,
      workflow: input.workflow,
      workflow_choices: input.workflowChoices,
    });
    projectId = project.id;
  } catch (error) {
    return saveError(error);
  }

  // The IDs the API gave each kind's entries, in the form's order, for the tracks that belong to them.
  const ids: Record<EntryKind, string[]> = { character: [], location: [], prop: [] };
  try {
    for (const { kind, entry, png, extras } of entries) {
      const added = await addBibleEntry(token, projectId, kind, {
        name: entry.name.trim(),
        description: entry.description.trim(),
        ...(kind === "prop" && { must_match: !!entry.mustMatch }),
      });
      ids[kind].push(added.id);
      // Left out by the form for a must-match prop.
      if (typeof entry.seed === "number") await setEntrySeed(token, projectId, kind, added.id, entry.seed);
      if (png) await uploadReferenceImage(token, projectId, kind, added.id, png);
      // An extra image without a file is still added, to be generated later.
      for (const extra of extras) {
        const image = await addExtraImage(token, projectId, kind, added.id, extra.label, extra.description);
        if (extra.png) await uploadReferenceImage(token, projectId, kind, added.id, extra.png, image.id);
      }
      const { voice, voiceSample, voiceConsent } = entry;
      if (voiceSample) await cloneVoice(token, projectId, added.id, voiceSample, voiceSample.name, !!voiceConsent);
      else if (voice) await setCharacterVoice(token, projectId, added.id, voicePlatform, voice);
    }
    const { narratorVoice, narratorVoiceSample, narratorVoiceConsent } = input;
    if (narratorVoiceSample) {
      await cloneVoice(token, projectId, null, narratorVoiceSample, narratorVoiceSample.name, narratorVoiceConsent);
    } else if (narratorVoice) {
      await setNarratorVoice(token, projectId, voicePlatform, narratorVoice);
    }
    for (const track of input.tracks) {
      const owner = track.owner && { kind: track.owner.kind, id: ids[track.owner.kind][track.owner.index] };
      const info = { name: track.name.trim(), description: track.description.trim(), kind: track.kind, owner };
      await uploadTrack(token, projectId, info, track.file!, track.file!.name);
    }
    for (const document of input.documents) {
      await addDocument(token, projectId, { name: document.name.trim(), text: document.text });
    }
    if (input.rules.length) await setRules(token, projectId, input.rules);
  } catch (error) {
    // Nothing half-made is left behind, in the trash either: the form still has everything, to fix and send again. If
    // only deleting it from the trash fails, it goes from there in its time.
    const removed = await deleteProject(token, projectId).then(
      () => deleteTrashedProject(token, projectId).then(() => true, () => true),
      () => false,
    );
    const state = saveError(error);
    if (removed) return state;
    const left = `The project "${projectId}" was created but couldn't be removed.`;
    if ("refusal" in state) return { ...state, error: `${left} Delete it once you're logged in again, then create it again.` };
    return { error: `${asSentence(state.error)} ${left}` };
  }
  redirect(`/projects/${encodeURIComponent(projectId)}`);
}
