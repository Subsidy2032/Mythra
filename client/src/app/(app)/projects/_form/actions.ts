"use server";

import { redirect } from "next/navigation";

import { errorState } from "@/lib/action-errors";
import {
  ApiError,
  getResolvedWorkflow,
  listVoices,
  speakVoiceSample,
  suggest,
  type ResolvedWorkflow,
  type SuggestedVoice,
  type Voice,
} from "@/lib/api";
import { formatCost } from "@/lib/costs";
import { InvalidImageError, toPng } from "@/lib/images";
import type { ModelRef, SuggestionRequest } from "@/lib/project-form";
import { getSessionToken } from "@/lib/session";

// The actions both the new-project and the edit-project form use. Each page has its own action that saves the form.

/**
 * A suggested text (a voice's ID, with the voice), a suggested image as base64 PNG, or a track's generated audio as
 * base64 with its format (an extension such as ".mp3"), with the seed it was made with if its model takes one; or why
 * there's none.
 */
/** A suggestion, with the seed it was made with and what it cost (formatted), when known; or why there's none. */
export type SuggestState =
  | { text: string; voice?: SuggestedVoice; seed?: number; cost?: string }
  | { image: string; seed?: number; cost?: string }
  | { audio: string; extension: string; seed?: number; cost?: string }
  | { error: string };

/** A speech model's voices, or why they can't be listed. */
export type VoicesState = { voices: Voice[] } | { error: string };

/** A short line spoken in a voice, as base64 MP3, or why it can't be played. */
export type VoiceSampleState = { audio: string } | { error: string };

/**
 * Asks the API to suggest one field of the form as it is. Images come back as PNG, like reference images; audio in the
 * format its model made it in.
 */
export async function suggestField(
  suggestion: SuggestionRequest,
): Promise<SuggestState> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  let result;
  try {
    result = await suggest(token, suggestion);
  } catch (error) {
    if (
      !(error instanceof ApiError) ||
      [400, 401, 403, 409, 422].includes(error.status) ||
      error.info.kind
    ) {
      return errorState(error);
    }
    // A suggestion only fills in one field, so other failures are shown beside it rather than as an error page.
    // A 5xx is usually the model's provider failing, and asking again may work.
    if (error.status >= 500)
      return {
        error: "The model couldn't make a suggestion. Try again in a moment.",
      };
    return { error: `Couldn't get a suggestion: ${error.message}` };
  }
  // The seed it was made with and what it cost, when known.
  const made = {
    ...(result.seed != null && { seed: result.seed }),
    ...(result.cost != null &&
      result.currency && { cost: formatCost(result.cost, result.currency) }),
  };
  if (result.text !== null)
    return {
      text: result.text,
      ...(result.voice && { voice: result.voice }),
      ...made,
    };
  if (result.audio_base64)
    return {
      audio: result.audio_base64,
      extension: result.audio_extension ?? ".mp3",
      ...made,
    };
  try {
    const png = await toPng(
      new Blob([Buffer.from(result.image_base64 ?? "", "base64")]),
    );
    return { image: Buffer.from(png).toString("base64"), ...made };
  } catch (error) {
    if (!(error instanceof InvalidImageError)) throw error;
    return { error: "The suggested image can't be read" };
  }
}

/** A workflow as the project would run it with the options chosen, or why it can't be read. */
export async function resolveWorkflow(
  workflow: string,
  choices: Record<string, string>,
): Promise<{ workflow: ResolvedWorkflow } | { error: string }> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  try {
    return { workflow: await getResolvedWorkflow(token, workflow, choices) };
  } catch (error) {
    return errorState(error);
  }
}

/**
 * Lists the voices of the model that speaks the lines (a speech model, or a video model that takes voices), when a
 * field asks for them: listing them can call the model's provider.
 */
export async function speechVoices(model: ModelRef): Promise<VoicesState> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  try {
    return { voices: await listVoices(token, model.platform, model.modelId) };
  } catch (error) {
    if (
      !(error instanceof ApiError) ||
      [400, 401, 403, 409, 422].includes(error.status) ||
      error.info.kind
    ) {
      return errorState(error);
    }
    // Like suggestions: a 5xx is usually the provider failing, and asking again may work.
    if (error.status >= 500)
      return { error: "The voices couldn't be listed. Try again in a moment." };
    return { error: `Couldn't list the voices: ${error.message}` };
  }
}

/** Has the speech model speak a short line in a voice, to hear it before choosing it; it runs the model. */
export async function voiceSample(
  model: ModelRef,
  voiceId: string,
): Promise<VoiceSampleState> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  try {
    return {
      audio: (
        await speakVoiceSample(token, model.platform, model.modelId, voiceId)
      ).audio_base64,
    };
  } catch (error) {
    if (
      !(error instanceof ApiError) ||
      [400, 401, 403, 409, 422].includes(error.status) ||
      error.info.kind
    ) {
      return errorState(error);
    }
    if (error.status >= 500)
      return { error: "The voice couldn't be played. Try again in a moment." };
    return { error: `Couldn't play the voice: ${error.message}` };
  }
}
