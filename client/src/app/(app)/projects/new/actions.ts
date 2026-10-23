"use server";

import { redirect } from "next/navigation";

import {
  addBibleEntry,
  addDocument,
  addExtraImage,
  ApiError,
  cloneVoice,
  createProject,
  deleteProject,
  getProjectRules,
  listVoices,
  setCharacterVoice,
  setNarratorVoice,
  speakVoiceSample,
  suggest,
  uploadReferenceImage,
  uploadTrack,
  type SuggestedVoice,
  type Voice,
} from "@/lib/api";
import { InvalidImageError, toPng } from "@/lib/images";
import {
  apiModels,
  ENTRY_LABELS,
  fromFormData,
  validateProject,
  type EntryInput,
  type EntryKind,
  type ModelRef,
  type SuggestionRequest,
} from "@/lib/project-form";
import { getSessionToken } from "@/lib/session";

export type CreateProjectState = { error: string } | undefined;

/**
 * A suggested text (a voice's ID, with the voice), a suggested image as base64 PNG, or a track's generated audio as
 * base64 with its format (an extension such as ".mp3"), with the seed it was made with if its model takes one; or why
 * there's none.
 */
export type SuggestState =
  | { text: string; voice?: SuggestedVoice; seed?: number }
  | { image: string; seed?: number }
  | { audio: string; extension: string; seed?: number }
  | { error: string };

/** A speech model's voices, or why they can't be listed. */
export type VoicesState = { voices: Voice[] } | { error: string };

/** A short line spoken in a voice, as base64 MP3, or why it can't be played. */
export type VoiceSampleState = { audio: string } | { error: string };

/**
 * Creates the project, then its characters (with their voices, chosen or cloned from a recording), locations and props
 * with their reference images (the main one and extra ones), the narrator's voice, its tracks (music, sound effects and
 * ambience, with what they belong to) and its documents, then goes home.
 */
export async function createNewProject(_state: CreateProjectState, formData: FormData): Promise<CreateProjectState> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  const input = fromFormData(formData);
  // The voices offered aren't sent with the form; the browser checked them, and the API takes any voice ID.
  const invalid = validateProject(input, await getProjectRules(token));
  // Voices are only offered when there's a speech model.
  const voicePlatform = input.models.speech?.platform ?? "";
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
      for (const { label, image } of entry.extraImages ?? []) {
        const extra = await readablePng(image);
        if (extra === undefined) return { error: `The image "${label.trim()}" of ${of} can't be read` };
        extras.push({ label: label.trim(), png: extra });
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
      models: apiModels(input.models),
    });
    projectId = project.id;
  } catch (error) {
    return errorState(error);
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
      if (png) await uploadReferenceImage(token, projectId, kind, added.id, png);
      // An extra image without a file is still added, to be generated later.
      for (const extra of extras) {
        const image = await addExtraImage(token, projectId, kind, added.id, extra.label);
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
  } catch (error) {
    // Nothing half-made is left behind: the form still has everything, to fix and send again.
    const removed = await deleteProject(token, projectId).then(
      () => true,
      () => false,
    );
    const state = errorState(error);
    if (removed) return state;
    return { error: `${state.error}. The project "${projectId}" was created but couldn't be removed.` };
  }
  redirect("/");
}

type ExtraPng = { label: string; png: Uint8Array | null };

/** The image as PNG, null without one, or undefined when it can't be read. */
async function readablePng(image: File | null): Promise<Uint8Array | null | undefined> {
  if (!image) return null;
  try {
    return await toPng(image);
  } catch (error) {
    if (!(error instanceof InvalidImageError)) throw error;
    return undefined;
  }
}

/**
 * Asks the API to suggest one field of the form as it is. Images come back as PNG, like reference images; audio in the
 * format its model made it in.
 */
export async function suggestField(suggestion: SuggestionRequest): Promise<SuggestState> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  let result;
  try {
    result = await suggest(token, suggestion);
  } catch (error) {
    if (!(error instanceof ApiError) || [400, 401, 403, 409, 422].includes(error.status)) return errorState(error);
    // A suggestion only fills in one field, so other failures are shown beside it rather than as an error page.
    // A 5xx is usually the model's provider failing, and asking again may work.
    if (error.status >= 500) return { error: "The model couldn't make a suggestion. Try again in a moment." };
    return { error: `Couldn't get a suggestion: ${error.message}` };
  }
  const seed = result.seed == null ? {} : { seed: result.seed };
  if (result.text !== null) return { text: result.text, ...(result.voice && { voice: result.voice }), ...seed };
  if (result.audio_base64) return { audio: result.audio_base64, extension: result.audio_extension ?? ".mp3", ...seed };
  try {
    const png = await toPng(new Blob([Buffer.from(result.image_base64 ?? "", "base64")]));
    return { image: Buffer.from(png).toString("base64"), ...seed };
  } catch (error) {
    if (!(error instanceof InvalidImageError)) throw error;
    return { error: "The suggested image can't be read" };
  }
}

/** Lists one speech model's voices, when a field asks for them: listing them can call the model's provider. */
export async function speechVoices(model: ModelRef): Promise<VoicesState> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  try {
    return { voices: await listVoices(token, model.platform, model.modelId) };
  } catch (error) {
    if (!(error instanceof ApiError) || [400, 401, 403, 409, 422].includes(error.status)) return errorState(error);
    // Like suggestions: a 5xx is usually the provider failing, and asking again may work.
    if (error.status >= 500) return { error: "The voices couldn't be listed. Try again in a moment." };
    return { error: `Couldn't list the voices: ${error.message}` };
  }
}

/** Has the speech model speak a short line in a voice, to hear it before choosing it; it runs the model. */
export async function voiceSample(model: ModelRef, voiceId: string): Promise<VoiceSampleState> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  try {
    return { audio: (await speakVoiceSample(token, model.platform, model.modelId, voiceId)).audio_base64 };
  } catch (error) {
    if (!(error instanceof ApiError) || [400, 401, 403, 409, 422].includes(error.status)) return errorState(error);
    if (error.status >= 500) return { error: "The voice couldn't be played. Try again in a moment." };
    return { error: `Couldn't play the voice: ${error.message}` };
  }
}

/** The message to show for an API error; sends the user to log in again when their session ended. */
function errorState(error: unknown): { error: string } {
  if (error instanceof ApiError) {
    if (error.status === 401) redirect("/login");
    if (error.status === 403) redirect("/change-password");
    if (error.status === 400 || error.status === 409) return { error: error.message };
    if (error.status === 422) return { error: "The API refused the form's values. Check them and try again." };
  }
  throw error;
}
